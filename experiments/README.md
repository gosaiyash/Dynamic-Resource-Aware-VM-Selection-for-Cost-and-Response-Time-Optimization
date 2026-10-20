# Offline experiments

All experiments run locally through `cli.py`; no browser training endpoint exists.

Examples:

```bat
python cli.py compare --requests 200 --seed 42 --output-dir artifacts\compare_200
python cli.py experiment --requests 200 --seeds 42 43 44 --output-dir artifacts\multi_seed_200
python cli.py tune-ga --requests 100 --trials 12 --seed 42 --output-dir artifacts\ga_tuning
```

`compare` applies all algorithms to the same workload. `experiment` reruns algorithms across several deterministic seeds and emits raw rows plus mean and standard-deviation summaries. `tune-ga` performs a random search over GA population size and generation count. It chooses a configuration by simulated makespan, then objective score, then solver time; that ordering is a stated experiment design choice, not a universal optimum.

Use the `--workload` argument to reuse an exact JSON request set. Every experiment should record the seed, algorithm parameters, VM inventory version, and modelling assumptions. Generated runs are synthetic and should not be reported as real cloud-performance measurements.
