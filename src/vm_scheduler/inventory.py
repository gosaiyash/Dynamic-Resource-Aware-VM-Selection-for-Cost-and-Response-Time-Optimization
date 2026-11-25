from __future__ import annotations
import json
from pathlib import Path
from .models import VM

class InventoryError(ValueError):
    pass

def load_inventory(path: str | Path, expected_count: int | None = 60) -> list[VM]:
    path = Path(path)
    if not path.exists():
        raise InventoryError(f"Inventory file not found: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise InventoryError(f"Inventory JSON is invalid: {exc}") from exc
    profiles = raw.get("profiles") if isinstance(raw, dict) else None
    if not isinstance(profiles, list) or not profiles:
        raise InventoryError("Expected a JSON object with a non-empty 'profiles' array.")
    vms: list[VM] = []
    for i, item in enumerate(profiles):
        try:
            vm = VM(
                vm_id=str(item["vm_id"]),
                sku=str(item["azure_sku"]),
                vcpus=int(item["vcpus"]),
                ram_gib=float(item["ram_value"]),
                actual_hourly_price=(float(item["actual_hourly_price"])
                    if item.get("actual_hourly_price") is not None else None),
                series=str(item["series"]) if item.get("series") else None,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise InventoryError(f"Profile at index {i} is missing a valid required field: {exc}") from exc
        if vm.vcpus <= 0 or vm.ram_gib <= 0:
            raise InventoryError(f"{vm.vm_id} has non-positive CPU or RAM capacity.")
        vms.append(vm)
    ids = [vm.vm_id for vm in vms]
    if len(set(ids)) != len(ids):
        raise InventoryError("VM IDs must be unique.")
    if expected_count is not None and len(vms) != expected_count:
        raise InventoryError(f"Expected {expected_count} VM profiles but found {len(vms)}.")
    return vms

def inventory_summary(vms: list[VM]) -> dict:
    return {
        "vm_count": len(vms),
        "min_vcpus": min(vm.vcpus for vm in vms),
        "max_vcpus": max(vm.vcpus for vm in vms),
        "min_ram_gib": min(vm.ram_gib for vm in vms),
        "max_ram_gib": max(vm.ram_gib for vm in vms),
        "profiles_with_actual_hourly_price": sum(vm.actual_hourly_price is not None for vm in vms),
        "note": "Inventory profiles describe VM SKU configurations; no real VMs are deployed.",
    }
