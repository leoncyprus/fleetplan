import numpy as np
import pytest

from fleetplan.px4 import FlightSummary, calibrate_from_flights, summarize


class _DS:
    def __init__(self, data):
        self.data = data


class FakeULog:
    def __init__(self, topics):
        self.topics = topics

    def get_dataset(self, name):
        if name not in self.topics:
            raise KeyError(name)
        return _DS(self.topics[name])


def _log(wh=20.0, volts=22.2, wind=(3.0, 4.0), n=200):
    mah = np.linspace(0, wh / volts * 1000, n)
    topics = {
        "battery_status": {
            "timestamp": np.arange(n) * 1_000_000,
            "discharged_mah": mah,
            "voltage_v": np.full(n, volts),
        }
    }
    if wind:
        topics["estimator_wind"] = {
            "timestamp": np.arange(10),
            "windspeed_north": np.full(10, wind[0]),
            "windspeed_east": np.full(10, wind[1]),
        }
    return FakeULog(topics)


def test_energy_and_wind_extracted():
    s = summarize(_log(wh=20.0))
    assert s.energy_wh == pytest.approx(20.0, rel=1e-6)
    assert s.mean_wind_ms == pytest.approx(5.0)
    assert s.duration_s == pytest.approx(199.0)


def test_missing_wind_topic_is_none():
    assert summarize(_log(wind=None)).mean_wind_ms is None


def test_missing_battery_raises():
    with pytest.raises(ValueError):
        summarize(FakeULog({}))


def test_calibration_recovers_known_bias():
    rng = np.random.default_rng(0)
    pred = 20.0
    flights = [summarize(_log(wh=pred * np.exp(0.15 + 0.08 * rng.standard_normal()))) for _ in range(300)]
    u = calibrate_from_flights(flights, lambda f: pred)
    assert u.bias == pytest.approx(0.15, abs=0.02)
    assert u.wind_sigma == pytest.approx(0.08, abs=0.02)


def test_implausible_power_rejected():
    with pytest.raises(ValueError):
        summarize(_log(wh=0.001))  # akım sensörü yok: ~0 Wh
    with pytest.raises(ValueError):
        summarize(_log(wh=500000.0))  # sentetik/bozuk: 150 kW


def test_zero_wind_estimate_means_no_estimate():
    assert summarize(_log(wind=(0.0, 0.0))).mean_wind_ms is None
