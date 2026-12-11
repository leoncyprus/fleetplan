# fleetplan

[![CI](https://github.com/leoncyprus/fleetplan/actions/workflows/ci.yml/badge.svg)](https://github.com/leoncyprus/fleetplan/actions/workflows/ci.yml)

Uncertainty-aware multi-drone mission planner.

Most planners give one plan and no idea how likely it is to work. fleetplan plans routes with
OR-Tools under per-drone battery limits, then measures with Monte Carlo how likely the whole
fleet is to finish under wind and consumption uncertainty, and raises its energy safety margin
until a target confidence (default 95%) is met.

- Multi-vehicle routing with optional, valued tasks (what does not fit is dropped, lowest value first)
- Heterogeneous drones: own depot, battery, speed, cruise and hover power
- Uncertainty model: shared wind multiplier plus independent per-leg noise (lognormal)
- Output: routes, dropped tasks, fleet confidence, per-drone confidence, expected value, verdict

## At a glance

- Problem: a fleet plan is only useful if you know how likely it is to finish. fleetplan answers that number first, then raises the safety margin until the target (default 95%) is met.
- Try it in one minute: `pip install .[test,demo]` then `PYTHONPATH=src python examples/mission_demo.py`. Output is saved in `docs/demo_output.txt`.
- Example result (simulation): the naive plan finishes 66% of the time, the robust plan 99.9%, for the same total task value.
- Use cases it was built around: multi-drone survey, inspection and search-and-rescue style tasks where batteries and wind decide success.
- Honest limits: simulation only, nothing has flown, and the encrypted-telemetry handshake is unaudited. See Status and Open work below.
- Author: [leoncyprus](https://github.com/leoncyprus). Issues and pull requests are welcome; if you fly PX4 and can share a log with a current sensor, that is the most useful contribution.

## Status

- Works and is tested (29 tests, CI on Python 3.10/3.12/3.13): multi-drone planning with per-drone batteries, valued tasks, Monte Carlo confidence, mid-mission replanning, the encrypted-telemetry mission demo in both key modes.
- Measured, in simulation only: the demo results below (40 seeds). Nothing here has flown.
- Not done: calibration against real flights. The PX4 log reader works on real public logs, but only 3 of 23 had usable energy data and none had a working wind estimate, and planner predictions are not yet mapped to individual flights.
- Not audited: the handshake in `telemetrycrypt` is an unaudited design; use an audited Noise implementation for anything real.

Architecture: [docs/architecture.md](docs/architecture.md). Companion library: [telemetrycrypt](https://github.com/leoncyprus/telemetrycrypt).

## Disaster-response scenario (synthetic)

`examples/disaster_scenario.json` is a synthetic post-earthquake scenario: 24 building clusters in a 2 km x 2 km area, value = damage priority 1-10 (higher near the epicentre), 5 drones with 26 Wh batteries. The data is invented and does not represent a real event. Generate it with `python examples/make_disaster_scenario.py`, plan it with:

    python -m fleetplan examples/disaster_scenario.json --target 0.9 --balance 0.3

Result: 15 of 24 clusters are covered (96 of 126 priority points) with 95% planned confidence, and every dropped cluster has priority 5 or lower. This only shows that the planner prioritises under a battery budget; it is not a validated disaster-response system.

## Open work

- Close the calibration loop with real flights: logs from a vehicle with a current sensor and a working EKF2 wind estimate, plus a mapping from each flight's planned route to `predict_wh`.
- Measure planner cost on the target onboard computer, not the cloud CPU used here.
- Replace the simulated attacker and radio link with a hardware-in-the-loop test.
- Independent security review of the telemetrycrypt handshake (or switch to an audited Noise IK implementation).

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

## End-to-end mission demo (fleetplan + telemetrycrypt)

Three drones, tight batteries, one motor fault, a lossy radio link (30% packet loss) and an
attacker who replays and forges packets. Drones send AES-GCM encrypted telemetry
([telemetrycrypt](https://github.com/leoncyprus/telemetrycrypt)); the ground station detects the
fault from telemetry, isolates the drone (return home) and re-plans the remaining tasks from
the drones' current positions with a confidence score.

    pip install .[demo]
    PYTHONPATH=src python examples/mission_demo.py     # full output in docs/demo_output.txt

Results over 40 random wind/packet-loss scenarios (same scenarios for both modes):

| metric | no re-planning | adaptive ground station |
|---|---|---|
| mean completed task value (of 171) | 168.0 | 162.2 |
| drones lost per mission | 0.75 | 0.40 |
| wasted duplicate tasks per mission | 0.00 | 0.70 |

The trade-off is real: adaptive mode gives up about 6 value points on average to save about
0.35 drones per mission. It wins if a lost drone costs more than ~17 value points (a task is
worth 12.2 on average). Duplicates come from stale knowledge after lost packets.

Telemetry security in the same runs: 80 attacker packets injected, 80 rejected (40 replays,
40 forged sequence numbers). Overhead is 49 bytes per packet and ~18 microseconds for
encrypt plus decrypt. Re-planning takes about 0.7 s on 2 CPU cores and keeps the fleet
confidence near 98%.

Limits of this demo: simulated physics (2D, lognormal wind, fixed fault multiplier), the
command channel to the ground-isolated drone is assumed reliable, and results depend on the
assumed scenario, not on real flight data.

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


## Anahtar yönetimi karşılaştırması: sabit anahtar vs el sıkışma

Aynı 40 senaryo, uyarlanabilir mod, telemetrycrypt 0.2.0 ile (`python examples/mission_demo.py`):

| metrik | sabit anahtar | el sıkışma |
|---|---|---|
| ortalama tamamlanan değer | 162.4 | 162.4 |
| kaybedilen drone / görev | 0.40 | 0.40 |
| paket saldırısı reddi (tekrar + sahte) | 80/80 | 80/80 |
| el sıkışmaya araya girme (MITM) reddi | yok | 40/40 |
| ana anahtar sızarsa çözülen kayıtlı paket | %100 (661/661) | geçici anahtar bellekte kalan görev: 0/40 |
| paket başına ek yük | 49 bayt | 49 bayt |
| oturum kurulumu / drone | 0 | ~510 bayt (nominal 256, %30 kayıplı kanalda yeniden gönderimle), ~1 ms CPU |

Görev sonucu iki modda aynıdır; fark güvenliktedir. Sabit anahtarda kayıtlı telemetri anahtar sızınca geriye dönük çözülür. El sıkışmada oturum anahtarları geçici X25519 anahtarlarından türer ve bu anahtarlar silinir, yani uzun vadeli kimlik anahtarları sızsa da eski oturumlar çözülemez. "Çözülemez" sonucu yapısaldır (bellekte geçici özel anahtar kalmadığı denetlenir), kırma denemesi değildir. CPU süresi bulut makinesinde ölçüldü, gömülü işlemcide farklı olur. El sıkışma tasarımı denetlenmemiştir; üretim için denetlenmiş bir Noise IK uygulaması önerilir.

## PX4 loglarından kalibrasyon

`fleetplan.px4`, PX4 `.ulg` loglarından (`battery_status` ve `wind_estimate` konuları) uçuş başına harcanan enerjiyi ve ortalama rüzgârı çıkarır; `calibrate_from_flights` planlayıcının öngördüğü enerjiyle gerçeği karşılaştırıp `bias` ve `wind_sigma` üretir (`pip install ".[px4]"`).

```python
from fleetplan.px4 import summarize_file, calibrate_from_flights
flights = [summarize_file(p) for p in ["a.ulg", "b.ulg"]]
unc = calibrate_from_flights(flights, predict_wh=lambda f: planner_estimate(f))
```

Durum: sentetik log nesneleriyle test edildi (bilinen bias/sigma geri bulunuyor) ve PX4'ün halka açık veritabanından indirilen 17 gerçek multikopter logu (+6 pyulog örneği) ile denendi. Bunlardan yalnızca 3'ünde inandırıcı enerji verisi çıktı (234 W, 17 W ve 92 W ortalama güç); 14'ü akım sensörü olmadığı, çok kısa ya da sentetik olduğu için reddedildi, ve hiçbirinde çalışan bir rüzgâr tahmini yoktu (hepsi 0). Yani halka açık loglar rüzgâr kalibrasyonu için zayıf; kendi uçuşlarınızın (akım sensörlü, EKF2 rüzgâr tahminli) logları gerekir. Gerçek kalibrasyon ayrıca her uçuşun planlayıcıdaki öngörüsünü (`predict_wh`) gerektirir; bu eşleme henüz yapılmadı.
