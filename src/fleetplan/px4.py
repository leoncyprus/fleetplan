"""PX4 .ulg uçuş loglarından fleetplan belirsizlik parametrelerini çıkarır.

Her log tek bir uçuşu özetler: harcanan enerji (Wh), ortalama rüzgâr hızı (m/s) ve süre.
Enerji, `battery_status` konusundaki `discharged_mah` ve `voltage_v` alanlarından,
rüzgâr `wind_estimate` (eski/yeni sürümlerde `estimator_wind`) konusundan (windspeed_north/east) okunur. Rüzgâr konusu yoksa
rüzgâr None kalır, enerji kalibrasyonu yine çalışır.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np

from .core import Uncertainty, calibrate_uncertainty


@dataclass(frozen=True)
class FlightSummary:
    energy_wh: float
    duration_s: float
    mean_wind_ms: float | None


# PX4 sürümüne göre rüzgâr konusu adı değişir (gerçek loglarda `wind_estimate` görüldü).
WIND_TOPICS = ("wind_estimate", "estimator_wind", "wind")


def _dataset(ulog, name: str):
    try:
        return ulog.get_dataset(name).data
    except (KeyError, IndexError, ValueError):
        return None


def summarize(
    ulog, min_duration_s: float = 60.0, min_power_w: float = 10.0, max_power_w: float = 20000.0
) -> FlightSummary:
    """Açılmış bir `pyulog.ULog` (veya aynı get_dataset arayüzüne sahip nesne) özetler.

    Gerçek halka açık loglarda çoğu zaman akım sensörü yoktur (discharged_mah ≈ 0) ya da
    değerler sentetiktir; bu yüzden ortalama güç [min_power_w, max_power_w] dışındaysa ya da
    süre min_duration_s'den kısaysa ValueError atılır, sessizce sıfıra yakın enerji dönmez.
    """
    bat = _dataset(ulog, "battery_status")
    if bat is None or len(bat["timestamp"]) < 2:
        raise ValueError("log'da yeterli battery_status verisi yok")
    t = np.asarray(bat["timestamp"], float) * 1e-6
    mah = np.asarray(bat["discharged_mah"], float)
    v = np.asarray(bat["voltage_v"], float)
    # Enerji = ∫ V dQ: mAh artışını anlık gerilimle çarp.
    dq_ah = np.clip(np.diff(mah), 0, None) / 1000.0
    energy = float(np.sum(dq_ah * 0.5 * (v[1:] + v[:-1])))
    duration = float(t[-1] - t[0])
    if energy <= 0:
        raise ValueError("log'da pozitif enerji tüketimi yok")
    if duration < min_duration_s:
        raise ValueError(f"batarya verisi çok kısa ({duration:.0f} s)")
    power = energy * 3600.0 / duration
    if not min_power_w <= power <= max_power_w:
        raise ValueError(f"ortalama güç inandırıcı değil ({power:.3g} W): akım sensörü yok ya da sentetik log")
    wind = next((d for d in map(lambda n: _dataset(ulog, n), WIND_TOPICS) if d is not None), None)
    mean_wind = None
    if wind is not None and len(wind["timestamp"]):
        mean_wind = float(np.mean(np.hypot(wind["windspeed_north"], wind["windspeed_east"])))
    if mean_wind == 0.0:  # tahmin edici çalışmamış (rüzgâr tahmini sıfır): tahmin yok say
        mean_wind = None
    return FlightSummary(energy, duration, mean_wind)


def summarize_file(path: str) -> FlightSummary:
    from pyulog import ULog

    return summarize(ULog(path))


def calibrate_from_flights(
    flights: Sequence[FlightSummary], predict_wh: Callable[[FlightSummary], float]
) -> Uncertainty:
    """`predict_wh(uçuş)`: planlayıcının o uçuş için öngördüğü enerji (Wh).

    Oran = gerçek / öngörü; log-oranın ortalaması bias, std'si wind_sigma olur.
    """
    return calibrate_uncertainty(
        [f.energy_wh for f in flights], [predict_wh(f) for f in flights]
    )
