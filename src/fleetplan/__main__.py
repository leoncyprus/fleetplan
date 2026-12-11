"""Komut satırı: python -m fleetplan senaryo.json [--target 0.95] [--balance 0.5]

Senaryo JSON biçimi:
{"tasks": [{"id": "a", "x": 100, "y": 50, "value": 10, "service_s": 30}],
 "drones": [{"id": "d1", "battery_wh": 60}],
 "uncertainty": {"wind_sigma": 0.2, "leg_sigma": 0.05, "bias": 0.0}}
"""

import argparse
import json
import sys

from . import Drone, Task, Uncertainty, plan_with_confidence


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="fleetplan", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenario", help="senaryo JSON dosyası")
    ap.add_argument("--target", type=float, default=0.95, help="hedef güven (varsayılan 0.95)")
    ap.add_argument("--balance", type=float, default=0.0, help="yük dengeleme ağırlığı")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    try:
        with open(a.scenario, encoding="utf-8") as f:
            sc = json.load(f)
        tasks = [Task(**t) for t in sc["tasks"]]
        drones = []
        for d in sc["drones"]:
            d = dict(d)
            if "depot" in d:
                d["depot"] = tuple(d["depot"])
            drones.append(Drone(**d))
        unc = Uncertainty(**sc.get("uncertainty", {}))
    except (OSError, KeyError, TypeError, ValueError) as e:
        print(f"hata: senaryo okunamadı: {e}", file=sys.stderr)
        return 2
    p = plan_with_confidence(tasks, drones, unc, target=a.target, balance=a.balance, seed=a.seed)
    print(
        json.dumps(
            {
                "verdict": p.verdict(a.target),
                "confidence": round(p.confidence, 4),
                "factor": round(p.factor, 3),
                "total_value": p.total_value,
                "expected_value": round(p.expected_value, 2),
                "routes": p.routes,
                "dropped": p.dropped,
                "per_drone_confidence": {k: round(v, 4) for k, v in p.per_drone_confidence.items()},
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if p.confidence >= a.target else 1


if __name__ == "__main__":
    raise SystemExit(main())
