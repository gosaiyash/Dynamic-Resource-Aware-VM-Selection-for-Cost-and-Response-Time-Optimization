# Mathematical model and algorithm interpretation

## Problem

Given synthetic tasks `i` and a static inventory of candidate VM profiles `j`, assign every task to a VM that can individually fit the task's CPU and RAM demand. Each task has a synthetic baseline runtime, priority, CPU request, and memory request.

The VM inventory records SKU capacity metadata. No VM is deployed and no actual price is available in the supplied inventory.

## Decision variables

The implementation makes a cost matrix over task `i` and assignment-rank slot `s`:

`x[i,s] = 1` when task `i` takes assignment slot `s`, otherwise 0.

Each slot belongs to one VM and has an ordinal rank used as a simple congestion/load proxy. It is an optimizer bookkeeping slot; it is not a VM core or a promise that a physical VM runs only one task at a time.

## Objective

Minimize the sum of task-to-slot scores:

`minimize Σ_i Σ_s c[i,s] * x[i,s]`

The score is dimensionless and currently combines:

- 55% normalized estimated runtime;
- 25% square-root-normalized vCPU × RAM capacity proxy;
- 20% normalized assignment-rank delay proxy, adjusted slightly by priority.

These are experimental design weights, not prices, learned coefficients, or claims about Azure performance.

## Constraints

- Every task is assigned exactly once.
- Every assignment-rank slot is used at most once.
- A task-slot variable is available only when its task's CPU and memory requests individually fit the slot's VM.
- During simulated execution, aggregate running task CPU and RAM reservations must remain within each VM profile's vCPU and RAM capacity.

The assignment model does not currently include time-indexed CPU/RAM constraints inside the MILP. Instead, all three assignment algorithms are evaluated in a shared discrete-event simulator that checks concurrency and resource release. Therefore the optimization objective is a proxy and the simulated makespan/wait metrics are the common post-assignment performance measures.

## Three algorithms

### MILP

SciPy's `milp` / HiGHS solver optimizes a binary linear assignment formulation. An exact optimum is guaranteed only if the solver completes with an optimal status; a feasible result under a time limit is not the same as a proof of optimality.

### Hungarian

SciPy's `linear_sum_assignment` solves the minimum-cost one-to-one task-to-assignment-slot problem. Multiple slots belong to the same VM, so the final mapping can assign several tasks to a VM. It is not directly the classic unrestricted multi-task capacity-constrained scheduling formulation.

### Genetic Algorithm

The GA uses candidate task-slot assignments, tournament selection, elitism, order crossover, mutation, and a feasibility repair step. It is an approximate metaheuristic and does not guarantee a global optimum. Population size and generation count are experimental tuning options.

## Common evaluation

After assignment, each approach is evaluated using the same event-driven simulator:

1. All tasks are queued at time zero on their chosen VM.
2. The dispatcher starts any queued task that currently fits available CPU and RAM.
3. A completion event releases that task's CPU and RAM reservation.
4. The dispatcher starts newly feasible tasks and continues until the queue is complete.

Common metrics include makespan, average/max queue wait, task completion count, peak concurrent tasks, and time-integrated aggregate CPU/RAM utilization.

## Interpreting costs and runtimes

The source VM catalog has no actual hourly prices, so this program does not report currency costs. Execution times are synthetic estimates using a simple vCPU scaling rule and require real traces or benchmark data for calibration before any production use.
