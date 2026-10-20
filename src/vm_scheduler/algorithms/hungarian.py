from __future__ import annotations
import numpy as np
from scipy.optimize import linear_sum_assignment

def run_hungarian(cost_matrix: np.ndarray, feasible: np.ndarray, seed: int = 42) -> list[int]:
    """Minimum-cost one-to-one task-to-slot assignment using SciPy's Hungarian solver."""
    large = 1e6
    matrix = np.where(feasible, cost_matrix, large)
    rows, cols = linear_sum_assignment(matrix)
    if len(rows) != cost_matrix.shape[0] or not np.all(feasible[rows, cols]):
        raise RuntimeError("Hungarian solver could not find a complete feasible assignment.")
    result = np.empty(cost_matrix.shape[0], dtype=int)
    result[rows] = cols
    return result.tolist()
