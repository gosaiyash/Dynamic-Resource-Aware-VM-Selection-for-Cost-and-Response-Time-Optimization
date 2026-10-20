from .hungarian import run_hungarian
from .milp import run_milp
from .genetic import run_genetic

ALGORITHMS = {
    "hungarian": run_hungarian,
    "milp": run_milp,
    "ga": run_genetic,
}
