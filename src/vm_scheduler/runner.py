from __future__ import annotations
import csv, json, time
from pathlib import Path
from .models import VM, Task
from .cost_model import create_slots, build_cost_matrix
from .simulation import build_assignments
from .runtime import simulate_assignments
from .algorithms import ALGORITHMS


def run_algorithm(name: str, tasks: list[Task], vms: list[VM], seed: int = 42,
                  ga_population: int = 32, ga_generations: int = 60,
                  milp_time_limit: float = 30.0) -> dict:
    """Run an assignment optimizer and evaluate it in the common simulator.

    The three optimizers see the same task-slot cost matrix. All final scheduling
    metrics come from the same CPU/RAM-constrained discrete-event simulator, so
    makespan and waiting-time comparisons are on a consistent basis.
    """
    if not tasks:
        raise ValueError("At least one task is required.")
    if name not in ALGORITHMS:
        raise ValueError(f"Unknown algorithm '{name}'. Choose from {', '.join(ALGORITHMS)}.")
    slots = create_slots(vms, len(tasks), tasks)
    cost, feasible = build_cost_matrix(tasks, vms, slots)
    solver = ALGORITHMS[name]
    start = time.perf_counter()
    if name == "ga":
        chosen = solver(cost, feasible, seed=seed, population_size=ga_population, generations=ga_generations)
        solver_metadata = {
            "solver": "custom Genetic Algorithm",
            "optimality_proven": False,
            "note": "Approximate stochastic search; no global-optimum guarantee.",
        }
    elif name == "milp":
        chosen, solver_metadata = solver(cost, feasible, seed=seed, time_limit=milp_time_limit)
    else:
        chosen = solver(cost, feasible, seed=seed)
        solver_metadata = {
            "solver": "scipy.optimize.linear_sum_assignment",
            "optimality_proven": True,
            "optimality_scope": "Exact for this task-to-assignment-rank cost matrix, not for every unrestricted dynamic scheduling formulation.",
        }
    solve_seconds = time.perf_counter() - start
    assignments = build_assignments(tasks, vms, slots, chosen, cost)
    simulation = simulate_assignments([a.to_dict() for a in assignments], vms)
    simulated_by_id = {row["task_id"]: row for row in simulation["tasks"]}
    assignment_rows = []
    for assignment in assignments:
        row = assignment.to_dict()
        actual = simulated_by_id[row["task_id"]]
        row.update({
            "simulated_status": actual["status"],
            "simulated_start_seconds": actual["started_at_seconds"],
            "simulated_finish_seconds": actual["finished_at_seconds"],
            "simulated_wait_seconds": actual["wait_seconds"],
            "simulated_runtime_seconds": actual["runtime_seconds"],
        })
        assignment_rows.append(row)
    metrics = dict(simulation["metrics"])
    total_cpu_capacity = sum(vm.vcpus for vm in vms)
    total_memory_capacity = sum(vm.ram_gib for vm in vms)
    metrics["peak_aggregate_cpu_utilization_pct"] = round(max((
        100 * snap["resource_totals"]["cpu_used_cores"] / total_cpu_capacity
        for snap in simulation["snapshots"]
    ), default=0.0), 3) if total_cpu_capacity else 0.0
    metrics["peak_aggregate_memory_utilization_pct"] = round(max((
        100 * snap["resource_totals"]["memory_used_gib"] / total_memory_capacity
        for snap in simulation["snapshots"]
    ), default=0.0), 3) if total_memory_capacity else 0.0
    metrics["total_objective_cost"] = round(sum(a.objective_cost for a in assignments), 6)
    metrics["objective_interpretation"] = "Dimensionless assignment score; not currency or a cloud bill."
    metrics["runtime_interpretation"] = "Task runtimes are synthetic estimates; this is not measured SKU performance."
    return {
        "schema_version": "1.0",
        "algorithm": name,
        "seed": seed,
        "solver_time_seconds": round(solve_seconds, 6),
        "solver_metadata": solver_metadata,
        "metrics": metrics,
        "assignments": assignment_rows,
        "provenance": {
            "task_data": "Synthetic requests or user-provided request JSON.",
            "vm_data": "Static VM SKU profiles; no real Azure VMs deployed.",
            "cost_model": "Normalized dimensionless objective; inventory currency prices are not available.",
            "runtime_model": "Simple vCPU scaling assumption, not empirically calibrated.",
            "evaluation": "Common CPU/RAM constrained discrete-event simulator used for final schedule metrics.",
        },
    }


def save_result(result: dict, path: str | Path) -> None:
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")


def save_comparison(results: list[dict], path: str | Path) -> None:
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["algorithm", "solver_time_seconds", "total_objective_cost", "makespan_seconds",
              "average_wait_seconds", "max_wait_seconds", "aggregate_cpu_utilization_pct",
              "aggregate_memory_utilization_pct", "peak_aggregate_cpu_utilization_pct", "peak_aggregate_memory_utilization_pct",
              "completed_task_count", "solver_optimality_proven", "solver_status_message"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields); writer.writeheader()
        for result in results:
            m = result["metrics"]
            writer.writerow({
                "algorithm": result["algorithm"],
                "solver_time_seconds": result["solver_time_seconds"],
                "total_objective_cost": m["total_objective_cost"],
                "makespan_seconds": m["makespan_seconds"],
                "average_wait_seconds": m["average_wait_seconds"],
                "max_wait_seconds": m["max_wait_seconds"],
                "aggregate_cpu_utilization_pct": m["aggregate_cpu_utilization_pct"],
                "aggregate_memory_utilization_pct": m["aggregate_memory_utilization_pct"],
                "peak_aggregate_cpu_utilization_pct": m["peak_aggregate_cpu_utilization_pct"],
                "peak_aggregate_memory_utilization_pct": m["peak_aggregate_memory_utilization_pct"],
                "completed_task_count": m["completed_task_count"],
                "solver_optimality_proven": result["solver_metadata"].get("optimality_proven", False),
                "solver_status_message": result["solver_metadata"].get("status_message", result["solver_metadata"].get("optimality_scope", "")),
            })
