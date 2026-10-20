"""Small SQLite persistence layer for local runs and benchmark history."""
from __future__ import annotations
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def database_path() -> Path:
    raw = os.environ.get("VM_SCHEDULER_DB")
    path = Path(raw) if raw else ROOT / "artifacts" / "scheduler.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(database_path(), timeout=20)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def initialize_database() -> None:
    with closing(connect()) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS schedule_runs (
                run_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                algorithm TEXT NOT NULL,
                task_count INTEGER NOT NULL,
                solver_time_seconds REAL NOT NULL,
                objective_score REAL NOT NULL,
                makespan_seconds REAL NOT NULL,
                average_wait_seconds REAL NOT NULL,
                payload_json TEXT NOT NULL
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_schedule_runs_created_at ON schedule_runs(created_at DESC)")
        db.commit()


def save_run(payload: dict[str, Any]) -> None:
    initialize_database()
    metrics = payload["metrics"]
    with closing(connect()) as db:
        db.execute("""
            INSERT OR REPLACE INTO schedule_runs
            (run_id, created_at, algorithm, task_count, solver_time_seconds,
             objective_score, makespan_seconds, average_wait_seconds, payload_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            payload["run_id"], payload["created_at"], payload["algorithm"],
            payload["task_count"], payload["solver_time_seconds"],
            metrics.get("total_objective_cost", 0.0), metrics.get("makespan_seconds", 0.0),
            metrics.get("average_wait_seconds", 0.0), json.dumps(payload, separators=(",", ":")),
        ))
        db.commit()


def list_runs(limit: int = 10) -> list[dict[str, Any]]:
    initialize_database()
    limit = max(1, min(int(limit), 100))
    with closing(connect()) as db:
        rows = db.execute("""
            SELECT run_id, created_at, algorithm, task_count, solver_time_seconds,
                   objective_score, makespan_seconds, average_wait_seconds
            FROM schedule_runs ORDER BY created_at DESC LIMIT ?
        """, (limit,)).fetchall()
    return [dict(row) for row in rows]


def get_run(run_id: str) -> dict[str, Any] | None:
    initialize_database()
    with closing(connect()) as db:
        row = db.execute("SELECT payload_json FROM schedule_runs WHERE run_id = ?", (run_id,)).fetchone()
    return json.loads(row["payload_json"]) if row else None
