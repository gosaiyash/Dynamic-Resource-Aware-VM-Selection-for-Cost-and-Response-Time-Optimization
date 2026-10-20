from __future__ import annotations
from collections import defaultdict
from .models import Task, VM, Slot, TaskAssignment
from .cost_model import estimate_runtime


def build_assignments(tasks: list[Task], vms: list[VM], slots: list[Slot], chosen_slot_indices: list[int], cost_matrix) -> list[TaskAssignment]:
    """Turn task->slot choices into a sequential per-VM schedule for this MVP."""
    if len(chosen_slot_indices) != len(tasks):
        raise ValueError("Scheduler did not assign every task.")
    if len(set(chosen_slot_indices)) != len(chosen_slot_indices):
        raise ValueError("Scheduler assigned more than one task to the same slot.")
    vm_by_id = {vm.vm_id: vm for vm in vms}
    grouped = defaultdict(list)
    for task_idx, slot_idx in enumerate(chosen_slot_indices):
        if slot_idx < 0 or slot_idx >= len(slots):
            raise ValueError(f"Invalid slot index: {slot_idx}")
        slot = slots[slot_idx]
        task, vm = tasks[task_idx], vm_by_id[slots[slot_idx].vm_id]
        if task.cpu_cores > vm.vcpus or task.memory_gib > vm.ram_gib:
            raise ValueError(f"Infeasible assignment: {task.task_id} -> {vm.vm_id}")
        grouped[vm.vm_id].append((slot.slot_index, task_idx, slot_idx))

    task_by_id = {t.task_id: t for t in tasks}
    task_idx_by_id = {t.task_id: i for i, t in enumerate(tasks)}
    assignments: list[TaskAssignment] = []
    for vm_id, items in grouped.items():
        vm = vm_by_id[vm_id]
        # Slots define an ordering; compress any gaps when producing execution time.
        items.sort(key=lambda it: (it[0], tasks[it[1]].task_id))
        current_time = 0.0
        for queue_position, (_, task_idx, slot_idx) in enumerate(items, start=1):
            task = tasks[task_idx]
            runtime = estimate_runtime(task, vm)
            start = current_time
            finish = start + runtime
            assignments.append(TaskAssignment(
                task_id=task.task_id, vm_id=vm.vm_id, vm_sku=vm.sku,
                slot_index=slots[slot_idx].slot_index, queue_position=queue_position,
                cpu_cores=task.cpu_cores, memory_gib=task.memory_gib,
                estimated_runtime_seconds=round(runtime, 3),
                estimated_start_seconds=round(start, 3),
                estimated_finish_seconds=round(finish, 3),
                estimated_wait_seconds=round(start, 3),
                objective_cost=float(cost_matrix[task_idx, slot_idx]),
            ))
            current_time = finish
    assignments.sort(key=lambda a: a.task_id)
    return assignments


def compute_metrics(assignments: list[TaskAssignment], vms: list[VM]) -> dict:
    if not assignments:
        return {}
    makespan = max(a.estimated_finish_seconds for a in assignments)
    total_runtime = sum(a.estimated_runtime_seconds for a in assignments)
    total_cpu_seconds = sum(a.cpu_cores * a.estimated_runtime_seconds for a in assignments)
    total_memory_gib_seconds = sum(a.memory_gib * a.estimated_runtime_seconds for a in assignments)
    total_vcpu_seconds = sum(vm.vcpus for vm in vms) * makespan
    total_ram_gib_seconds = sum(vm.ram_gib for vm in vms) * makespan
    return {
        "task_count": len(assignments),
        "vm_count": len(vms),
        "makespan_seconds": round(makespan, 3),
        "average_task_runtime_seconds": round(total_runtime / len(assignments), 3),
        "average_wait_seconds": round(sum(a.estimated_wait_seconds for a in assignments) / len(assignments), 3),
        "total_estimated_runtime_seconds": round(total_runtime, 3),
        "aggregate_cpu_utilization_pct": round(100 * total_cpu_seconds / total_vcpu_seconds, 3) if total_vcpu_seconds else 0,
        "aggregate_memory_utilization_pct": round(100 * total_memory_gib_seconds / total_ram_gib_seconds, 3) if total_ram_gib_seconds else 0,
        "total_objective_cost": round(sum(a.objective_cost for a in assignments), 6),
        "cost_interpretation": "Dimensionless objective score; not currency or a cloud bill.",
        "runtime_interpretation": "Estimated using a simplified vCPU scaling rule; not measured VM performance.",
        "execution_model": "Each VM executes its assigned tasks sequentially; different VMs run in parallel.",
    }
