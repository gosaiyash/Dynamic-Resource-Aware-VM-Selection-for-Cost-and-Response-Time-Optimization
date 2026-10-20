"""Transparent simulation-only assignment objective and task runtime estimates.

The VM catalog intentionally has no fabricated currency prices. The cost proxy
is dimensionless and can be replaced with published regional prices later.
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import linear_sum_assignment
from .models import Task, VM, Slot


def vm_is_feasible(task: Task, vm: VM) -> bool:
    """Check whether a task can fit on a VM when it is the only running task."""
    return task.cpu_cores <= vm.vcpus and task.memory_gib <= vm.ram_gib


def estimate_runtime(task: Task, vm: VM) -> float:
    """Estimate runtime from a documented synthetic vCPU scaling rule.

    This is not benchmark data for a real VM SKU. It assumes the provided task
    baseline was measured on a hypothetical 2-vCPU reference machine.
    """
    speed_factor = max(1.0, (vm.vcpus / 2.0) ** 0.85)
    return task.baseline_runtime_seconds / speed_factor


def create_slots(vms: list[VM], task_count: int, tasks: list[Task] | None = None) -> list[Slot]:
    """Create enough assignment-rank slots to admit a feasible matching.

    We start with a compact, balanced slot count. If a custom workload contains
    a group of tasks that only fit a subset of VMs, a bipartite matching check
    expands ranks only on the eligible VM group until every task has a feasible
    one-to-one task-slot match. This avoids both an unnecessarily huge matrix
    for normal workloads and false failures on tightly constrained workloads.

    A slot is optimizer bookkeeping, not a physical CPU core or VM instance.
    """
    if not vms:
        raise ValueError("VM inventory must not be empty.")
    if task_count < 1:
        raise ValueError("Task count must be at least 1.")
    if tasks is not None and len(tasks) != task_count:
        raise ValueError("task_count must equal the number of supplied tasks.")

    base_slots = max(1, int(np.ceil(task_count / len(vms))) + 1)
    per_vm_counts = [min(task_count, base_slots) for _ in vms]

    if tasks is not None:
        eligible_vm_sets = []
        for task in tasks:
            eligible = tuple(i for i, vm in enumerate(vms) if vm_is_feasible(task, vm))
            if not eligible:
                raise ValueError(
                    f"No VM in the inventory can satisfy {task.task_id}'s CPU/RAM requirements."
                )
            eligible_vm_sets.append(eligible)

        # The initial compact choice is normally sufficient. For narrow task
        # compatibility pools, use matching to find overloaded rank groups.
        for _attempt in range(task_count + 1):
            slots: list[Slot] = []
            for vm_index, vm in enumerate(vms):
                for slot_index in range(per_vm_counts[vm_index]):
                    slots.append(Slot(
                        slot_id=f"{vm.vm_id}-R{slot_index + 1:03d}", vm_id=vm.vm_id,
                        vm_index=vm_index, slot_index=slot_index,
                    ))
            if len(slots) < task_count:
                raise ValueError("Not enough assignment slots were created.")
            slot_vm_indices = np.asarray([slot.vm_index for slot in slots], dtype=int)
            feasible = np.zeros((task_count, len(slots)), dtype=bool)
            for task_index, eligible in enumerate(eligible_vm_sets):
                feasible[task_index, :] = np.isin(slot_vm_indices, np.asarray(eligible, dtype=int))

            # Minimizing 0/1e6 finds a maximum-cardinality feasible matching.
            rows, cols = linear_sum_assignment(np.where(feasible, 0.0, 1_000_000.0))
            invalid_rows = [int(row) for row, col in zip(rows, cols) if not feasible[row, col]]
            if not invalid_rows:
                return slots

            groups: dict[tuple[int, ...], list[int]] = {}
            for task_index in invalid_rows:
                groups.setdefault(eligible_vm_sets[task_index], []).append(task_index)
            changed = False
            for eligible, task_indices in groups.items():
                # Spread the matching deficit across each VM in the exact
                # eligibility group; the next iteration verifies intersections.
                increment = max(1, int(np.ceil(len(task_indices) / len(eligible))))
                for vm_index in eligible:
                    new_count = min(task_count, per_vm_counts[vm_index] + increment)
                    if new_count > per_vm_counts[vm_index]:
                        per_vm_counts[vm_index] = new_count
                        changed = True
            if not changed:
                raise ValueError("No complete feasible task-to-VM assignment exists for this workload.")

        raise ValueError("Could not build a complete feasible task-slot matching within the expansion limit.")

    slots: list[Slot] = []
    for vm_index, vm in enumerate(vms):
        for slot_index in range(per_vm_counts[vm_index]):
            slots.append(Slot(
                slot_id=f"{vm.vm_id}-R{slot_index + 1:03d}", vm_id=vm.vm_id,
                vm_index=vm_index, slot_index=slot_index,
            ))
    return slots


def build_cost_matrix(tasks: list[Task], vms: list[VM], slots: list[Slot]) -> tuple[np.ndarray, np.ndarray]:
    """Build task-to-assignment-rank costs and a task-specific feasibility mask.

    Objective terms (all dimensionless): 55% estimated runtime, 25% normalized
    capacity-cost proxy, and 20% rank/congestion proxy. These are experimental
    weights, not learned parameters or published cloud prices.
    """
    n, m = len(tasks), len(slots)
    cost = np.full((n, m), 1e6, dtype=float)
    feasible = np.zeros((n, m), dtype=bool)
    max_capacity = max(vm.vcpus * vm.ram_gib for vm in vms)
    max_base_runtime = max(t.baseline_runtime_seconds for t in tasks)
    max_slot = max(slot.slot_index for slot in slots) if slots else 1
    max_wait = max(1.0, max_slot * max_base_runtime)
    vm_by_id = {vm.vm_id: vm for vm in vms}

    for ti, task in enumerate(tasks):
        for si, slot in enumerate(slots):
            vm = vm_by_id[slot.vm_id]
            if not vm_is_feasible(task, vm):
                continue
            runtime = estimate_runtime(task, vm)
            runtime_component = runtime / max_base_runtime
            capacity_proxy = (vm.vcpus * vm.ram_gib / max_capacity) ** 0.5
            # Approximate how many tasks of this shape might fit concurrently.
            cpu_lanes = vm.vcpus / task.cpu_cores
            memory_lanes = vm.ram_gib / task.memory_gib
            estimated_parallelism = max(1.0, min(cpu_lanes, memory_lanes))
            wait_estimate = slot.slot_index * runtime / estimated_parallelism
            wait_component = wait_estimate / max_wait
            priority_weight = 1.0 + 0.10 * (task.priority - 1)
            score = (
                0.55 * runtime_component
                + 0.25 * capacity_proxy
                + 0.20 * wait_component * priority_weight
            )
            cost[ti, si] = score
            feasible[ti, si] = True
        if not feasible[ti].any():
            raise ValueError(
                f"No VM in the inventory can satisfy {task.task_id}'s CPU/RAM requirements."
            )

    if len(slots) < len(tasks):
        raise ValueError(f"Not enough assignment slots ({len(slots)}) for {len(tasks)} tasks.")
    return cost, feasible
