"""Uçtan uca görev simülasyonu: planlama + şifreli telemetri + arıza + kopuk haberleşme.

Senaryo: 3 drone, kısıtlı batarya. Biri belli bir turdan sonra motor arızası yaşar
(tüketim katlanır). Telemetri paketleri `telemetrycrypt` ile şifrelenir ve
kayıplı bir kanaldan yer istasyonuna gider; saldırgan paket tekrarlar ve bozar.
Yer istasyonu arızayı telemetriden görünce drone'u izole eder (eve döndürür) ve
kalan görevleri sağlıklı filo için güven skoruyla yeniden planlar.

`adaptive=False` ile aynı senaryo yeniden planlama olmadan çalıştırılır (karşılaştırma için).
Gerektirir: pip install telemetrycrypt (https://github.com/leoncyprus/telemetrycrypt)
"""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field

import numpy as np

from .core import (
    Drone,
    Plan,
    Task,
    Uncertainty,
    _dist,
    _leg_wh,
    _service_wh,
    plan_with_confidence,
)

AAD = b"telemetry/v1"


@dataclass
class Scenario:
    tasks: list[Task]
    drones: list[Drone]
    unc: Uncertainty = Uncertainty(wind_sigma=0.15, leg_sigma=0.05)
    fault_drone: str = "d2"
    fault_round: int = 3
    fault_mult: float = 1.8  # arıza sonrası tüketim çarpanı
    drop_prob: float = 0.3  # telemetri paketi kaybı
    silence_rounds: int = 3  # bu kadar tur sessiz kalan drone şüpheli sayılır
    attack_round: int = 4
    target: float = 0.95


@dataclass
class MissionResult:
    value: int = 0
    total_value: int = 0
    lost: list[str] = field(default_factory=list)
    isolated: list[str] = field(default_factory=list)
    returned_home: list[str] = field(default_factory=list)
    duplicates: int = 0
    sent: int = 0
    delivered: int = 0
    dropped: int = 0
    replay_rejected: int = 0
    tamper_rejected: int = 0
    attacks_injected: int = 0
    replans: int = 0
    replan_ms: list[float] = field(default_factory=list)
    replan_confidence: list[float] = field(default_factory=list)
    crypto_overhead_bytes: int = 0
    crypto_us_per_packet: float = 0.0
    handshake: bool = False
    hs_bytes: int = 0  # el sıkışma mesajları (yeniden gönderimler dahil), tüm drone'lar
    hs_retransmissions: int = 0
    hs_mitm_rejected: int = 0
    hs_ms: float = 0.0  # tüm drone'ların el sıkışma toplam süresi (CPU, bu makinede)
    leak_total: int = 0  # saldırganın kaydettiği paket sayısı
    leak_decrypted: int = 0  # anahtar sızıntısından sonra çözülebilen paket sayısı
    ephemeral_retained: bool = False
    log: list[str] = field(default_factory=list)


def default_scenario(seed: int = 1) -> Scenario:
    rnd = random.Random(seed)
    tasks = [
        Task(f"t{i}", rnd.uniform(-900, 900), rnd.uniform(-900, 900), value=rnd.randint(5, 20))
        for i in range(14)
    ]
    drones = [Drone(f"d{i}", battery_wh=30.0) for i in (1, 2, 3)]
    return Scenario(tasks, drones)


def initial_plan(sc: Scenario, seed: int = 0) -> Plan:
    return plan_with_confidence(
        sc.tasks, sc.drones, sc.unc, target=sc.target, balance=1.0, seed=seed, n=2000, time_limit_s=0.3
    )


def run_mission(
    sc: Scenario, initial: Plan, seed: int = 0, adaptive: bool = True, handshake: bool = False
) -> MissionResult:
    from telemetrycrypt import InvalidPacket, Receiver, ReplayDetected, Sender, generate_master_key

    rng = np.random.default_rng(seed)
    wind = float(rng.lognormal(sc.unc.bias, sc.unc.wind_sigma))
    master = generate_master_key()
    rx = Receiver({1: master})
    senders = {d.id: Sender(master, d.id) for d in sc.drones}
    dmap = {d.id: d for d in sc.drones}
    by_id = {t.id: t for t in sc.tasks}

    res = MissionResult(total_value=sum(t.value for t in sc.tasks), handshake=handshake)
    recorded: list[bytes] = []  # saldırganın radyodan duyduğu tüm paketler
    hs_devices: list = []
    gs = None
    if handshake:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from telemetrycrypt import Device, GroundStation, HandshakeError

        hs_rng = np.random.default_rng(seed + 10_000)  # görev rastgeleliğinden ayrı: görev sonuçları değişmez
        g_key = Ed25519PrivateKey.generate()
        d_keys = {d.id: Ed25519PrivateKey.generate() for d in sc.drones}
        gs = GroundStation(g_key, {k: v.public_key() for k, v in d_keys.items()}, max_pending=256)
        rx = gs.receiver
        senders = {}
        t_hs = time.perf_counter()

        def hs_link(msg: bytes) -> bool:
            res.hs_bytes += len(msg)
            return bool(hs_rng.random() >= sc.drop_prob)

        for d in sc.drones:
            dev = Device(d.id, d_keys[d.id], g_key.public_key())
            hs_devices.append(dev)
            attacked = d.id == sc.drones[0].id  # ilk drone'un ilk el sıkışmasına araya girilir
            session = None
            for _attempt in range(30):
                m1 = dev.start()
                if not hs_link(m1):
                    res.hs_retransmissions += 1
                    continue
                m2 = gs.handle_m1(m1)
                if not hs_link(m2):
                    res.hs_retransmissions += 1
                    continue
                if attacked:
                    attacked = False
                    bad = bytearray(m2)
                    bad[2:34] = _x25519_pub_random()  # araya giren kendi geçici anahtarını koyar
                    try:
                        dev.finish(bytes(bad))
                    except HandshakeError:
                        res.hs_mitm_rejected += 1
                        continue
                m3, session = dev.finish(m2)
                while not hs_link(m3):  # M3 onay (ack) gelene dek tekrar gönderilir
                    res.hs_retransmissions += 1
                gs.handle_m3(m3)
                break
            if session is None:
                raise RuntimeError(f"{d.id} el sıkışması 30 denemede tamamlanamadı")
            senders[d.id] = dev.sender(session)
        res.hs_ms = (time.perf_counter() - t_hs) * 1000
    st = {
        d.id: dict(
            pos=d.depot, batt=d.battery_wh, route=list(initial.routes[d.id]),
            alive=True, isolated=False, home=False, faulted=False, health=1.0, mine=[],
        )
        for d in sc.drones
    }
    known = {
        d.id: dict(pos=d.depot, batt=d.battery_wh, health=1.0, last_round=0, home=False, suspect=False)
        for d in sc.drones
    }
    done: set[str] = set()
    known_done: set[str] = set()
    last_pkt: dict[str, bytes] = {}
    crypto_t = 0.0
    crypto_n = 0

    def deliver(packet: bytes, attack: str | None = None) -> None:
        nonlocal crypto_t, crypto_n
        t0 = time.perf_counter()
        try:
            msg = rx.decrypt(packet, associated_data=AAD)
        except ReplayDetected:
            res.replay_rejected += 1
            return
        except InvalidPacket:
            res.tamper_rejected += 1
            return
        finally:
            crypto_t += time.perf_counter() - t0
            crypto_n += 1
        res.delivered += 1
        d = json.loads(msg.plaintext)
        k = known[d["d"]]
        k.update(pos=tuple(d["pos"]), batt=d["b"], health=d["h"], last_round=d["r"], home=d.get("home", False))
        known_done.update(d["done"])
        last_pkt[d["d"]] = packet

    def send(did: str, rnd: int, home: bool = False) -> None:
        s = st[did]
        payload = json.dumps(
            {"d": did, "r": rnd, "pos": list(s["pos"]), "b": round(s["batt"], 3), "h": s["health"],
             "done": s["mine"], "home": home},
            separators=(",", ":"),
        ).encode()
        t0 = time.perf_counter()
        packet = senders[did].encrypt(payload, associated_data=AAD)
        nonlocal crypto_t, crypto_n
        crypto_t += time.perf_counter() - t0
        crypto_n += 1
        res.crypto_overhead_bytes = len(packet) - len(payload)
        recorded.append(packet)
        res.sent += 1
        if rng.random() < sc.drop_prob:
            res.dropped += 1
            return
        deliver(packet)

    def fly_home(did: str, mult: float) -> None:
        s, d = st[did], dmap[did]
        wh = _leg_wh(_dist(s["pos"], d.depot), d) * mult * float(rng.lognormal(0, sc.unc.leg_sigma))
        s["batt"] -= wh
        if s["batt"] < 0:
            s["alive"] = False
            res.lost.append(did)
        else:
            s["home"], s["pos"] = True, d.depot

    for rnd in range(1, 80):
        for did, s in st.items():
            if not s["alive"] or s["home"]:
                continue
            d = dmap[did]
            if did == sc.fault_drone and rnd >= sc.fault_round and not s["faulted"]:
                s["faulted"], s["health"] = True, 0.3
                res.log.append(f"tur {rnd}: {did} motor arızası (tüketim x{sc.fault_mult})")
            mult = wind * (sc.fault_mult if s["faulted"] else 1.0)
            if s["isolated"] or not s["route"]:
                fly_home(did, mult)
                if s["alive"]:
                    send(did, rnd, home=True)
                else:
                    res.log.append(f"tur {rnd}: {did} KAYIP (eve dönerken batarya bitti)")
                continue
            tid = s["route"].pop(0)
            t = by_id[tid]
            wh = (_leg_wh(_dist(s["pos"], (t.x, t.y)), d) + _service_wh(t, d)) * mult
            wh *= float(rng.lognormal(0, sc.unc.leg_sigma))
            s["batt"] -= wh
            if s["batt"] < 0:
                s["alive"] = False
                res.lost.append(did)
                res.log.append(f"tur {rnd}: {did} KAYIP (görev sırasında batarya bitti)")
                continue
            s["pos"] = (t.x, t.y)
            s["mine"].append(tid)
            if tid in done:
                res.duplicates += 1
            else:
                done.add(tid)
                res.value += t.value
            send(did, rnd)

        # Saldırgan: yakaladığı geçerli bir paketi tekrarlar, bir diğerini bozar
        if rnd == sc.attack_round:
            if "d1" in last_pkt:
                res.attacks_injected += 1
                deliver(last_pkt["d1"])
            if "d3" in last_pkt:
                res.attacks_injected += 1
                bad = bytearray(last_pkt["d3"])
                bad[4 + 2 + 1 + len("d3") + 16 + 7] ^= 0x7F  # sıra numarasını sahtele (başlık AAD'de)
                deliver(bytes(bad))

        if all((not s["alive"]) or s["home"] for s in st.values()):
            break

        if not adaptive:
            continue

        # Yer istasyonu kararı: telemetriden arıza veya uzun sessizlik
        trigger = False
        for did, k in known.items():
            s = st[did]
            if s["isolated"] or k["suspect"] or k["home"] or not s["alive"] or s["home"]:
                continue
            if k["health"] < 0.5:
                s["isolated"] = True
                res.isolated.append(did)
                res.log.append(f"tur {rnd}: yer istasyonu {did} sağlık={k['health']} -> İZOLE, eve dön")
                trigger = True
            elif rnd - k["last_round"] >= sc.silence_rounds:
                k["suspect"] = True
                res.log.append(f"tur {rnd}: {did} {sc.silence_rounds} turdur sessiz -> şüpheli")
                trigger = True
        if trigger:
            healthy = [
                Drone(did, depot=dmap[did].depot, battery_wh=max(known[did]["batt"], 0.1), start=tuple(known[did]["pos"]))
                for did in st
                if st[did]["alive"] and not st[did]["isolated"] and not st[did]["home"] and not known[did]["suspect"]
                and not known[did]["home"]
            ]
            remaining = [t for t in sc.tasks if t.id not in known_done]
            if healthy and remaining:
                t0 = time.perf_counter()
                p = plan_with_confidence(
                    remaining, healthy, sc.unc, target=sc.target, balance=1.0, seed=seed,
                    n=2000, iterations=4, time_limit_s=0.15,
                )
                res.replan_ms.append((time.perf_counter() - t0) * 1000)
                res.replans += 1
                res.replan_confidence.append(p.confidence or 0.0)
                for hd in healthy:
                    st[hd.id]["route"] = p.routes[hd.id]
                res.log.append(
                    f"tur {rnd}: yeniden plan {len(healthy)} drone, {len(remaining)} görev, "
                    f"güven=%{(p.confidence or 0) * 100:.1f}, bırakılan={p.dropped}"
                )

    res.leak_total = len(recorded)
    if not handshake:
        # Görevden sonra ana anahtar sızdı: saldırgan kaydettiği paketleri çözmeyi dener.
        leaked = Receiver({1: master})
        for pkt in recorded:
            try:
                leaked.decrypt(pkt, associated_data=AAD)
                res.leak_decrypted += 1
            except Exception:
                pass
    else:
        # Uzun vadeli kimlik anahtarları sızsa bile oturum anahtarı yeniden üretilemez:
        # geçici özel anahtarlar silindi (bellekte kalıp kalmadığı denetlenir).
        res.ephemeral_retained = _holds_x25519_private(gs) or any(_holds_x25519_private(d) for d in hs_devices)
    res.returned_home = [d for d, s in st.items() if s["home"]]
    res.crypto_us_per_packet = crypto_t / max(crypto_n, 1) * 1e6
    return res


def _x25519_pub_random() -> bytes:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    return X25519PrivateKey.generate().public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )


def _holds_x25519_private(obj, depth: int = 0) -> bool:
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

    if isinstance(obj, X25519PrivateKey):
        return True
    if depth > 4:
        return False
    if isinstance(obj, dict):
        items = list(obj.values())
    elif isinstance(obj, (list, tuple, set)):
        items = list(obj)
    elif hasattr(obj, "__dict__"):
        items = list(vars(obj).values())
    else:
        items = []
    return any(_holds_x25519_private(v, depth + 1) for v in items)


def aggregate(
    sc: Scenario, seeds: range, adaptive: bool, initial: Plan | None = None, handshake: bool = False
) -> dict:
    initial = initial or initial_plan(sc)
    runs = [run_mission(sc, initial, seed=s, adaptive=adaptive, handshake=handshake) for s in seeds]
    n = len(runs)
    return {
        "runs": n,
        "mean_value": sum(r.value for r in runs) / n,
        "total_value": runs[0].total_value,
        "drones_lost_per_run": sum(len(r.lost) for r in runs) / n,
        "duplicate_tasks_per_run": sum(r.duplicates for r in runs) / n,
        "replay_rejected": sum(r.replay_rejected for r in runs),
        "tamper_rejected": sum(r.tamper_rejected for r in runs),
        "attacks_injected": sum(r.attacks_injected for r in runs),
        "packets_sent": sum(r.sent for r in runs),
        "packets_dropped": sum(r.dropped for r in runs),
        "mean_replan_ms": (sum(sum(r.replan_ms) for r in runs) / max(sum(len(r.replan_ms) for r in runs), 1)),
        "mean_replan_confidence": (
            sum(sum(r.replan_confidence) for r in runs) / max(sum(len(r.replan_confidence) for r in runs), 1)
        ),
        "crypto_overhead_bytes": runs[0].crypto_overhead_bytes,
        "crypto_us_per_packet": sum(r.crypto_us_per_packet for r in runs) / n,
        "hs_bytes_per_drone": sum(r.hs_bytes for r in runs) / n / len(sc.drones),
        "hs_retransmissions_per_run": sum(r.hs_retransmissions for r in runs) / n,
        "hs_mitm_rejected": sum(r.hs_mitm_rejected for r in runs),
        "hs_ms_per_drone": sum(r.hs_ms for r in runs) / n / len(sc.drones),
        "leak_total": sum(r.leak_total for r in runs),
        "leak_decrypted": sum(r.leak_decrypted for r in runs),
        "ephemeral_retained_runs": sum(r.ephemeral_retained for r in runs),
    }
