# Optimization Techniques syllabus mapping

This is a project-based application of topics in the user's supplied OT Syllabus 2026–27. It does not claim that the project is an explicitly named official capstone; faculty approval is needed if submitting it for the course.

| Unit | Relevant project work | What to demonstrate |
|---|---|---|
| I — Foundations of Optimization and Operations Research | Mathematical objective, decision variables, feasibility, binary assignment formulation | Model explanation, cost matrix, constraints, limitations |
| II — Classical Operations Research Models | Hungarian method and assignment problem | Small hand-checkable matrix and implementation output |
| IV — Constrained and Evolutionary Optimization | Genetic Algorithm; resource feasibility checks; multi-metric benchmarking | GA operations, constraint repair, comparison charts/results |
| V — Hyperparameter and Automated Optimization (optional) | CLI search over GA population/generation settings; optionally Optuna experiments | Experiment log, selected configuration and evaluation results |

MILP, Hungarian, and GA are optimization approaches, not trained ML models. A real ML component could later learn runtime/resource predictions from labelled traces, but that is not required for this scheduler prototype.
