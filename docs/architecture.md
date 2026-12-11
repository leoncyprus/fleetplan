# Architecture: fleetplan + telemetrycrypt

Two independent libraries. `fleetplan` plans missions; `telemetrycrypt` protects the telemetry the plan depends on. The mission demo (`fleetplan/mission.py`) is the only place they meet, and `telemetrycrypt` is an optional extra of `fleetplan` (`pip install ".[demo]"`).

```
 task list, drones, batteries
            |
            v
   fleetplan.plan_with_confidence      Monte Carlo over wind/leg noise,
   (OR-Tools routing + energy dim.)    picks the planning factor that meets
            |                          the requested completion confidence
            v
        initial Plan
            |
   ---------+-----------------------------------------------
   |   mission loop (one round per leg)                      |
   |                                                         |
   |  drone --telemetry--> [telemetrycrypt.Sender]           |
   |                          AES-256-GCM, per-session key   |
   |            lossy radio link (30% drop)  <-- attacker:   |
   |                          replay, forged seq, MITM       |
   |                       [telemetrycrypt.Receiver]         |
   |  ground station: accepts only authentic, fresh packets  |
   |                                                         |
   |  fault detected (energy x1.8)? --> isolate drone,       |
   |  replan remaining tasks from last known positions       |
   -----------------------------------------------------------
            |
            v
   MissionResult: value, drones lost, attacks rejected,
   handshake cost, key-leak experiment
```

Key management has two modes, selected per run:

- fixed key: one master key, device and session keys derived with HKDF. No setup traffic. A leaked master key decrypts every recorded packet.
- handshake: per-drone X25519 ephemeral exchange signed with Ed25519 identity keys (3 messages, 256 B nominal). Session keys cannot be recomputed from the long-term keys, because the ephemeral private keys are erased.

Calibration path (offline): `fleetplan.px4` reads `.ulg` flight logs, extracts energy per flight, and `calibrate_from_flights` turns observed/predicted energy ratios into the `Uncertainty` parameters that `plan_with_confidence` uses. Not yet closed with real data (see Status).
