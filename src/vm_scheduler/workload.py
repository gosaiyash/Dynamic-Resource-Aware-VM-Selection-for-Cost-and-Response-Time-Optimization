from __future__ import annotations
import json
import random
import math
from pathlib import Path
from .models import Task, VM

def generate_tasks(count: int, vms: list[VM], seed: int = 42) -> list[Task]:
    if count < 1:
        raise ValueError("Request count must be at least 1.")
    rng = random.Random(seed)
    # Use feasible small-to-medium VM profiles as workload templates. This gives
    # more varied CPU/RAM demands without routinely creating tasks that only a
    # handful of giant profiles can serve.
    templates = [vm for vm in vms if vm.vcpus <= 16 and vm.ram_gib <= 64]
    if not templates:
        templates = list(vms)
    result: list[Task] = []
    for i in range(count):
        template = rng.choice(templates)
        cpu = rng.randint(1, max(1, min(template.vcpus, 16)))
        memory = round(rng.uniform(0.25, max(0.5, min(template.ram_gib, 64.0))), 2)
        # Use task-specific runtime estimates measured on a hypothetical 2-vCPU baseline.
        baseline_runtime = round(rng.uniform(15.0, 240.0), 2)
        priority = rng.randint(1, 5)
        kind = rng.choice(["general", "memory-light", "compute-heavy"])
        result.append(Task(
            task_id=f"TASK-{i + 1:04d}", cpu_cores=cpu, memory_gib=memory,
            baseline_runtime_seconds=baseline_runtime, priority=priority,
            workload_type=kind,
        ))
    return result

def save_tasks(tasks: list[Task], path: str | Path, seed: int | None = None) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "task_count": len(tasks), "seed": seed,
        "provenance": "Synthetic workload generated for simulation; not a real production trace.",
        "tasks": [task.__dict__ for task in tasks],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

def load_tasks(path: str | Path) -> list[Task]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = raw.get("tasks") if isinstance(raw, dict) else raw
    if not isinstance(rows, list) or not rows:
        raise ValueError("Task file must contain a non-empty 'tasks' list.")
    tasks = [Task(
        task_id=str(r["task_id"]), cpu_cores=int(r["cpu_cores"]),
        memory_gib=float(r["memory_gib"]),
        baseline_runtime_seconds=float(r["baseline_runtime_seconds"]),
        priority=int(r.get("priority", 1)), workload_type=str(r.get("workload_type", "general")),
    ) for r in rows]
    if len({t.task_id for t in tasks}) != len(tasks):
        raise ValueError("Task IDs must be unique.")
    for task in tasks:
        if (task.cpu_cores <= 0 or task.memory_gib <= 0 or task.baseline_runtime_seconds <= 0
                or not math.isfinite(task.memory_gib) or not math.isfinite(task.baseline_runtime_seconds)):
            raise ValueError(f"Invalid positive resource/runtime requirement for {task.task_id}.")
    return tasks
