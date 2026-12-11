"""Belirsizlik altında drone filosu görev planlayıcı.

1) OR-Tools ile çok araçlı, enerji kısıtlı, isteğe bağlı görevli rota planı üretir
   (görevler değer taşır; sığmayanlar bırakılır).
2) Monte Carlo ile planın rüzgar/tüketim belirsizliği altında bitme olasılığını ölçer.
3) `plan_with_confidence` hedef güvene (ör. %95) ulaşana dek enerji paylarını
   (planlama katsayısını) artırır ve "ne kadar eminim" skorunu raporlar.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np
from ortools.constraint_solver import pywrapcp, routing_enums_pb2


@dataclass(frozen=True)
class Task:
    id: str
    x: float  # metre
    y: float
    value: int = 10
    service_s: float = 30.0  # görev süresi (havada bekleme)


@dataclass(frozen=True)
class Drone:
    id: str
    depot: tuple[float, float] = (0.0, 0.0)
    battery_wh: float = 60.0
    speed_ms: float = 12.0
    cruise_w: float = 180.0  # seyir gücü
    hover_w: float = 220.0  # bekleme/görev gücü
    start: tuple[float, float] | None = None  # None ise depot; görev ortasında yeniden planlama için


@dataclass(frozen=True)
class Uncertainty:
    wind_sigma: float = 0.15  # görev boyunca ortak tüketim çarpanı (lognormal sigma)
    leg_sigma: float = 0.05  # her bacak için bağımsız gürültü
    bias: float = 0.0  # ortak çarpanın log-ortalaması (>0: model tüketimi düşük tahmin ediyor)


@dataclass
class Plan:
    routes: dict[str, list[str]]
    planned_wh: dict[str, float]  # planlama katsayısı dahil
    dropped: list[str]
    total_value: int
    factor: float
    confidence: float | None = None
    per_drone_confidence: dict[str, float] = field(default_factory=dict)
    expected_value: float | None = None

    def verdict(self, target: float = 0.95) -> str:
        if self.confidence is None:
            return "DEĞERLENDİRİLMEDİ"
        return "GÜVENLİ" if self.confidence >= target else "RİSKLİ"


def _dist(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _leg_wh(d: float, drone: Drone) -> float:
    return d / drone.speed_ms * drone.cruise_w / 3600.0


def _service_wh(task: Task, drone: Drone) -> float:
    return task.service_s * drone.hover_w / 3600.0


def plan(
    tasks: Sequence[Task],
    drones: Sequence[Drone],
    factor: float = 1.0,
    time_limit_s: float = 0.4,
    balance: float = 0.0,
) -> Plan:
    """Enerji kısıtlı rota planı. `factor` > 1 ise tüketim bu katsayıyla şişirilir.

    `balance` > 0 ise en uzun ve en kısa rota arasındaki enerji farkı cezalandırılır
    (yük dengeleme; tek drone'a yığılmayı önler)."""
    if not drones:
        raise ValueError("en az bir drone gerekli")
    if factor <= 0:
        raise ValueError("factor pozitif olmalı")
    n_t = len(tasks)
    if n_t == 0:
        return Plan({d.id: [] for d in drones}, {d.id: 0.0 for d in drones}, [], 0, factor)

    coords = (
        [(t.x, t.y) for t in tasks]
        + [d.start or d.depot for d in drones]
        + [d.depot for d in drones]
    )
    n_nodes = len(coords)
    starts = [n_t + i for i in range(len(drones))]
    ends = [n_t + len(drones) + i for i in range(len(drones))]
    mgr = pywrapcp.RoutingIndexManager(n_nodes, len(drones), starts, ends)
    routing = pywrapcp.RoutingModel(mgr)

    # Maliyet: mesafe (cm, tam sayı)
    def dist_cb(i: int, j: int) -> int:
        return int(_dist(coords[mgr.IndexToNode(i)], coords[mgr.IndexToNode(j)]) * 100)

    dist_idx = routing.RegisterTransitCallback(dist_cb)
    routing.SetArcCostEvaluatorOfAllVehicles(dist_idx)

    # Enerji (mWh, tam sayı), araç bazlı
    energy_cbs = []
    for drone in drones:

        def make(drone: Drone):
            def energy_cb(i: int, j: int) -> int:
                a, b = mgr.IndexToNode(i), mgr.IndexToNode(j)
                wh = _leg_wh(_dist(coords[a], coords[b]), drone)
                if b < n_t:
                    wh += _service_wh(tasks[b], drone)
                return int(math.ceil(wh * factor * 1000))

            return energy_cb

        energy_cbs.append(routing.RegisterTransitCallback(make(drone)))
    routing.AddDimensionWithVehicleTransitAndCapacity(
        energy_cbs, 0, [int(d.battery_wh * 1000) for d in drones], True, "energy"
    )

    if balance > 0:
        routing.GetDimensionOrDie("energy").SetGlobalSpanCostCoefficient(int(balance * 1000))

    for k, t in enumerate(tasks):
        routing.AddDisjunction([mgr.NodeToIndex(k)], int(t.value) * 1_000_000)

    params = pywrapcp.DefaultRoutingSearchParameters()
    params.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    params.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    params.time_limit.FromMilliseconds(int(time_limit_s * 1000))
    sol = routing.SolveWithParameters(params)
    if sol is None:
        return Plan(
            {d.id: [] for d in drones},
            {d.id: 0.0 for d in drones},
            [t.id for t in tasks],
            0,
            factor,
        )

    energy = routing.GetDimensionOrDie("energy")
    routes: dict[str, list[str]] = {}
    planned: dict[str, float] = {}
    served: set[str] = set()
    for v, drone in enumerate(drones):
        idx = routing.Start(v)
        seq: list[str] = []
        while not routing.IsEnd(idx):
            node = mgr.IndexToNode(idx)
            if node < n_t:
                seq.append(tasks[node].id)
            idx = sol.Value(routing.NextVar(idx))
        routes[drone.id] = seq
        planned[drone.id] = sol.Value(energy.CumulVar(idx)) / 1000.0
        served.update(seq)
    dropped = [t.id for t in tasks if t.id not in served]
    total = sum(t.value for t in tasks if t.id in served)
    return Plan(routes, planned, dropped, total, factor)


def _route_legs(route: list[str], drone: Drone, by_id: dict[str, Task]):
    """Gerçek (şişirilmemiş) enerji bacakları: görev başına (bacak+görev) ve dönüş."""
    pos = drone.start or drone.depot
    legs: list[float] = []
    for tid in route:
        t = by_id[tid]
        legs.append(_leg_wh(_dist(pos, (t.x, t.y)), drone) + _service_wh(t, drone))
        pos = (t.x, t.y)
    ret = _leg_wh(_dist(pos, drone.depot), drone)
    return legs, ret


def evaluate(
    p: Plan,
    tasks: Sequence[Task],
    drones: Sequence[Drone],
    unc: Uncertainty = Uncertainty(),
    n: int = 5000,
    seed: int = 0,
) -> Plan:
    """Monte Carlo: planın belirsizlik altında güvenle bitme olasılığı."""
    rng = np.random.default_rng(seed)
    by_id = {t.id: t for t in tasks}
    wind = rng.lognormal(unc.bias, unc.wind_sigma, size=n)  # tüm filo için ortak
    ok_all = np.ones(n, dtype=bool)
    exp_value = 0.0
    per: dict[str, float] = {}
    for drone in drones:
        route = p.routes[drone.id]
        if not route:
            per[drone.id] = 1.0
            continue
        legs, ret = _route_legs(route, drone, by_id)
        noise = rng.lognormal(0.0, unc.leg_sigma, size=(n, len(legs) + 1))
        base = np.array(legs + [ret])
        cum = np.cumsum(base * noise * wind[:, None], axis=1)
        ok = cum[:, -1] <= drone.battery_wh
        per[drone.id] = float(ok.mean())
        ok_all &= ok
        vals = np.array([by_id[t].value for t in route])
        done = cum[:, :-1] <= drone.battery_wh  # her görev batarya bitmeden tamamlandı mı
        exp_value += float((done * vals).sum(axis=1).mean())
    p.confidence = float(ok_all.mean())
    p.per_drone_confidence = per
    p.expected_value = exp_value
    return p


def plan_with_confidence(
    tasks: Sequence[Task],
    drones: Sequence[Drone],
    unc: Uncertainty = Uncertainty(),
    target: float = 0.95,
    max_factor: float = 2.0,
    iterations: int = 6,
    n: int = 5000,
    seed: int = 0,
    time_limit_s: float = 0.4,
    balance: float = 0.0,
) -> Plan:
    """Hedef güveni sağlayan en küçük planlama katsayısını ikili aramayla bulur.

    Güven katsayıyla (kabaca) artar. Hedef sağlanamazsa en güvenli plan döner.
    """

    def run(f: float) -> Plan:
        return evaluate(plan(tasks, drones, f, time_limit_s, balance), tasks, drones, unc, n, seed)

    lo, hi = 1.0, max_factor
    first = run(lo)
    if (first.confidence or 0) >= target:
        return first
    top = run(hi)
    if (top.confidence or 0) < target:
        return top if (top.confidence or 0) >= (first.confidence or 0) else first
    best = top
    for _ in range(iterations):
        mid = (lo + hi) / 2
        p = run(mid)
        if (p.confidence or 0) >= target:
            best, hi = p, mid
        else:
            lo = mid
    return best


def calibrate_uncertainty(observed_wh: Sequence[float], predicted_wh: Sequence[float]) -> Uncertainty:
    """Uçuş loglarından belirsizlik parametrelerini tahmin eder.

    Her uçuş için gerçek/öngörülen enerji oranının logaritması alınır:
    ortalaması `bias`, standart sapması `wind_sigma` olur (en az iki uçuş gerekir).
    `leg_sigma` loglarda bacak ayrıntısı olmadığından varsayılan kalır.
    """
    obs, pred = np.asarray(observed_wh, float), np.asarray(predicted_wh, float)
    if obs.shape != pred.shape or obs.size < 2:
        raise ValueError("en az iki eşleşen uçuş gerekli")
    if (obs <= 0).any() or (pred <= 0).any():
        raise ValueError("enerji değerleri pozitif olmalı")
    r = np.log(obs / pred)
    return Uncertainty(wind_sigma=float(r.std(ddof=1)), bias=float(r.mean()))
