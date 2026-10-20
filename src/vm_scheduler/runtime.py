"""Capacity-aware discrete-event simulation for scheduled VM assignments.

This module simulates the already-selected task-to-VM assignments. It does not
launch real VMs or execute the underlying task workloads. Each task consumes its
CPU/RAM request while running and releases the reservation when it completes.
"""
from __future__ import annotations

import csv
import heapq
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

from .models import VM


class RuntimeSimulationError(ValueError):
    """Raised when the scheduler output cannot be simulated safely."""


def _round(value: float, digits: int = 4) -> float:
    return round(float(value), digits)


def _snapshot(
    time_seconds: float,
    vms: list[VM],
    usage: dict[str, dict[str, Any]],
    task_state: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    vm_rows: list[dict[str, Any]] = []
    total_cpu_used = 0
    total_memory_used = 0.0
    total_queued = total_running = total_completed = 0

    for vm in vms:
        row = usage[vm.vm_id]
        queued_ids = list(row["queued_task_ids"])
        running_ids = sorted(row["running_task_ids"])
        cpu_used = int(row["cpu_used_cores"])
        mem_used = float(row["memory_used_gib"])
        completed_here = sum(
            1 for state in task_state.values()
            if state["vm_id"] == vm.vm_id and state["status"] == "completed"
        )
        vm_rows.append({
            "time_seconds": _round(time_seconds),
            "vm_id": vm.vm_id,
            "vm_sku": vm.sku,
            "status": "running" if running_ids else ("queued" if queued_ids else "idle"),
            "cpu_used_cores": cpu_used,
            "cpu_available_cores": max(0, vm.vcpus - cpu_used),
            "cpu_utilization_pct": _round(100 * cpu_used / vm.vcpus) if vm.vcpus else 0.0,
            "memory_used_gib": _round(mem_used),
            "memory_available_gib": _round(max(0.0, vm.ram_gib - mem_used)),
            "memory_utilization_pct": _round(100 * mem_used / vm.ram_gib) if vm.ram_gib else 0.0,
            "queued_task_count": len(queued_ids),
            "running_task_count": len(running_ids),
            "completed_task_count": completed_here,
            "queued_task_ids": ";".join(queued_ids),
            "running_task_ids": ";".join(running_ids),
        })
        total_cpu_used += cpu_used
        total_memory_used += mem_used
        total_queued += len(queued_ids)
        total_running += len(running_ids)
        total_completed += completed_here

    return {
        "time_seconds": _round(time_seconds),
        "task_counts": {
            "queued": total_queued,
            "running": total_running,
            "completed": total_completed,
            "total": len(task_state),
        },
        "resource_totals": {
            "cpu_used_cores": total_cpu_used,
            "cpu_capacity_cores": sum(vm.vcpus for vm in vms),
            "memory_used_gib": _round(total_memory_used),
            "memory_capacity_gib": _round(sum(vm.ram_gib for vm in vms)),
        },
        "vms": vm_rows,
    }


def simulate_assignments(
    assignments: list[dict[str, Any]],
    vms: list[VM],
) -> dict[str, Any]:
    """Simulate task execution with per-VM CPU/RAM capacity constraints.

    All tasks are queued at simulation time 0. A VM starts as many queued tasks
    as it can fit, scanning the queue in assignment order and allowing a later
    smaller task to start if an earlier task currently does not fit. Runtime is
    the assigned task's estimated runtime from the optimization result.
    """
    if not assignments:
        raise RuntimeSimulationError("The result contains no assignments to simulate.")
    if not vms:
        raise RuntimeSimulationError("VM inventory is empty.")

    vm_by_id = {vm.vm_id: vm for vm in vms}
    if len(vm_by_id) != len(vms):
        raise RuntimeSimulationError("VM inventory contains duplicate VM IDs.")

    task_state: dict[str, dict[str, Any]] = {}
    per_vm_queue: dict[str, list[str]] = defaultdict(list)
    events: list[dict[str, Any]] = []
    event_seq = 0

    for row in assignments:
        try:
            task_id = str(row["task_id"])
            vm_id = str(row["vm_id"])
            cpu = int(row["cpu_cores"])
            memory = float(row["memory_gib"])
            runtime = float(row.get("estimated_runtime_seconds", row.get("runtime_seconds")))
            queue_position = int(row.get("queue_position", 1))
        except (KeyError, TypeError, ValueError) as exc:
            raise RuntimeSimulationError(f"Invalid assignment row: {row!r} ({exc})") from exc

        if task_id in task_state:
            raise RuntimeSimulationError(f"Duplicate task assignment: {task_id}.")
        if vm_id not in vm_by_id:
            raise RuntimeSimulationError(f"{task_id} references unknown VM {vm_id}.")
        if cpu <= 0 or memory <= 0 or not math.isfinite(memory):
            raise RuntimeSimulationError(f"{task_id} must request positive CPU and memory.")
        if runtime <= 0 or not math.isfinite(runtime):
            raise RuntimeSimulationError(f"{task_id} must have a positive finite runtime.")

        vm = vm_by_id[vm_id]
        if cpu > vm.vcpus or memory > vm.ram_gib:
            raise RuntimeSimulationError(
                f"Infeasible assignment: {task_id} requests {cpu} CPU / {memory} GiB, "
                f"but {vm_id} has {vm.vcpus} CPU / {vm.ram_gib} GiB."
            )
        task_state[task_id] = {
            "task_id": task_id,
            "vm_id": vm_id,
            "vm_sku": vm.sku,
            "cpu_cores": cpu,
            "memory_gib": memory,
            "runtime_seconds": runtime,
            "queue_position": queue_position,
            "status": "queued",
            "queued_at_seconds": 0.0,
            "started_at_seconds": None,
            "finished_at_seconds": None,
            "wait_seconds": None,
        }
        per_vm_queue[vm_id].append(task_id)

    for vm_id, queue in per_vm_queue.items():
        queue.sort(key=lambda tid: (task_state[tid]["queue_position"], tid))

    usage: dict[str, dict[str, Any]] = {
        vm.vm_id: {
            "cpu_used_cores": 0,
            "memory_used_gib": 0.0,
            "queued_task_ids": list(per_vm_queue.get(vm.vm_id, [])),
            "running_task_ids": set(),
        }
        for vm in vms
    }

    def log_event(at: float, event_type: str, task_id: str | None = None, details: dict | None = None) -> None:
        nonlocal event_seq
        event_seq += 1
        event: dict[str, Any] = {
            "sequence": event_seq,
            "time_seconds": _round(at),
            "event": event_type,
        }
        if task_id is not None:
            state = task_state[task_id]
            event.update({"task_id": task_id, "vm_id": state["vm_id"]})
        if details:
            event.update(details)
        events.append(event)

    for task_id in sorted(task_state):
        log_event(0.0, "queued", task_id)

    now = 0.0
    snapshots: list[dict[str, Any]] = []
    snapshots.append(_snapshot(now, vms, usage, task_state))
    finish_heap: list[tuple[float, int, str]] = []
    started_order = 0
    cpu_core_seconds = 0.0
    memory_gib_seconds = 0.0
    per_vm_cpu_seconds = {vm.vm_id: 0.0 for vm in vms}
    per_vm_memory_seconds = {vm.vm_id: 0.0 for vm in vms}
    peak_cpu_by_vm = {vm.vm_id: 0 for vm in vms}
    peak_memory_by_vm = {vm.vm_id: 0.0 for vm in vms}

    def dispatch_ready_tasks() -> bool:
        """Start every queued task that currently fits; return whether changed."""
        nonlocal started_order
        changed = False
        for vm in vms:
            vm_use = usage[vm.vm_id]
            queue = vm_use["queued_task_ids"]
            index = 0
            while index < len(queue):
                task_id = queue[index]
                task = task_state[task_id]
                fits_cpu = vm_use["cpu_used_cores"] + task["cpu_cores"] <= vm.vcpus
                fits_memory = vm_use["memory_used_gib"] + task["memory_gib"] <= vm.ram_gib + 1e-9
                if not (fits_cpu and fits_memory):
                    index += 1
                    continue
                queue.pop(index)
                vm_use["cpu_used_cores"] += task["cpu_cores"]
                vm_use["memory_used_gib"] += task["memory_gib"]
                vm_use["running_task_ids"].add(task_id)
                task["status"] = "running"
                task["started_at_seconds"] = _round(now)
                task["wait_seconds"] = _round(now - task["queued_at_seconds"])
                finish_at = now + task["runtime_seconds"]
                started_order += 1
                heapq.heappush(finish_heap, (finish_at, started_order, task_id))
                peak_cpu_by_vm[vm.vm_id] = max(peak_cpu_by_vm[vm.vm_id], vm_use["cpu_used_cores"])
                peak_memory_by_vm[vm.vm_id] = max(peak_memory_by_vm[vm.vm_id], vm_use["memory_used_gib"])
                log_event(now, "started", task_id, {
                    "cpu_cores_reserved": task["cpu_cores"],
                    "memory_gib_reserved": _round(task["memory_gib"]),
                    "estimated_finish_seconds": _round(finish_at),
                })
                changed = True
            # queue is mutable; it remains in original priority order for tasks not dispatched.
        return changed

    # Initial dispatch then event-driven completion/release/redispatch loop.
    dispatch_ready_tasks()
    snapshots.append(_snapshot(now, vms, usage, task_state))

    while finish_heap:
        next_finish = finish_heap[0][0]
        elapsed = next_finish - now
        if elapsed < -1e-9:
            raise RuntimeSimulationError("Internal event clock moved backwards.")
        if elapsed > 0:
            for vm in vms:
                vm_use = usage[vm.vm_id]
                cpu_core_seconds += vm_use["cpu_used_cores"] * elapsed
                memory_gib_seconds += vm_use["memory_used_gib"] * elapsed
                per_vm_cpu_seconds[vm.vm_id] += vm_use["cpu_used_cores"] * elapsed
                per_vm_memory_seconds[vm.vm_id] += vm_use["memory_used_gib"] * elapsed
        now = next_finish

        # Release all tasks ending at this event time before redispatching.
        while finish_heap and abs(finish_heap[0][0] - now) <= 1e-9:
            finished_at, _, task_id = heapq.heappop(finish_heap)
            task = task_state[task_id]
            vm_use = usage[task["vm_id"]]
            vm_use["cpu_used_cores"] -= task["cpu_cores"]
            vm_use["memory_used_gib"] -= task["memory_gib"]
            # Avoid tiny floating-point negatives after reservation release.
            if abs(vm_use["memory_used_gib"]) < 1e-9:
                vm_use["memory_used_gib"] = 0.0
            vm_use["running_task_ids"].remove(task_id)
            task["status"] = "completed"
            task["finished_at_seconds"] = _round(finished_at)
            log_event(now, "completed", task_id, {
                "cpu_cores_released": task["cpu_cores"],
                "memory_gib_released": _round(task["memory_gib"]),
            })

        snapshots.append(_snapshot(now, vms, usage, task_state))
        dispatch_ready_tasks()
        snapshots.append(_snapshot(now, vms, usage, task_state))

    if any(task["status"] != "completed" for task in task_state.values()):
        pending = [tid for tid, task in task_state.items() if task["status"] != "completed"]
        raise RuntimeSimulationError(f"Simulation stopped with uncompleted tasks: {pending[:10]}")

    makespan = now
    total_cpu_capacity_seconds = sum(vm.vcpus for vm in vms) * makespan
    total_memory_capacity_seconds = sum(vm.ram_gib for vm in vms) * makespan
    runtimes = [task["runtime_seconds"] for task in task_state.values()]
    waits = [float(task["wait_seconds"] or 0.0) for task in task_state.values()]
    metrics = {
        "task_count": len(task_state),
        "vm_count": len(vms),
        "completed_task_count": sum(1 for task in task_state.values() if task["status"] == "completed"),
        "makespan_seconds": _round(makespan),
        "average_task_runtime_seconds": _round(sum(runtimes) / len(runtimes)),
        "average_wait_seconds": _round(sum(waits) / len(waits)),
        "max_wait_seconds": _round(max(waits, default=0.0)),
        "max_concurrent_running_tasks": max((snap["task_counts"]["running"] for snap in snapshots), default=0),
        "total_cpu_core_seconds_used": _round(cpu_core_seconds),
        "total_memory_gib_seconds_used": _round(memory_gib_seconds),
        "aggregate_cpu_utilization_pct": _round(100 * cpu_core_seconds / total_cpu_capacity_seconds)
            if total_cpu_capacity_seconds else 0.0,
        "aggregate_memory_utilization_pct": _round(100 * memory_gib_seconds / total_memory_capacity_seconds)
            if total_memory_capacity_seconds else 0.0,
        "peak_cpu_used_cores_by_vm": peak_cpu_by_vm,
        "peak_memory_used_gib_by_vm": {k: _round(v) for k, v in peak_memory_by_vm.items()},
        "resource_safety": "CPU and memory reservations never exceed VM inventory capacity.",
        "runtime_interpretation": "Simulation uses estimated runtimes from the scheduling result; no real tasks or VMs are executed.",
        "dispatch_policy": "Initial queue order follows the optimization result; start any queued task that currently fits CPU and memory.",
    }

    final_vms = []
    for vm in vms:
        vm_use = usage[vm.vm_id]
        final_vms.append({
            "vm_id": vm.vm_id,
            "vm_sku": vm.sku,
            "status": "idle" if not vm_use["running_task_ids"] and not vm_use["queued_task_ids"] else "busy",
            "cpu_used_cores": vm_use["cpu_used_cores"],
            "cpu_available_cores": vm.vcpus - vm_use["cpu_used_cores"],
            "memory_used_gib": _round(vm_use["memory_used_gib"]),
            "memory_available_gib": _round(vm.ram_gib - vm_use["memory_used_gib"]),
            "queued_task_ids": list(vm_use["queued_task_ids"]),
            "running_task_ids": sorted(vm_use["running_task_ids"]),
            "completed_task_count": sum(
                1 for task in task_state.values()
                if task["vm_id"] == vm.vm_id and task["status"] == "completed"
            ),
        })

    completed_tasks = sorted(task_state.values(), key=lambda t: t["task_id"])
    return {
        "schema_version": "1.0",
        "simulation_type": "discrete_event_capacity_aware",
        "is_simulation": True,
        "result_provenance": "This simulates assignments from an optimization result; it does not deploy or execute real VMs/tasks.",
        "metrics": metrics,
        "tasks": completed_tasks,
        "vms": final_vms,
        "events": events,
        "snapshots": snapshots,
    }


def save_simulation_outputs(simulation: dict[str, Any], output_dir: str | Path) -> dict[str, str]:
    """Save full JSON plus event, task, and VM timeline CSV files."""
    outdir = Path(output_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    paths = {
        "simulation_json": outdir / "simulation_result.json",
        "events_json": outdir / "simulation_events.json",
        "task_states_csv": outdir / "task_states.csv",
        "vm_timeline_csv": outdir / "vm_resource_timeline.csv",
        "metrics_json": outdir / "simulation_metrics.json",
    }
    paths["simulation_json"].write_text(json.dumps(simulation, indent=2), encoding="utf-8")
    paths["events_json"].write_text(json.dumps(simulation["events"], indent=2), encoding="utf-8")
    paths["metrics_json"].write_text(json.dumps(simulation["metrics"], indent=2), encoding="utf-8")

    task_fields = [
        "task_id", "vm_id", "vm_sku", "cpu_cores", "memory_gib", "runtime_seconds",
        "queue_position", "status", "queued_at_seconds", "started_at_seconds",
        "finished_at_seconds", "wait_seconds",
    ]
    with paths["task_states_csv"].open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=task_fields)
        writer.writeheader()
        for task in simulation["tasks"]:
            writer.writerow({key: task.get(key) for key in task_fields})

    vm_fields = [
        "time_seconds", "vm_id", "vm_sku", "status", "cpu_used_cores", "cpu_available_cores",
        "cpu_utilization_pct", "memory_used_gib", "memory_available_gib", "memory_utilization_pct",
        "queued_task_count", "running_task_count", "completed_task_count", "queued_task_ids", "running_task_ids",
    ]
    with paths["vm_timeline_csv"].open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=vm_fields)
        writer.writeheader()
        for snapshot in simulation["snapshots"]:
            for vm_row in snapshot["vms"]:
                writer.writerow({key: vm_row.get(key) for key in vm_fields})
    return {key: str(path) for key, path in paths.items()}


def load_result_assignments(path: str | Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    path = Path(path)
    if not path.exists():
        raise RuntimeSimulationError(f"Scheduling result file not found: {path}")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RuntimeSimulationError(f"Scheduling result JSON is invalid: {exc}") from exc
    assignments = payload.get("assignments") if isinstance(payload, dict) else None
    if not isinstance(assignments, list) or not assignments:
        raise RuntimeSimulationError("Scheduling result must contain a non-empty 'assignments' array.")
    return payload, assignments
