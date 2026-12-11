import pytest

pytest.importorskip("telemetrycrypt")

from fleetplan.mission import aggregate, default_scenario, initial_plan, run_mission  # noqa: E402


@pytest.fixture(scope="module")
def setup():
    sc = default_scenario()
    return sc, initial_plan(sc)


def test_deterministic(setup):
    sc, ip = setup
    a = run_mission(sc, ip, seed=3)
    b = run_mission(sc, ip, seed=3)
    assert (a.value, a.lost, a.sent, a.dropped) == (b.value, b.lost, b.sent, b.dropped)


def test_all_attacks_rejected(setup):
    sc, ip = setup
    a = aggregate(sc, range(6), adaptive=True, initial=ip)
    assert a["attacks_injected"] > 0
    assert a["replay_rejected"] + a["tamper_rejected"] == a["attacks_injected"]


def test_faulty_drone_isolated_and_replanned(setup):
    sc, ip = setup
    r = run_mission(sc, ip, seed=0, adaptive=True)
    assert "d2" in r.isolated and r.replans >= 1
    assert all(c >= 0.9 for c in r.replan_confidence)


def test_adaptive_loses_no_more_drones(setup):
    sc, ip = setup
    base = aggregate(sc, range(12), adaptive=False, initial=ip)
    adap = aggregate(sc, range(12), adaptive=True, initial=ip)
    assert adap["drones_lost_per_run"] <= base["drones_lost_per_run"]


def test_no_fault_no_replan(setup):
    sc, ip = setup
    sc2 = default_scenario()
    sc2.fault_round = 999
    sc2.drop_prob = 0.0
    r = run_mission(sc2, ip, seed=1, adaptive=True)
    assert r.replans == 0 and r.value == r.total_value and not r.lost


def test_handshake_mode_same_mission_outcome(setup):
    sc, ip = setup
    a = run_mission(sc, ip, seed=2, handshake=False)
    b = run_mission(sc, ip, seed=2, handshake=True)
    assert (a.value, a.lost, a.sent, a.dropped) == (b.value, b.lost, b.sent, b.dropped)


def test_handshake_mode_rejects_mitm_and_packet_attacks(setup):
    sc, ip = setup
    b = run_mission(sc, ip, seed=4, handshake=True)
    assert b.hs_mitm_rejected == 1
    assert b.replay_rejected + b.tamper_rejected == b.attacks_injected > 0
    assert b.hs_bytes > 0 and b.hs_ms > 0


def test_key_leak_decrypts_everything_with_fixed_key_but_handshake_keeps_no_ephemeral(setup):
    sc, ip = setup
    a = run_mission(sc, ip, seed=1, handshake=False)
    b = run_mission(sc, ip, seed=1, handshake=True)
    assert a.leak_total > 0 and a.leak_decrypted == a.leak_total
    assert b.leak_decrypted == 0 and b.ephemeral_retained is False
