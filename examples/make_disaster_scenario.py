"""Sentetik afet senaryosu üretir: 24 bina kümesi (2 km x 2 km), değer = hasar önceliği (1-10).

Veriler uydurmadır, gerçek bir afeti temsil etmez; amaç filo planlamasının önceliklendirmesini göstermektir.
Çalıştır: python examples/make_disaster_scenario.py > examples/disaster_scenario.json
"""
import json
import numpy as np

rng = np.random.default_rng(7)
tasks = []
for i in range(24):
    # Hasar önceliği merkezde (sarsıntı odağı) daha yüksek
    x, y = rng.uniform(-1000, 1000, 2)
    d = np.hypot(x, y)
    value = int(np.clip(round(10 - d / 160 + rng.normal(0, 1.2)), 1, 10))
    tasks.append({"id": f"b{i:02d}", "x": round(float(x)), "y": round(float(y)), "value": value, "service_s": 45})
drones = [{"id": f"d{k+1}", "battery_wh": 26.0} for k in range(5)]
print(json.dumps({"tasks": tasks, "drones": drones,
                  "uncertainty": {"wind_sigma": 0.25, "leg_sigma": 0.05, "bias": 0.0}}, indent=1))
