"""python examples/demo.py  ->  naif plan ile güvenli planı karşılaştırır."""
import random

from fleetplan import Drone, Task, Uncertainty, evaluate, plan, plan_with_confidence

rnd = random.Random(7)
tasks = [Task(f"t{i}", rnd.uniform(-900, 900), rnd.uniform(-900, 900), value=rnd.randint(5, 20)) for i in range(16)]
drones = [Drone("d1"), Drone("d2"), Drone("d3", battery_wh=45.0)]
unc = Uncertainty(wind_sigma=0.20, leg_sigma=0.08)

naive = evaluate(plan(tasks, drones, 1.0), tasks, drones, unc)
safe = plan_with_confidence(tasks, drones, unc, target=0.95)

for name, p in (("Naif (belirsizliği yok sayar)", naive), ("Güvenli (hedef %95)", safe)):
    print(f"\n{name}: değer={p.total_value}, güven=%{p.confidence*100:.1f}, karar={p.verdict()}")
    print(f"  planlama katsayısı={p.factor}, beklenen değer={p.expected_value:.1f}, bırakılan={p.dropped}")
    for d, r in p.routes.items():
        print(f"  {d}: {r}  (%{p.per_drone_confidence[d]*100:.1f} güvenle döner)")
