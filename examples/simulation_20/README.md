# Example capacity-aware simulation

This example was generated from a 20-task synthetic workload using the Hungarian scheduler, seed 7.

Files:
- `hungarian_result.json`: assignment result used as the simulation input.
- `simulation_result.json`: complete discrete-event output including states, events, snapshots, and metrics.
- `simulation_events.json`: queued, started, and completed event log.
- `task_states.csv`: one final lifecycle row per task.
- `vm_resource_timeline.csv`: per-VM CPU/RAM usage and queue/running/completed counts at event timestamps.
- `simulation_metrics.json`: summary measures from this run.

This is an illustrative simulation from synthetic requests, not measured performance of deployed VMs.
