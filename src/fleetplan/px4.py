"""PX4 .ulg uçuş loglarından fleetplan belirsizlik parametrelerini çıkarır.

Her log tek bir uçuşu özetler: harcanan enerji (Wh), ortalama rüzgâr hızı (m/s) ve süre.
Enerji, `battery_status` konusundaki `discharged_mah` ve `voltage_v` alanlarından,
rüzgâr `estimator_wind` konusundan (windspeed_north/east) okunur. Rüzgâr konusu yoksa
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


def _dataset(ulog, name: str):
    try:
        return ulog.get_dataset(name).data
    except (KeyError, IndexError, ValueError):
        return None


def summarize(ulog) -> FlightSummary:
    """Açılmış bir `pyulog.ULog` (veya aynı get_dataset arayüzüne sahip nesne) özetler."""
    bat = _dataset(ulog, "battery_status")
    if bat is None or len(bat["timestamp"]) < 2:
        raise ValueError("log'da yeterli battery_status verisi yok")
    t = np.asarray(bat["timestamp"], float) * 1e-6
    mah = np.asarray(bat["discharged_mah"], float)
    v = np.asarray(bat["voltage_v"], float)
    # Enerji = ∫ V dQ: mAh artışını anlık gerilimle çarp.
    dq_ah = np.clip(np.diff(mah), 0, None) / 1000.0
    energy = float(np.sum(dq_ah * 0.5 * (v[1:] + v[:-1])))
    if energy <= 0:
        raise ValueError("log'da pozitif enerji tüketimi yok")
    wind = _dataset(ulog, "estimator_wind")
    mean_wind = None
    if wind is not None and len(wind["timestamp"]):
        mean_wind = float(np.mean(np.hypot(wind["windspeed_north"], wind["windspeed_east"])))
    return FlightSummary(energy, float(t[-1] - t[0]), mean_wind)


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
