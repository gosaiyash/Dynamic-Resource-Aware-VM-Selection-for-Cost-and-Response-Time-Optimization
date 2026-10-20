from __future__ import annotations
import random
import numpy as np


def _objective(chromosome: list[int], cost: np.ndarray, feasible: np.ndarray) -> float:
    cols = np.asarray(chromosome, dtype=int)
    rows = np.arange(len(chromosome))
    if len(set(chromosome)) != len(chromosome) or not feasible[rows, cols].all():
        return float("inf")
    return float(cost[rows, cols].sum())


def _find_feasible_matching(cost: np.ndarray, feasible: np.ndarray, rng: random.Random) -> list[int]:
    """Find a feasible unique-slot matching using augmenting paths, not Hungarian.

    This is a repair/initialization helper for the GA. It is not used to optimize
    the objective; randomized candidate ordering helps create population diversity.
    """
    n, m = feasible.shape
    slot_owner: dict[int, int] = {}
    task_order = list(range(n))
    rng.shuffle(task_order)
    task_order.sort(key=lambda i: int(feasible[i].sum()))
    adjacency: list[list[int]] = []
    for i in range(n):
        candidates = [int(j) for j in np.flatnonzero(feasible[i])]
        rng.shuffle(candidates)
        candidates.sort(key=lambda j: float(cost[i, j]) + rng.random() * 0.05)
        adjacency.append(candidates)

    def augment(task_idx: int, seen_slots: set[int]) -> bool:
        for slot_idx in adjacency[task_idx]:
            if slot_idx in seen_slots:
                continue
            seen_slots.add(slot_idx)
            previous_owner = slot_owner.get(slot_idx)
            if previous_owner is None or augment(previous_owner, seen_slots):
                slot_owner[slot_idx] = task_idx
                return True
        return False

    for task_idx in task_order:
        if not augment(task_idx, set()):
            raise RuntimeError("GA could not construct a complete feasible task-slot matching.")
    chromosome = [-1] * n
    for slot_idx, task_idx in slot_owner.items():
        chromosome[task_idx] = slot_idx
    return chromosome


def _make_individual(cost: np.ndarray, feasible: np.ndarray, rng: random.Random) -> list[int]:
    """Construct a randomized greedy valid assignment, with matching fallback."""
    n, m = feasible.shape
    if m < n:
        raise RuntimeError("The assignment matrix has fewer slots than tasks.")
    available = set(range(m))
    chromosome = [-1] * n
    order = list(range(n))
    rng.shuffle(order)
    order.sort(key=lambda i: int(feasible[i].sum()))
    for task_idx in order:
        candidates = [int(j) for j in np.flatnonzero(feasible[task_idx]) if int(j) in available]
        if not candidates:
            return _find_feasible_matching(cost, feasible, rng)
        # Randomize within a small set of good candidates, instead of always
        # creating the same greedy chromosome.
        rng.shuffle(candidates)
        candidates.sort(key=lambda j: float(cost[task_idx, j]) + rng.random() * 0.08)
        selected = rng.choice(candidates[:min(6, len(candidates))])
        chromosome[task_idx] = selected
        available.remove(selected)
    if _objective(chromosome, cost, feasible) == float("inf"):
        return _find_feasible_matching(cost, feasible, rng)
    return chromosome


def _crossover(a: list[int], b: list[int], rng: random.Random) -> list[int]:
    """Order crossover keeps chromosomes as unique permutations of slot IDs."""
    n = len(a)
    if n < 2:
        return a.copy()
    left, right = sorted(rng.sample(range(n), 2))
    child = [-1] * n
    child[left:right + 1] = a[left:right + 1]
    used = set(child[left:right + 1])
    fill = [slot for slot in b if slot not in used]
    cursor = 0
    for i in list(range(0, left)) + list(range(right + 1, n)):
        child[i] = fill[cursor]
        cursor += 1
    return child


def _repair(chromosome: list[int], cost: np.ndarray, feasible: np.ndarray, rng: random.Random) -> list[int]:
    """Preserve valid genes where possible and fill invalid/duplicate genes."""
    n, m = feasible.shape
    used: set[int] = set()
    repaired = chromosome.copy()
    remaining: list[int] = []
    for task_idx, slot_idx in enumerate(repaired):
        if 0 <= slot_idx < m and slot_idx not in used and feasible[task_idx, slot_idx]:
            used.add(slot_idx)
        else:
            repaired[task_idx] = -1
            remaining.append(task_idx)
    available = set(range(m)) - used
    rng.shuffle(remaining)
    remaining.sort(key=lambda i: int(np.sum(feasible[i, list(available)])) if available else 0)
    for task_idx in remaining:
        candidates = [int(j) for j in np.flatnonzero(feasible[task_idx]) if int(j) in available]
        if not candidates:
            return _find_feasible_matching(cost, feasible, rng)
        rng.shuffle(candidates)
        candidates.sort(key=lambda j: float(cost[task_idx, j]) + rng.random() * 0.08)
        selected = rng.choice(candidates[:min(6, len(candidates))])
        repaired[task_idx] = selected
        available.remove(selected)
    if _objective(repaired, cost, feasible) == float("inf"):
        return _find_feasible_matching(cost, feasible, rng)
    return repaired


def _mutate(chromosome: list[int], cost: np.ndarray, feasible: np.ndarray,
            rng: random.Random, rate: float) -> list[int]:
    """Try a slot move or feasible swap; preserve a valid chromosome."""
    child = chromosome.copy()
    if rng.random() >= rate or len(child) < 1:
        return child
    n, m = feasible.shape
    task_idx = rng.randrange(n)
    used = set(child)
    alternatives = [int(j) for j in np.flatnonzero(feasible[task_idx]) if int(j) not in used]
    if alternatives:
        alternatives.sort(key=lambda j: float(cost[task_idx, j]) + rng.random() * 0.10)
        child[task_idx] = rng.choice(alternatives[:min(10, len(alternatives))])
        return child
    other = rng.randrange(n - 1) if n > 1 else task_idx
    if n > 1 and other >= task_idx:
        other += 1
    if n > 1:
        a, b = child[task_idx], child[other]
        if feasible[task_idx, b] and feasible[other, a]:
            child[task_idx], child[other] = b, a
    return child


def run_genetic(cost_matrix: np.ndarray, feasible: np.ndarray, seed: int = 42,
                population_size: int = 32, generations: int = 60, mutation_rate: float = 0.2) -> list[int]:
    """Minimize assignment score through GA operators; no exact solver seeds it."""
    rng = random.Random(seed)
    population_size = max(4, int(population_size))
    population = [_make_individual(cost_matrix, feasible, rng) for _ in range(population_size)]
    scores = [_objective(ind, cost_matrix, feasible) for ind in population]
    best_idx = int(np.argmin(scores))
    best = population[best_idx].copy()
    best_score = scores[best_idx]

    for _ in range(max(1, int(generations))):
        ranked = sorted(zip(scores, population), key=lambda pair: pair[0])
        elite_count = max(1, population_size // 8)
        next_population = [ind.copy() for _, ind in ranked[:elite_count]]
        while len(next_population) < population_size:
            def tournament() -> list[int]:
                candidates = rng.sample(ranked, k=min(3, len(ranked)))
                return min(candidates, key=lambda pair: pair[0])[1]
            child = _crossover(tournament(), tournament(), rng)
            child = _repair(child, cost_matrix, feasible, rng)
            child = _mutate(child, cost_matrix, feasible, rng, mutation_rate)
            if rng.random() < 0.03:
                child = _make_individual(cost_matrix, feasible, rng)
            next_population.append(child)
        population = next_population
        scores = [_objective(ind, cost_matrix, feasible) for ind in population]
        idx = int(np.argmin(scores))
        if scores[idx] < best_score:
            best_score, best = scores[idx], population[idx].copy()

    if not np.isfinite(best_score):
        raise RuntimeError("GA could not create a feasible schedule.")
    return best
