"""Engine work-size ceilings (``quantra_orchestrator.work_limits``).

The engine does not bound Monte Carlo paths, simulation steps, lattice steps
or sampling-grid sizes, and each worker has one pricing thread: an oversized
value OOM-kills the worker or holds it for hours. The API refuses them before
anything reaches the engine. The HTTP-level checks live next to the routes'
own tests (test_equity_vol_api.py, test_vol_tools_api.py); these are the
units.
"""

from __future__ import annotations

from typing import Any

import pytest

from quantra_common.engine_client._generated.quantra.SwaptionModelSpec import (
    SwaptionModelSpecT,
)
from quantra_orchestrator.pricing._readers import int_value
from quantra_orchestrator.pricing._translator import _apply_hull_white
from quantra_orchestrator.work_limits import (
    MAX_LATTICE_STEPS,
    MAX_MC_PATHS,
    MAX_OUTPUT_GRID_CELLS,
    MAX_OUTPUT_GRID_STRIKES,
    MAX_STEPS_PER_YEAR,
    check_output_grid,
    check_simulation,
)


@pytest.mark.parametrize(
    "simulation",
    [
        None,
        {},
        {"paths": 2048, "steps_per_year": 252},
        {"paths": MAX_MC_PATHS, "steps_per_year": MAX_STEPS_PER_YEAR},
        {"paths": "many"},  # not a number: left to the engine's own 400
    ],
)
def test_simulation_within_limits_passes(simulation: dict[str, Any] | None) -> None:
    check_simulation(simulation)


@pytest.mark.parametrize(
    ("simulation", "field"),
    [
        ({"paths": MAX_MC_PATHS + 1}, "simulation.paths"),
        ({"paths": 2**28}, "simulation.paths"),
        ({"paths": 1e12}, "simulation.paths"),
        ({"paths": 2048, "steps_per_year": 4294967295}, "simulation.steps_per_year"),
    ],
)
def test_simulation_over_limit_is_refused(simulation: dict[str, Any], field: str) -> None:
    with pytest.raises(ValueError, match=field):
        check_simulation(simulation)


def test_output_grid_limits() -> None:
    check_output_grid({"strikes_as_moneyness": [0.9, 1.0, 1.1], "expiries": [{"n": 1}]})
    with pytest.raises(ValueError, match="strikes_as_moneyness"):
        check_output_grid({"strikes_as_moneyness": [1.0] * (MAX_OUTPUT_GRID_STRIKES + 1)})
    side = int(MAX_OUTPUT_GRID_CELLS**0.5) + 1
    with pytest.raises(ValueError, match="expiries x strikes"):
        check_output_grid(
            {"strikes_as_moneyness": [1.0] * side, "expiries": [{"n": 1}] * min(side, 500)}
        )


def test_int_value_maximum() -> None:
    assert int_value(10, 1, "x", minimum=1, maximum=10) == 10
    with pytest.raises(Exception, match="must be <= 10"):
        int_value(11, 1, "x", minimum=1, maximum=10)


def test_lattice_steps_are_bounded() -> None:
    ok = SwaptionModelSpecT()
    _apply_hull_white(ok, {"lattice_steps": MAX_LATTICE_STEPS, "hw_a": 0.03, "hw_sigma": 0.01})
    assert ok.latticeSteps == MAX_LATTICE_STEPS
    with pytest.raises(Exception, match=f"must be <= {MAX_LATTICE_STEPS}"):
        _apply_hull_white(
            SwaptionModelSpecT(), {"lattice_steps": 10_000_000, "hw_a": 0.03, "hw_sigma": 0.01}
        )
