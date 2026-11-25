from __future__ import annotations
from dataclasses import asdict, dataclass
from typing import Any

@dataclass(frozen=True)
class VM:
    vm_id: str
    sku: str
    vcpus: int
    ram_gib: float
    actual_hourly_price: float | None = None
    series: str | None = None

@dataclass(frozen=True)
class Task:
    task_id: str
    cpu_cores: int
    memory_gib: float
    baseline_runtime_seconds: float
    priority: int = 1
    workload_type: str = "general"

@dataclass(frozen=True)
class Slot:
    slot_id: str
    vm_id: str
    vm_index: int
    slot_index: int

@dataclass
class TaskAssignment:
    task_id: str
    vm_id: str
    vm_sku: str
    slot_index: int
    queue_position: int
    cpu_cores: int
    memory_gib: float
    estimated_runtime_seconds: float
    estimated_start_seconds: float
    estimated_finish_seconds: float
    estimated_wait_seconds: float
    objective_cost: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
