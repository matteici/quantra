"""Upper bounds on request fields that size the engine's work.

Each engine worker has a single pricing thread, and the engine itself does not
bound several work-size fields (Monte Carlo paths, simulation steps, lattice
steps, grid sizes). One request with ``paths = 2**28`` can allocate tens of GB
and get the worker OOM-killed; one with ``lattice_steps = 10**7`` holds the
worker for hours, blocking every other request routed to it. The API refuses
such values before anything reaches the engine (400/422 with the field named).

The ceilings are far above what the portal sends (2048 paths, 252 steps a
year, at most 20000 sample points) and above what is numerically useful.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

MAX_MC_PATHS: Final[int] = 1 << 20
"""Monte Carlo paths of a validation simulation (``MonteCarloSpec.paths``)."""

MAX_STEPS_PER_YEAR: Final[int] = 366
"""Simulation time steps per year (``MonteCarloSpec.steps_per_year``): daily."""

MAX_LATTICE_STEPS: Final[int] = 2000
"""Hull-White tree / finite-difference steps (``lattice_steps``). The engine
clamps callable-bond tree steps to the same value."""

MAX_GRID_POINTS: Final[int] = 50_000
"""``max_points`` of a surface or curve sampling grid (the engine's default)."""

MAX_RANGE_STEP_NUMBER: Final[int] = 10_000
"""``step_number`` of a range grid (the engine multiplies it in 32-bit ints)."""

MAX_OUTPUT_GRID_STRIKES: Final[int] = 1000
MAX_OUTPUT_GRID_EXPIRIES: Final[int] = 500
MAX_OUTPUT_GRID_CELLS: Final[int] = 100_000
"""Calibrated-surface output grid: strikes, expiries and their product."""


def _number(value: Any) -> float | None:  # noqa: ANN401 -- request JSON
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def check_at_most(field: str, value: Any, maximum: int) -> None:  # noqa: ANN401
    """Raise ``ValueError`` when ``value`` is a number above ``maximum``.

    Non-numbers are left to the engine's own validation (it answers 400).
    """

    number = _number(value)
    if number is not None and number > maximum:
        msg = f"{field} must be at most {maximum} (got {value!r})"
        raise ValueError(msg)


def check_simulation(simulation: Mapping[str, Any] | None) -> None:
    """Bound the engine ``MonteCarloSpec`` of a validation request."""

    if not simulation:
        return
    check_at_most("simulation.paths", simulation.get("paths"), MAX_MC_PATHS)
    check_at_most("simulation.steps_per_year", simulation.get("steps_per_year"), MAX_STEPS_PER_YEAR)


def check_output_grid(output_grid: Mapping[str, Any] | None) -> None:
    """Bound the engine ``VolSurfaceOutputGrid`` of a calibration request."""

    if not output_grid:
        return
    strikes = output_grid.get("strikes_as_moneyness")
    expiries = output_grid.get("expiries")
    n_strikes = len(strikes) if isinstance(strikes, list) else 0
    n_expiries = len(expiries) if isinstance(expiries, list) else 0
    check_at_most("output_grid.strikes_as_moneyness (count)", n_strikes, MAX_OUTPUT_GRID_STRIKES)
    check_at_most("output_grid.expiries (count)", n_expiries, MAX_OUTPUT_GRID_EXPIRIES)
    check_at_most(
        "output_grid (expiries x strikes)",
        max(n_expiries, 1) * max(n_strikes, 1),
        MAX_OUTPUT_GRID_CELLS,
    )


__all__ = [
    "MAX_GRID_POINTS",
    "MAX_LATTICE_STEPS",
    "MAX_MC_PATHS",
    "MAX_OUTPUT_GRID_CELLS",
    "MAX_OUTPUT_GRID_EXPIRIES",
    "MAX_OUTPUT_GRID_STRIKES",
    "MAX_RANGE_STEP_NUMBER",
    "MAX_STEPS_PER_YEAR",
    "check_at_most",
    "check_output_grid",
    "check_simulation",
]
