from __future__ import annotations
import argparse
import csv
import json
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from vm_scheduler.inventory import load_inventory, inventory_summary
from vm_scheduler.workload import generate_tasks, save_tasks, load_tasks
from vm_scheduler.runner import run_algorithm, save_result, save_comparison
from vm_scheduler.runtime import load_result_assignments, simulate_assignments, save_simulation_outputs

ALGORITHMS = ["milp", "hungarian", "ga"]


def _tasks(args, vms):
    if getattr(args, "workload", None):
        return load_tasks(args.workload)
    return generate_tasks(args.requests, vms, args.seed)


def _add_solver_args(parser):
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--inventory", default=str(ROOT / "data/vm_inventory.json"))
    parser.add_argument("--ga-population", type=int, default=32)
    parser.add_argument("--ga-generations", type=int, default=60)
    parser.add_argument("--milp-time-limit", type=float, default=30.0)


def _print_result(result, output):
    m = result["metrics"]
    print(json.dumps({
        "algorithm": result["algorithm"],
        "task_count": m["task_count"],
        "solver_time_seconds": result["solver_time_seconds"],
        "metrics": m,
        "output": str(output),
    }, indent=2))


def _write_experiment_summary(results, outdir: Path):
    raw_path = outdir / "experiment_results.csv"
    columns = ["algorithm", "seed", "task_count", "solver_time_seconds", "total_objective_cost",
               "makespan_seconds", "average_wait_seconds", "max_wait_seconds",
               "aggregate_cpu_utilization_pct", "aggregate_memory_utilization_pct", "peak_aggregate_cpu_utilization_pct",
               "peak_aggregate_memory_utilization_pct", "completed_task_count", "solver_optimality_proven", "solver_status_message"]
    with raw_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns)
        writer.writeheader()
        for r in results:
            m = r["metrics"]
            writer.writerow({
                "algorithm": r["algorithm"], "seed": r["seed"], "task_count": m["task_count"],
                "solver_time_seconds": r["solver_time_seconds"], "total_objective_cost": m["total_objective_cost"],
                "makespan_seconds": m["makespan_seconds"], "average_wait_seconds": m["average_wait_seconds"],
                "max_wait_seconds": m["max_wait_seconds"], "aggregate_cpu_utilization_pct": m["aggregate_cpu_utilization_pct"],
                "aggregate_memory_utilization_pct": m["aggregate_memory_utilization_pct"],
                "peak_aggregate_cpu_utilization_pct": m["peak_aggregate_cpu_utilization_pct"],
                "peak_aggregate_memory_utilization_pct": m["peak_aggregate_memory_utilization_pct"],
                "completed_task_count": m["completed_task_count"],
                "solver_optimality_proven": r["solver_metadata"].get("optimality_proven", False),
                "solver_status_message": r["solver_metadata"].get("status_message", r["solver_metadata"].get("optimality_scope", "")),
            })
    summary_path = outdir / "experiment_summary.csv"
    fields = ["algorithm", "runs", "solver_time_mean", "solver_time_std", "objective_mean", "objective_std",
              "makespan_mean", "makespan_std", "average_wait_mean", "average_wait_std"]
    with summary_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        for algorithm in ALGORITHMS:
            group = [r for r in results if r["algorithm"] == algorithm]
            if not group:
                continue
            def vals(key):
                return [float(r["metrics"][key]) if key != "solver_time_seconds" else float(r[key]) for r in group]
            def mean_std(values):
                return (statistics.mean(values), statistics.stdev(values) if len(values) > 1 else 0.0)
            st_mean, st_std = mean_std(vals("solver_time_seconds"))
            obj_mean, obj_std = mean_std(vals("total_objective_cost"))
            ms_mean, ms_std = mean_std(vals("makespan_seconds"))
            wait_mean, wait_std = mean_std(vals("average_wait_seconds"))
            writer.writerow({"algorithm": algorithm, "runs": len(group), "solver_time_mean": st_mean,
                             "solver_time_std": st_std, "objective_mean": obj_mean, "objective_std": obj_std,
                             "makespan_mean": ms_mean, "makespan_std": ms_std,
                             "average_wait_mean": wait_mean, "average_wait_std": wait_std})
    return raw_path, summary_path


def main() -> int:
    parser = argparse.ArgumentParser(description="VM Assignment and Scheduling Optimization Engine")
    sub = parser.add_subparsers(dest="command", required=True)

    p_validate = sub.add_parser("validate-data", help="Validate the VM inventory")
    p_validate.add_argument("--inventory", default=str(ROOT / "data/vm_inventory.json"))

    p_gen = sub.add_parser("generate-workload", help="Generate reproducible synthetic task requests")
    p_gen.add_argument("--requests", type=int, default=50)
    p_gen.add_argument("--seed", type=int, default=42)
    p_gen.add_argument("--inventory", default=str(ROOT / "data/vm_inventory.json"))
    p_gen.add_argument("--output", default=str(ROOT / "data/sample_requests.json"))

    p_bench = sub.add_parser("benchmark", help="Run one scheduler on a workload")
    p_bench.add_argument("--algorithm", choices=ALGORITHMS, required=True)
    p_bench.add_argument("--requests", type=int, default=50, help="Generated count unless --workload is used")
    p_bench.add_argument("--workload", help="Existing workload JSON file")
    _add_solver_args(p_bench)
    p_bench.add_argument("--output", help="Output result JSON; defaults to artifacts/<algorithm>_result.json")

    p_compare = sub.add_parser("compare", help="Run all three algorithms on the same workload")
    p_compare.add_argument("--requests", type=int, default=50)
    p_compare.add_argument("--workload", help="Existing workload JSON file")
    _add_solver_args(p_compare)
    p_compare.add_argument("--output-dir", default=str(ROOT / "artifacts" / "compare"))

    p_sim = sub.add_parser("simulate", help="Export detailed simulation state and resource timeline")
    p_sim.add_argument("--result", required=True, help="Scheduler result JSON produced by benchmark/compare")
    p_sim.add_argument("--inventory", default=str(ROOT / "data/vm_inventory.json"))
    p_sim.add_argument("--output-dir", default=str(ROOT / "artifacts" / "simulation"))

    p_experiment = sub.add_parser("experiment", help="Run multi-seed benchmark experiments and summarize mean/std")
    p_experiment.add_argument("--requests", type=int, default=200)
    p_experiment.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    p_experiment.add_argument("--workload", help="Optional fixed workload reused for every seed")
    p_experiment.add_argument("--algorithms", nargs="+", choices=ALGORITHMS, default=ALGORITHMS)
    p_experiment.add_argument("--inventory", default=str(ROOT / "data/vm_inventory.json"))
    p_experiment.add_argument("--ga-population", type=int, default=32)
    p_experiment.add_argument("--ga-generations", type=int, default=60)
    p_experiment.add_argument("--milp-time-limit", type=float, default=30.0)
    p_experiment.add_argument("--output-dir", default=str(ROOT / "artifacts" / "experiment"))

    p_tune = sub.add_parser("tune-ga", help="Offline random search over GA population/generation settings")
    p_tune.add_argument("--requests", type=int, default=100)
    p_tune.add_argument("--workload", help="Optional fixed workload JSON")
    p_tune.add_argument("--trials", type=int, default=12)
    p_tune.add_argument("--seed", type=int, default=42)
    p_tune.add_argument("--inventory", default=str(ROOT / "data/vm_inventory.json"))
    p_tune.add_argument("--output-dir", default=str(ROOT / "artifacts" / "ga_tuning"))

    args = parser.parse_args()
    try:
        # Load once for commands that use the normal inventory flag.
        vms = load_inventory(getattr(args, "inventory", ROOT / "data/vm_inventory.json"))
        if args.command == "validate-data":
            print(json.dumps(inventory_summary(vms), indent=2)); return 0
        if args.command == "generate-workload":
            tasks = generate_tasks(args.requests, vms, args.seed)
            save_tasks(tasks, args.output, seed=args.seed)
            print(f"Generated {len(tasks)} tasks -> {args.output}"); return 0
        if args.command == "simulate":
            _, assignments = load_result_assignments(args.result)
            simulation = simulate_assignments(assignments, vms)
            paths = save_simulation_outputs(simulation, args.output_dir)
            print(json.dumps({"metrics": simulation["metrics"], "outputs": paths}, indent=2)); return 0
        if args.command == "benchmark":
            tasks = _tasks(args, vms)
            result = run_algorithm(args.algorithm, tasks, vms, args.seed, args.ga_population,
                                   args.ga_generations, args.milp_time_limit)
            output = args.output or str(ROOT / "artifacts" / f"{args.algorithm}_result.json")
            save_result(result, output); _print_result(result, output); return 0
        if args.command == "compare":
            tasks = _tasks(args, vms)
            results = []
            outdir = Path(args.output_dir); outdir.mkdir(parents=True, exist_ok=True)
            for name in ALGORITHMS:
                print(f"Running {name} on {len(tasks)} tasks...", flush=True)
                result = run_algorithm(name, tasks, vms, args.seed, args.ga_population,
                                       args.ga_generations, args.milp_time_limit)
                save_result(result, outdir / f"{name}_result.json")
                results.append(result)
            comparison = outdir / "benchmark_results.csv"
            save_comparison(results, comparison)
            print("\nComparison:")
            print(f"{'algorithm':<12} {'solver sec':>12} {'objective':>12} {'makespan s':>12} {'avg wait s':>12}")
            for r in results:
                m = r["metrics"]
                print(f"{r['algorithm']:<12} {r['solver_time_seconds']:>12.4f} {m['total_objective_cost']:>12.4f} {m['makespan_seconds']:>12.2f} {m['average_wait_seconds']:>12.2f}")
            print(f"\nDetailed results: {outdir}\nComparison CSV: {comparison}"); return 0
        if args.command == "experiment":
            outdir = Path(args.output_dir); outdir.mkdir(parents=True, exist_ok=True)
            results = []
            for seed in args.seeds:
                tasks = load_tasks(args.workload) if args.workload else generate_tasks(args.requests, vms, seed)
                # Each generated seed is a distinct repeatable workload; a supplied --workload stays fixed.
                for algorithm in args.algorithms:
                    print(f"Seed {seed}: {algorithm} on {len(tasks)} tasks", flush=True)
                    result = run_algorithm(algorithm, tasks, vms, seed,
                                           args.ga_population, args.ga_generations, args.milp_time_limit)
                    result["seed"] = seed
                    save_result(result, outdir / f"{algorithm}_seed_{seed}.json")
                    results.append(result)
            raw, summary = _write_experiment_summary(results, outdir)
            manifest = {"experiment_type": "multi_seed_algorithm_benchmark", "task_count": args.requests if not args.workload else len(load_tasks(args.workload)),
                        "seeds": args.seeds, "algorithms": args.algorithms, "ga_population": args.ga_population,
                        "ga_generations": args.ga_generations, "provenance": "Synthetic or supplied workloads; result metrics are simulation estimates.",
                        "raw_results_csv": str(raw), "summary_csv": str(summary)}
            (outdir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
            print(json.dumps(manifest, indent=2)); return 0
        if args.command == "tune-ga":
            if args.trials < 1 or args.trials > 100:
                raise ValueError("--trials must be between 1 and 100.")
            outdir = Path(args.output_dir); outdir.mkdir(parents=True, exist_ok=True)
            tasks = load_tasks(args.workload) if args.workload else generate_tasks(args.requests, vms, args.seed)
            rng = random.Random(args.seed)
            candidates = [(p, g) for p in (8, 16, 24, 32, 48, 64) for g in (10, 20, 40, 60, 80, 100)]
            rng.shuffle(candidates)
            candidates = candidates[:min(args.trials, len(candidates))]
            trial_rows = []
            best = None
            for trial_idx, (population, generations) in enumerate(candidates, start=1):
                trial_seed = args.seed + trial_idx - 1
                print(f"Trial {trial_idx}/{len(candidates)}: population={population}, generations={generations}", flush=True)
                result = run_algorithm("ga", tasks, vms, trial_seed, population, generations, 30.0)
                row = {"trial": trial_idx, "seed": trial_seed, "population_size": population,
                       "generations": generations, "solver_time_seconds": result["solver_time_seconds"],
                       "objective_score": result["metrics"]["total_objective_cost"],
                       "makespan_seconds": result["metrics"]["makespan_seconds"],
                       "average_wait_seconds": result["metrics"]["average_wait_seconds"]}
                trial_rows.append(row)
                save_result(result, outdir / f"trial_{trial_idx:03d}.json")
                # Selection rule prioritizes lower simulated makespan, then objective score, then solver time.
                key = (row["makespan_seconds"], row["objective_score"], row["solver_time_seconds"])
                if best is None or key < best[0]:
                    best = (key, row, result)
            csv_path = outdir / "tuning_results.csv"
            with csv_path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(trial_rows[0].keys())); writer.writeheader(); writer.writerows(trial_rows)
            best_config = {"selected_by": "minimum simulated makespan, then objective score, then solver time",
                           "best_configuration": best[1], "warning": "Search results are workload/seed-dependent; GA is stochastic and not guaranteed globally optimal."}
            (outdir / "best_ga_config.json").write_text(json.dumps(best_config, indent=2), encoding="utf-8")
            save_result(best[2], outdir / "best_ga_result.json")
            print(json.dumps({"best_configuration": best_config, "trials_csv": str(csv_path), "output_dir": str(outdir)}, indent=2))
            return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
