"""FastAPI service and single-origin faculty dashboard for VM scheduling.

There are deliberately no HTTP endpoints for training or hyperparameter tuning.
Offline CLI commands remain the place for algorithm experiments.
"""
from __future__ import annotations
from pathlib import Path
import sys
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from vm_scheduler.inventory import load_inventory, inventory_summary
from vm_scheduler.models import Task
from vm_scheduler.workload import generate_tasks
from vm_scheduler.service import build_run_payload
from vm_scheduler.persistence import save_run, list_runs, get_run

INVENTORY_PATH = ROOT / "data" / "vm_inventory.json"
FRONTEND_PATH = ROOT / "frontend"
ALGORITHM_NAMES = ("milp", "hungarian", "ga")

app = FastAPI(
    title="VM Scheduling Optimization Engine API",
    version="1.0.0",
    description="Local VM assignment optimization and capacity-aware scheduling simulation. Not a cloud deployment API.",
)


class TaskInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task_id: str | None = Field(default=None, min_length=1, max_length=80)
    cpu_cores: int = Field(ge=1, le=512)
    memory_gib: float = Field(gt=0, le=65536, allow_inf_nan=False)
    baseline_runtime_seconds: float = Field(gt=0, le=10_000_000, allow_inf_nan=False)
    priority: int = Field(default=1, ge=1, le=5)
    workload_type: str = Field(default="general", min_length=1, max_length=80)


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    algorithm: Literal["milp", "hungarian", "ga"] = "milp"
    tasks: list[TaskInput] | None = Field(default=None, max_length=500)
    request_count: int = Field(default=50, ge=1, le=500)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)
    ga_population: int = Field(default=32, ge=4, le=200)
    ga_generations: int = Field(default=60, ge=1, le=500)
    milp_time_limit: float = Field(default=30.0, gt=0, le=300.0)


class GenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    requests: int = Field(default=50, ge=1, le=500)
    seed: int = Field(default=42, ge=0, le=2_147_483_647)


def get_vms():
    return load_inventory(INVENTORY_PATH)


def request_to_tasks(payload: ScheduleRequest, vms) -> list[Task]:
    if payload.tasks is None:
        return generate_tasks(payload.request_count, vms, payload.seed)
    if not payload.tasks:
        raise HTTPException(status_code=422, detail="If tasks is supplied, it must contain at least one task.")
    tasks = []
    for index, raw in enumerate(payload.tasks, start=1):
        row = raw.model_dump()
        row["task_id"] = row.get("task_id") or f"TASK-{index:04d}"
        tasks.append(Task(**row))
    if len({task.task_id for task in tasks}) != len(tasks):
        raise HTTPException(status_code=422, detail="Task IDs must be unique.")
    # Reject impossible tasks before entering any solver.
    for task in tasks:
        if not any(task.cpu_cores <= vm.vcpus and task.memory_gib <= vm.ram_gib for vm in vms):
            raise HTTPException(
                status_code=422,
                detail=f"No VM can fit task {task.task_id} ({task.cpu_cores} CPU / {task.memory_gib} GiB RAM).",
            )
    return tasks


def _execute(payload: ScheduleRequest):
    vms = get_vms()
    tasks = request_to_tasks(payload, vms)
    try:
        return build_run_payload(
            algorithm=payload.algorithm,
            tasks=tasks,
            vms=vms,
            seed=payload.seed,
            ga_population=payload.ga_population,
            ga_generations=payload.ga_generations,
            milp_time_limit=payload.milp_time_limit,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "version": app.version, "mode": "local simulation", "training_api": False}


@app.get("/api/v1/algorithms")
def algorithms():
    return {
        "algorithms": [
            {"id": "milp", "name": "MILP", "category": "mathematical optimization", "description": "Binary assignment formulation solved by SciPy/HiGHS; intended as an exact baseline when solved to optimality."},
            {"id": "hungarian", "name": "Hungarian", "category": "assignment algorithm", "description": "Minimum-cost one-to-one task-to-assignment-rank matching with eligibility constraints."},
            {"id": "ga", "name": "Genetic Algorithm", "category": "metaheuristic", "description": "Approximate evolutionary search using selection, crossover, mutation, and repair."},
        ],
        "note": "These are optimization algorithms, not trained machine-learning models.",
    }


@app.get("/api/v1/vms")
def vms():
    inventory = get_vms()
    return {
        **inventory_summary(inventory),
        "vms": [
            {"vm_id": vm.vm_id, "sku": vm.sku, "vcpus": vm.vcpus,
             "ram_gib": vm.ram_gib, "actual_hourly_price": vm.actual_hourly_price,
             "series": vm.series}
            for vm in inventory
        ],
    }


@app.post("/api/v1/workloads/generate")
def generate_workload(payload: GenerateRequest):
    vms = get_vms()
    tasks = generate_tasks(payload.requests, vms, payload.seed)
    return {
        "task_count": len(tasks),
        "seed": payload.seed,
        "provenance": "Synthetic tasks for simulation; not a real production trace.",
        "tasks": [task.__dict__ for task in tasks],
    }


@app.post("/api/v1/assignments/preview")
def preview_assignment(payload: ScheduleRequest):
    """Compute a schedule without writing it to run history."""
    return _execute(payload)


@app.post("/api/v1/assignments")
def create_assignment(payload: ScheduleRequest):
    result = _execute(payload)
    save_run(result)
    return result


@app.post("/api/v1/compare")
def compare_algorithms(payload: ScheduleRequest):
    """Run all three approaches on exactly the same task workload."""
    vms = get_vms()
    tasks = request_to_tasks(payload, vms)
    runs = []
    for algorithm in ALGORITHM_NAMES:
        try:
            run_payload = build_run_payload(
                algorithm=algorithm, tasks=tasks, vms=vms, seed=payload.seed,
                ga_population=payload.ga_population,
                ga_generations=payload.ga_generations,
                milp_time_limit=payload.milp_time_limit,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=422, detail=f"{algorithm}: {exc}") from exc
        save_run(run_payload)
        runs.append(run_payload)
    comparison = [{
        "run_id": run["run_id"],
        "algorithm": run["algorithm"],
        "solver_time_seconds": run["solver_time_seconds"],
        "solver_metadata": run["solver_metadata"],
        "objective_score": run["metrics"]["total_objective_cost"],
        "makespan_seconds": run["metrics"]["makespan_seconds"],
        "average_wait_seconds": run["metrics"]["average_wait_seconds"],
        "aggregate_cpu_utilization_pct": run["metrics"]["aggregate_cpu_utilization_pct"],
        "aggregate_memory_utilization_pct": run["metrics"]["aggregate_memory_utilization_pct"],
        "completed_task_count": run["metrics"]["completed_task_count"],
    } for run in runs]
    return {"task_count": len(tasks), "seed": payload.seed, "comparison": comparison, "runs": runs,
            "note": "All metrics derive from the same workload and capacity-aware simulator. Solver time is environment-dependent."}


@app.get("/api/v1/assignments")
def assignment_history(limit: int = Query(default=10, ge=1, le=100)):
    return {"runs": list_runs(limit)}


@app.get("/api/v1/metrics")
def aggregate_metrics():
    """Aggregate a recent-history window for external dashboards or demos."""
    recent = list_runs(100)
    if not recent:
        return {"recent_run_count": 0, "history_window": 100, "latest_run": None, "by_algorithm": {}}
    by_algorithm = {}
    for algorithm in ALGORITHM_NAMES:
        group = [row for row in recent if row["algorithm"] == algorithm]
        by_algorithm[algorithm] = {
            "run_count": len(group),
            "mean_makespan_seconds": round(sum(row["makespan_seconds"] for row in group) / len(group), 3) if group else None,
            "mean_objective_score": round(sum(row["objective_score"] for row in group) / len(group), 6) if group else None,
        }
    return {"recent_run_count": len(recent), "history_window": 100, "latest_run": recent[0], "by_algorithm": by_algorithm}


@app.get("/api/v1/assignments/{run_id}")
def assignment_details(run_id: str):
    result = get_run(run_id)
    if not result:
        raise HTTPException(status_code=404, detail="Run not found.")
    return result


@app.get("/api/v1/assignments/{run_id}/report.csv")
def assignment_csv_report(run_id: str):
    result = get_run(run_id)
    if not result:
        raise HTTPException(status_code=404, detail="Run not found.")
    import csv, io
    stream = io.StringIO()
    fields = ["task_id", "vm_id", "vm_sku", "cpu_cores", "memory_gib", "priority",
              "workload_type", "runtime_seconds", "started_at_seconds", "finished_at_seconds",
              "wait_seconds", "objective_cost", "status"]
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in result["assignments"]:
        writer.writerow({field: row.get(field) for field in fields})
    return Response(
        content=stream.getvalue(), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="vm-schedule-{run_id}.csv"'},
    )


# Mount last so API routes are matched before the SPA fallback.
if FRONTEND_PATH.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_PATH, html=True), name="dashboard")
