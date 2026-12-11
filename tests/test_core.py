import random

import pytest

from fleetplan import Drone, Task, Uncertainty, evaluate, plan, plan_with_confidence


def make_tasks(n=14, seed=1, spread=900):
    rnd = random.Random(seed)
    return [
        Task(f"t{i}", rnd.uniform(-spread, spread), rnd.uniform(-spread, spread), value=rnd.randint(5, 20))
        for i in range(n)
    ]


DRONES = [Drone("d1"), Drone("d2"), Drone("d3", battery_wh=45.0)]


def test_each_task_at_most_once_and_partition():
    tasks = make_tasks()
    p = plan(tasks, DRONES)
    served = [t for r in p.routes.values() for t in r]
    assert len(served) == len(set(served))
    assert set(served) | set(p.dropped) == {t.id for t in tasks}
    assert not set(served) & set(p.dropped)


def test_planned_energy_within_battery():
    p = plan(make_tasks(), DRONES, factor=1.2)
    for d in DRONES:
        assert p.planned_wh[d.id] <= d.battery_wh + 1e-6


def test_unreachable_task_dropped():
    tasks = [Task("near", 100, 100), Task("far", 50_000, 0)]
    p = plan(tasks, [Drone("d1")])
    assert "far" in p.dropped and "near" in p.routes["d1"]


def test_bigger_factor_never_increases_value():
    tasks = make_tasks()
    low = plan(tasks, DRONES, factor=1.0)
    high = plan(tasks, DRONES, factor=1.5)
    assert high.total_value <= low.total_value


def test_confidence_deterministic_and_in_range():
    tasks = make_tasks()
    p = plan(tasks, DRONES)
    a = evaluate(p, tasks, DRONES, seed=3).confidence
    b = evaluate(p, tasks, DRONES, seed=3).confidence
    assert a == b and 0.0 <= a <= 1.0


def test_confidence_target_met():
    tasks = make_tasks()
    p = plan_with_confidence(tasks, DRONES, target=0.95)
    assert p.confidence >= 0.95
    assert p.verdict(0.95) == "GÜVENLİ"


def test_more_uncertainty_costs_value_or_confidence():
    tasks = make_tasks()
    calm = plan_with_confidence(tasks, DRONES, Uncertainty(0.05, 0.02), target=0.95)
    wild = plan_with_confidence(tasks, DRONES, Uncertainty(0.30, 0.10), target=0.95)
    assert wild.total_value <= calm.total_value or wild.confidence < 0.95


def test_naive_plan_is_riskier_than_robust_plan():
    """Belirsizliği yok sayan plan, güvenli plandan daha düşük güvene sahip olmalı."""
    tasks = make_tasks()
    unc = Uncertainty(0.20, 0.08)
    naive = evaluate(plan(tasks, DRONES, 1.0), tasks, DRONES, unc, seed=5)
    robust = plan_with_confidence(tasks, DRONES, unc, target=0.95, seed=5)
    assert robust.confidence >= naive.confidence


def test_empty_tasks_and_bad_input():
    assert plan([], DRONES).total_value == 0
    with pytest.raises(ValueError):
        plan(make_tasks(), [])
    with pytest.raises(ValueError):
        plan(make_tasks(), DRONES, factor=0)


def test_balance_spreads_work():
    tasks = make_tasks()
    plain = plan(tasks, DRONES, 1.0)
    bal = plan(tasks, DRONES, 1.0, balance=2.0)
    used = lambda p: sum(1 for r in p.routes.values() if r)
    assert used(bal) >= used(plain)
    assert bal.total_value >= plain.total_value - 10


def test_bisection_not_overly_conservative():
    tasks = make_tasks()
    p = plan_with_confidence(tasks, DRONES, Uncertainty(0.2, 0.08), target=0.95)
    assert p.confidence >= 0.95 and p.factor <= 2.0


def test_calibrate_recovers_parameters():
    import numpy as np
    from fleetplan import calibrate_uncertainty

    rng = np.random.default_rng(0)
    pred = rng.uniform(20, 50, 400)
    obs = pred * rng.lognormal(0.10, 0.18, 400)
    u = calibrate_uncertainty(obs, pred)
    assert abs(u.bias - 0.10) < 0.03 and abs(u.wind_sigma - 0.18) < 0.03


def test_calibrate_bad_input():
    from fleetplan import calibrate_uncertainty

    with pytest.raises(ValueError):
        calibrate_uncertainty([1.0], [1.0])
    with pytest.raises(ValueError):
        calibrate_uncertainty([1.0, -2.0], [1.0, 2.0])


def test_positive_bias_lowers_confidence():
    tasks = make_tasks()
    p = plan(tasks, DRONES, 1.0)
    a = evaluate(p, tasks, DRONES, Uncertainty(0.1, 0.05, bias=0.0), seed=2).confidence
    b = evaluate(p, tasks, DRONES, Uncertainty(0.1, 0.05, bias=0.15), seed=2).confidence
    assert b <= a


def test_cli(tmp_path, capsys):
    import json

    from fleetplan.__main__ import main

    sc = {
        "tasks": [{"id": "a", "x": 300, "y": 100, "value": 10}, {"id": "b", "x": -200, "y": 400, "value": 7}],
        "drones": [{"id": "d1"}],
        "uncertainty": {"wind_sigma": 0.1},
    }
    f = tmp_path / "s.json"
    f.write_text(json.dumps(sc))
    assert main([str(f)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] == "GÜVENLİ" and out["total_value"] == 17
    assert main([str(tmp_path / "yok.json")]) == 2
