# Architecture

## Components

- `data/vm_inventory.json`: source 60-VM simulation inventory.
- `data/sample_requests.json` and `data/workload_200.json`: example synthetic request sets.
- `src/vm_scheduler/inventory.py`: loads and validates VM metadata.
- `src/vm_scheduler/workload.py`: generates or loads task requests.
- `src/vm_scheduler/cost_model.py`: task/VM feasibility, synthetic runtime estimate, assignment-rank cost matrix.
- `src/vm_scheduler/algorithms/`: MILP, Hungarian, and GA optimizers.
- `src/vm_scheduler/runner.py`: runs an optimizer and measures its result using the common simulator.
- `src/vm_scheduler/runtime.py`: discrete-event CPU/RAM-aware execution simulator and CSV/JSON exports.
- `src/vm_scheduler/service.py`: shared orchestration for the API.
- `src/vm_scheduler/api.py`: FastAPI endpoints, local SQLite persistence, and dashboard static hosting.
- `frontend/`: responsive single-page dashboard implemented with HTML/CSS/vanilla JavaScript.
- `cli.py`: offline validation, workload generation, benchmarking, comparing, tuning and export.
- `artifacts/scheduler.sqlite3`: local persistent experiment history created when the API is used.

## Request flow

`Dashboard → FastAPI → workload validation → selected optimizer → common simulation → metrics/report → SQLite`

The CLI imports the same inventory, optimizer, simulation, and report code without going through HTTP. The HTTP API intentionally contains no training/tuning route. Offline experiments and GA parameter search are CLI-only workflows.

## API

- `GET /api/v1/health`
- `GET /api/v1/algorithms`
- `GET /api/v1/vms`
- `POST /api/v1/workloads/generate`
- `POST /api/v1/assignments/preview` (does not save history)
- `POST /api/v1/assignments` (creates one saved run)
- `POST /api/v1/compare` (runs all three methods on the same tasks)
- `GET /api/v1/assignments?limit=10`
- `GET /api/v1/metrics` (aggregates the most recent 100 saved runs)
- `GET /api/v1/assignments/{run_id}`
- `GET /api/v1/assignments/{run_id}/report.csv`

All services bind to `127.0.0.1` when started with `python server.py`, making this a local app by default. It does not deploy cloud resources or expose itself publicly.
