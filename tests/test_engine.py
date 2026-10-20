from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from vm_scheduler.inventory import load_inventory
from vm_scheduler.workload import generate_tasks
from vm_scheduler.runner import run_algorithm


def test_inventory_has_60_unique_profiles():
    vms = load_inventory(ROOT / "data/vm_inventory.json")
    assert len(vms) == 60
    assert len({vm.vm_id for vm in vms}) == 60


def test_each_scheduler_returns_a_valid_assignment():
    vms = load_inventory(ROOT / "data/vm_inventory.json")
    tasks = generate_tasks(12, vms, seed=7)
    for name in ("hungarian", "milp", "ga"):
        result = run_algorithm(name, tasks, vms, seed=7, ga_population=8, ga_generations=4, milp_time_limit=10)
        assignments = result["assignments"]
        assert len(assignments) == len(tasks)
        assert len({a["task_id"] for a in assignments}) == len(tasks)
        vm_by_id = {vm.vm_id: vm for vm in vms}
        for a in assignments:
            vm = vm_by_id[a["vm_id"]]
            assert a["cpu_cores"] <= vm.vcpus
            assert a["memory_gib"] <= vm.ram_gib
        assert result["metrics"]["makespan_seconds"] > 0


def test_runtime_simulator_runs_concurrent_tasks_and_releases_resources():
    from vm_scheduler.models import VM
    from vm_scheduler.runtime import simulate_assignments

    vm = VM(vm_id="VM-T", sku="TestVM", vcpus=4, ram_gib=8)
    assignments = [
        {"task_id": f"TASK-{i}", "vm_id": "VM-T", "cpu_cores": 2,
         "memory_gib": 3, "estimated_runtime_seconds": 10, "queue_position": i}
        for i in range(1, 5)
    ]

    result = simulate_assignments(assignments, [vm])
    assert result["metrics"]["completed_task_count"] == 4
    assert result["metrics"]["makespan_seconds"] == 20
    assert result["metrics"]["peak_cpu_used_cores_by_vm"]["VM-T"] == 4
    assert result["metrics"]["peak_memory_used_gib_by_vm"]["VM-T"] == 6
    assert result["metrics"]["average_wait_seconds"] == 5
    assert all(task["status"] == "completed" for task in result["tasks"])
    for snapshot in result["snapshots"]:
        for vm_row in snapshot["vms"]:
            assert vm_row["cpu_used_cores"] >= 0
            assert vm_row["cpu_available_cores"] >= 0
            assert vm_row["memory_used_gib"] >= 0
            assert vm_row["memory_available_gib"] >= 0
    assert result["metrics"]["max_concurrent_running_tasks"] == 2
    final_vm = result["vms"][0]
    assert final_vm["cpu_used_cores"] == 0
    assert final_vm["memory_used_gib"] == 0
    assert final_vm["status"] == "idle"


def test_runtime_simulator_enforces_memory_capacity():
    from vm_scheduler.models import VM
    from vm_scheduler.runtime import simulate_assignments

    vm = VM(vm_id="VM-M", sku="MemoryTest", vcpus=4, ram_gib=8)
    assignments = [
        {"task_id": f"TASK-{i}", "vm_id": "VM-M", "cpu_cores": 1,
         "memory_gib": 5, "estimated_runtime_seconds": 7, "queue_position": i}
        for i in range(1, 4)
    ]

    result = simulate_assignments(assignments, [vm])
    assert result["metrics"]["makespan_seconds"] == 21
    assert result["metrics"]["peak_memory_used_gib_by_vm"]["VM-M"] == 5
    assert result["metrics"]["peak_cpu_used_cores_by_vm"]["VM-M"] == 1


def test_runtime_simulator_rejects_infeasible_assignment():
    import pytest
    from vm_scheduler.models import VM
    from vm_scheduler.runtime import RuntimeSimulationError, simulate_assignments

    vm = VM(vm_id="VM-S", sku="SmallVM", vcpus=2, ram_gib=4)
    assignment = [{"task_id": "TASK-BAD", "vm_id": "VM-S", "cpu_cores": 3,
                   "memory_gib": 2, "estimated_runtime_seconds": 10}]
    with pytest.raises(RuntimeSimulationError, match="Infeasible assignment"):
        simulate_assignments(assignment, [vm])


def test_slots_expand_for_custom_workload_with_narrow_vm_eligibility():
    from vm_scheduler.models import VM, Task
    from vm_scheduler.runner import run_algorithm

    vms = [
        VM(vm_id="VM-ONLY", sku="FourCore", vcpus=4, ram_gib=8),
        VM(vm_id="VM-S1", sku="TwoCoreA", vcpus=2, ram_gib=8),
        VM(vm_id="VM-S2", sku="TwoCoreB", vcpus=2, ram_gib=8),
        VM(vm_id="VM-S3", sku="TwoCoreC", vcpus=2, ram_gib=8),
    ]
    tasks = [
        Task(task_id=f"NARROW-{i:02d}", cpu_cores=4, memory_gib=1,
             baseline_runtime_seconds=5 + i, priority=1)
        for i in range(1, 11)
    ]
    for name in ("milp", "hungarian", "ga"):
        result = run_algorithm(name, tasks, vms, seed=4, ga_population=6, ga_generations=3, milp_time_limit=5)
        assert len(result["assignments"]) == 10
        assert {row["vm_id"] for row in result["assignments"]} == {"VM-ONLY"}
        assert result["metrics"]["completed_task_count"] == 10
