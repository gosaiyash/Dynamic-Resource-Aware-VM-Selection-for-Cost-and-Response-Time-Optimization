from __future__ import annotations
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from fastapi.testclient import TestClient
from vm_scheduler.api import app

client = TestClient(app)


def test_health_inventory_and_dashboard():
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["training_api"] is False

    inventory = client.get("/api/v1/vms")
    assert inventory.status_code == 200
    assert inventory.json()["vm_count"] == 60

    dashboard = client.get("/")
    assert dashboard.status_code == 200
    assert "VM scheduling" in dashboard.text
    assert 'id="requests"' in dashboard.text


def test_api_run_history_and_csv_export(tmp_path, monkeypatch):
    monkeypatch.setenv("VM_SCHEDULER_DB", str(tmp_path / "api-test.sqlite3"))
    response = client.post("/api/v1/assignments", json={
        "algorithm": "hungarian", "request_count": 8, "seed": 19,
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["algorithm"] == "hungarian"
    assert payload["task_count"] == 8
    assert payload["metrics"]["completed_task_count"] == 8
    assert len(payload["assignments"]) == 8
    generated = client.post("/api/v1/workloads/generate", json={"requests": 8, "seed": 19}).json()
    assert payload["requests"] == generated["tasks"]
    assert len(payload["vm_summary"]) == 60
    assert payload["simulation_summary"]["is_simulation"] is True

    history = client.get("/api/v1/assignments?limit=5")
    assert history.status_code == 200
    assert any(row["run_id"] == payload["run_id"] for row in history.json()["runs"])
    aggregate = client.get("/api/v1/metrics")
    assert aggregate.status_code == 200
    assert aggregate.json()["recent_run_count"] >= 1
    assert aggregate.json()["by_algorithm"]["hungarian"]["run_count"] >= 1

    detail = client.get(f"/api/v1/assignments/{payload['run_id']}")
    assert detail.status_code == 200
    assert detail.json()["run_id"] == payload["run_id"]
    assert detail.json()["requests"] == payload["requests"]

    report = client.get(f"/api/v1/assignments/{payload['run_id']}/report.csv")
    assert report.status_code == 200
    assert "text/csv" in report.headers["content-type"]
    assert "task_id,vm_id" in report.text


def test_api_rejects_duplicate_task_ids():
    response = client.post("/api/v1/assignments/preview", json={
        "algorithm": "hungarian",
        "tasks": [
            {"task_id": "DUP", "cpu_cores": 1, "memory_gib": 1, "baseline_runtime_seconds": 10},
            {"task_id": "DUP", "cpu_cores": 1, "memory_gib": 1, "baseline_runtime_seconds": 12},
        ],
    })
    assert response.status_code == 422


def test_compare_endpoint_runs_all_three_methods(tmp_path, monkeypatch):
    monkeypatch.setenv("VM_SCHEDULER_DB", str(tmp_path / "compare-test.sqlite3"))
    response = client.post("/api/v1/compare", json={
        "request_count": 6, "seed": 123, "ga_population": 4, "ga_generations": 2,
        "milp_time_limit": 5,
    })
    assert response.status_code == 200, response.text
    payload = response.json()
    assert {run["algorithm"] for run in payload["runs"]} == {"milp", "hungarian", "ga"}
    assert len(payload["comparison"]) == 3
    assert all(run["task_count"] == 6 for run in payload["runs"])
    assert all(run["metrics"]["completed_task_count"] == 6 for run in payload["runs"])
    assert all(run["requests"] == payload["runs"][0]["requests"] for run in payload["runs"])


def test_original_request_inputs_survive_scheduling_and_history(tmp_path, monkeypatch):
    monkeypatch.setenv("VM_SCHEDULER_DB", str(tmp_path / "request-inputs.sqlite3"))
    task = {"task_id": "DEMO-INPUT", "cpu_cores": 2, "memory_gib": 3.5,
            "baseline_runtime_seconds": 123.45, "priority": 5, "workload_type": "college-demo"}
    response = client.post("/api/v1/assignments", json={"algorithm": "hungarian", "tasks": [task]})
    assert response.status_code == 200, response.text
    run = response.json()
    assert run["requests"] == [task]
    assert run["assignments"][0]["runtime_seconds"] != task["baseline_runtime_seconds"]
    saved = client.get(f"/api/v1/assignments/{run['run_id']}").json()
    assert saved["requests"] == [task]
