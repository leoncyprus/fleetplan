"""Canavar demo: 3 drone, kısıtlı batarya, motor arızası, kayıplı kanal, saldırgan.

    pip install .[demo]
    python examples/mission_demo.py
"""
import sys

from fleetplan.mission import aggregate, default_scenario, initial_plan, run_mission

SEEDS = range(40)
sc = default_scenario()
ip = initial_plan(sc)

print("== BAŞLANGIÇ PLANI ==")
print(f"görev değeri={ip.total_value}, güven=%{ip.confidence * 100:.1f}, bırakılan={ip.dropped}")
for d, r in ip.routes.items():
    print(f"  {d}: {r}")

print("\n== TEK SENARYO (rüzgâr tohumu 0), uyarlanabilir yer istasyonu ==")
r = run_mission(sc, ip, seed=0, adaptive=True)
print("\n".join("  " + l for l in r.log))
print(f"  sonuç: değer={r.value}/{r.total_value}, kayıp={r.lost}, "
      f"tekrar edilen paket reddi={r.replay_rejected}, bozuk paket reddi={r.tamper_rejected}")

print(f"\n== {len(SEEDS)} FARKLI RÜZGÂR/KAYIP SENARYOSU ==")
base = aggregate(sc, SEEDS, adaptive=False, initial=ip)
adap = aggregate(sc, SEEDS, adaptive=True, initial=ip)
rows = [
    ("ortalama tamamlanan değer", f"{base['mean_value']:.1f}", f"{adap['mean_value']:.1f}"),
    ("kaybedilen drone / görev", f"{base['drones_lost_per_run']:.2f}", f"{adap['drones_lost_per_run']:.2f}"),
    ("boşa tekrarlanan görev / görev", f"{base['duplicate_tasks_per_run']:.2f}", f"{adap['duplicate_tasks_per_run']:.2f}"),
]
print(f"  {'metrik':34s}{'plansız':>10s}{'uyarlanabilir':>16s}")
for n, a, b in rows:
    print(f"  {n:34s}{a:>10s}{b:>16s}")

d_val = base["mean_value"] - adap["mean_value"]
d_lost = base["drones_lost_per_run"] - adap["drones_lost_per_run"]
if d_lost > 0 and d_val > 0:
    print(f"\n  Takas: uyarlanabilir mod ortalama {d_val:.1f} puan görev değerinden vazgeçip "
          f"{d_lost:.2f} drone kurtarıyor.\n  Kayıp bir drone {d_val / d_lost:.0f} puandan pahalıysa uyarlanabilir mod kazanır "
          f"(bir görev ortalama {sum(t.value for t in sc.tasks) / len(sc.tasks):.1f} puan).")

print("\n== ŞİFRELİ TELEMETRİ (telemetrycrypt) ==")
print(f"  gönderilen paket={adap['packets_sent']}, kanalda kaybolan={adap['packets_dropped']}")
print(f"  saldırgan paketi={adap['attacks_injected']}, reddedilen: tekrar={adap['replay_rejected']}, "
      f"sahte/bozuk={adap['tamper_rejected']}")
print(f"  paket başına ek yük={adap['crypto_overhead_bytes']} bayt, "
      f"şifreleme+çözme ort.={adap['crypto_us_per_packet']:.0f} µs")
print(f"  yeniden planlama süresi ort.={adap['mean_replan_ms']:.0f} ms, "
      f"yeniden plan güveni ort.=%{adap['mean_replan_confidence'] * 100:.1f}")
sys.exit(0)
