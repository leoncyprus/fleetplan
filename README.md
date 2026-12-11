# fleetplan

Uncertainty-aware multi-drone mission planner.

Most planners give one plan and no idea how likely it is to work. fleetplan plans routes with
OR-Tools under per-drone battery limits, then measures with Monte Carlo how likely the whole
fleet is to finish under wind and consumption uncertainty, and raises its energy safety margin
until a target confidence (default 95%) is met.

- Multi-vehicle routing with optional, valued tasks (what does not fit is dropped, lowest value first)
- Heterogeneous drones: own depot, battery, speed, cruise and hover power
- Uncertainty model: shared wind multiplier plus independent per-leg noise (lognormal)
- Output: routes, dropped tasks, fleet confidence, per-drone confidence, expected value, verdict

## Install and run

    pip install .[test]
    pytest
    PYTHONPATH=src python examples/demo.py

## Use

```python
from fleetplan import Drone, Task, Uncertainty, plan_with_confidence

tasks = [Task("a", 300, 120, value=10), Task("b", -400, 650, value=15)]
drones = [Drone("d1"), Drone("d2", battery_wh=45)]
p = plan_with_confidence(tasks, drones, Uncertainty(wind_sigma=0.2), target=0.95)
print(p.routes, p.confidence, p.verdict())
```

## Example output (examples/demo.py)

    Naive plan  : confidence 66%  -> RISKY
    Robust plan : confidence 99.9% -> SAFE   (same total task value)

## Limits

- 2D flat-world energy model; no wind direction, altitude, payload or battery aging.
- Uncertainty parameters are assumptions; calibrate them from flight logs (e.g. PX4 logs).
- The routing objective minimises distance, so it can leave a drone idle; pass `balance=` (or `--balance`) to spread work.
- Safety margin is searched on a coarse grid (steps of 0.05).
- Prototype, not for real flight operations.

## Next steps

Calibrate Uncertainty from PX4 logs, add time windows and charging stops, add a Bayesian
task-value model for uncertain targets.

## Command line

    python -m fleetplan scenario.json --target 0.95 --balance 0.5

Prints the plan as JSON; exit code 0 if the target confidence is met, 1 if not, 2 on bad input.

## Calibrate from flight logs

```python
from fleetplan import calibrate_uncertainty
unc = calibrate_uncertainty(observed_wh=[...], predicted_wh=[...])  # one pair per flight
```

## License

MIT, see LICENSE.
