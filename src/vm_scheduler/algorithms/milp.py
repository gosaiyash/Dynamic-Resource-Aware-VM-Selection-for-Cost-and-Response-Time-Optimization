from __future__ import annotations
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix


def run_milp(cost_matrix: np.ndarray, feasible: np.ndarray, seed: int = 42,
             time_limit: float = 30.0) -> tuple[list[int], dict]:
    """Solve the binary task-to-assignment-rank model with SciPy/HiGHS.

    x[i,j] = 1 iff task i is assigned to rank slot j. Every task gets exactly
    one slot; each slot hosts at most one task. CPU/RAM-incompatible variables
    are fixed to zero. A feasible incumbent at the time limit is returned only
    if it can be checked as a complete unique assignment; solver metadata says
    whether optimality was actually proven.
    """
    n, m = cost_matrix.shape
    var_count = n * m
    variable_indices = np.arange(var_count, dtype=np.int64)
    task_rows = np.repeat(np.arange(n, dtype=np.int64), m)
    slot_rows = n + np.tile(np.arange(m, dtype=np.int64), n)
    rows = np.concatenate([task_rows, slot_rows])
    cols = np.concatenate([variable_indices, variable_indices])
    data = np.ones(rows.size, dtype=float)
    matrix = coo_matrix((data, (rows, cols)), shape=(n + m, var_count)).tocsr()
    lower = np.concatenate([np.ones(n), np.zeros(m)])
    upper = np.ones(n + m)
    constraints = LinearConstraint(matrix, lower, upper)
    lb = np.zeros(var_count, dtype=float)
    ub = feasible.astype(float).reshape(-1)
    result = milp(
        c=cost_matrix.reshape(-1), integrality=np.ones(var_count, dtype=np.uint8),
        bounds=Bounds(lb, ub), constraints=constraints,
        options={"time_limit": float(time_limit), "presolve": True},
    )
    metadata = {
        "solver": "scipy.optimize.milp (HiGHS)",
        "status_code": int(result.status),
        "status_message": str(result.message),
        "success": bool(result.success),
        "optimality_proven": bool(result.success and result.status == 0),
        "mip_gap": float(result.mip_gap) if getattr(result, "mip_gap", None) is not None and np.isfinite(result.mip_gap) else None,
        "mip_node_count": int(result.mip_node_count) if getattr(result, "mip_node_count", None) is not None else None,
        "objective_value": float(result.fun) if getattr(result, "fun", None) is not None and np.isfinite(result.fun) else None,
    }
    if result.x is None:
        raise RuntimeError(f"MILP solver did not return a solution (status={result.status}: {result.message}).")
    x = result.x.reshape(n, m)
    chosen = np.argmax(x, axis=1)
    row_sums = np.rint(x).sum(axis=1)
    if (not np.all(feasible[np.arange(n), chosen]) or len(set(chosen.tolist())) != n
            or not np.all(row_sums == 1)):
        raise RuntimeError(f"MILP output failed feasibility validation (status={result.status}: {result.message}).")
    return chosen.tolist(), metadata
