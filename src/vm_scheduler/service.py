"""Application service orchestration shared by CLI and HTTP API."""
from __future__ import annotations
from datetime import datetime, timezone
from dataclasses import asdict
import math
import uuid
from typing import Any

from .models import VM, Task
from .runner import run_algorithm
from .runtime import simulate_assignments


def build_run_payload(
    algorithm: str,
    tasks: list[Task],
    vms: list[VM],
    seed: int = 42,
    ga_population: int = 32,
    ga_generations: int = 60,
    milp_time_limit: float = 30.0,
) -> dict[str, Any]:
    result = run_algorithm(
        algorithm, tasks, vms, seed=seed,
        ga_population=ga_population, ga_generations=ga_generations,
        milp_time_limit=milp_time_limit,
    )
    # Re-run to obtain the event timeline for UI visualization and state detail.
    # This is still a synthetic discrete-event simulation, not cloud execution.
    simulation = simulate_assignments(result["assignments"], vms)
    task_details = {row["task_id"]: row for row in simulation["tasks"]}
    task_inputs = {task.task_id: task for task in tasks}

    assignments: list[dict[str, Any]] = []
    for assignment in result["assignments"]:
        row = dict(assignment)
        state = task_details[row["task_id"]]
        task = task_inputs[row["task_id"]]
        row.update({
            "priority": task.priority,
            "workload_type": task.workload_type,
            "status": state["status"],
            "queued_at_seconds": state["queued_at_seconds"],
            "started_at_seconds": state["started_at_seconds"],
            "finished_at_seconds": state["finished_at_seconds"],
            "wait_seconds": state["wait_seconds"],
            "runtime_seconds": state["runtime_seconds"],
        })
        assignments.append(row)

    assignments_by_vm: dict[str, list[dict[str, Any]]] = {vm.vm_id: [] for vm in vms}
    for row in assignments:
        assignments_by_vm[row["vm_id"]].append(row)
    peak_cpu = simulation["metrics"].get("peak_cpu_used_cores_by_vm", {})
    peak_memory = simulation["metrics"].get("peak_memory_used_gib_by_vm", {})
    vm_summary = []
    for vm in vms:
        rows = assignments_by_vm[vm.vm_id]
        cpu_peak = int(peak_cpu.get(vm.vm_id, 0))
        memory_peak = float(peak_memory.get(vm.vm_id, 0.0))
        vm_summary.append({
            "vm_id": vm.vm_id,
            "sku": vm.sku,
            "series": vm.series,
            "vcpus": vm.vcpus,
            "ram_gib": vm.ram_gib,
            "actual_hourly_price": vm.actual_hourly_price,
            "assigned_task_count": len(rows),
            "completed_task_count": sum(1 for row in rows if row["status"] == "completed"),
            "peak_cpu_used_cores": cpu_peak,
            "peak_cpu_utilization_pct": round(100 * cpu_peak / vm.vcpus, 2) if vm.vcpus else 0.0,
            "peak_memory_used_gib": round(memory_peak, 3),
            "peak_memory_utilization_pct": round(100 * memory_peak / vm.ram_gib, 2) if vm.ram_gib else 0.0,
            "assigned_task_ids": [r["task_id"] for r in rows],
        })

    # Compact timeline: retain global measures only and cap the number of points.
    snapshots = simulation["snapshots"]
    stride = max(1, math.ceil(len(snapshots) / 160))
    sampled = snapshots[::stride]
    if snapshots and sampled[-1] is not snapshots[-1]:
        sampled.append(snapshots[-1])
    total_cpu_capacity = sum(vm.vcpus for vm in vms)
    total_memory_capacity = sum(vm.ram_gib for vm in vms)
    timeline = []
    for snap in sampled:
        counts = snap["task_counts"]
        totals = snap["resource_totals"]
        timeline.append({
            "time_seconds": snap["time_seconds"],
            "queued": counts["queued"],
            "running": counts["running"],
            "completed": counts["completed"],
            "cpu_utilization_pct": round(100 * totals["cpu_used_cores"] / total_cpu_capacity, 2) if total_cpu_capacity else 0,
            "memory_utilization_pct": round(100 * totals["memory_used_gib"] / total_memory_capacity, 2) if total_memory_capacity else 0,
        })

    payload = {
        "run_id": uuid.uuid4().hex[:12],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "algorithm": algorithm,
        "seed": seed,
        "task_count": len(tasks),
        "requests": [asdict(task) for task in tasks],
        "vm_count": len(vms),
        "solver_time_seconds": result["solver_time_seconds"],
        "solver_metadata": result["solver_metadata"],
        "metrics": result["metrics"],
        "assignments": assignments,
        "vm_summary": vm_summary,
        "timeline": timeline,
        "simulation_summary": {
            "simulation_type": simulation["simulation_type"],
            "is_simulation": True,
            "resource_safety": simulation["metrics"]["resource_safety"],
            "dispatch_policy": simulation["metrics"]["dispatch_policy"],
            "result_provenance": simulation["result_provenance"],
        },
        "provenance": result["provenance"],
    }
    return payload
