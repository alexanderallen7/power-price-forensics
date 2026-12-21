"""Anatomy of a spike: components, the classification rule, and which zones spike together."""
import numpy as np
import pandas as pd
import pytest

from ppf import decompose


def test_system_wide_when_energy_alone_reaches_the_threshold():
    out = decompose.classify(energy=np.array([200.0]), losses=np.array([5.0]), threshold=np.array([200.0]))
    assert list(out) == ["system"]


def test_local_congestion_when_energy_plus_losses_falls_short():
    out = decompose.classify(energy=np.array([60.0]), losses=np.array([4.0]), threshold=np.array([200.0]))
    assert list(out) == ["congestion"]


def test_losses_tipped_when_losses_carry_energy_over_the_threshold():
    out = decompose.classify(energy=np.array([195.0]), losses=np.array([6.0]), threshold=np.array([200.0]))
    assert list(out) == ["losses"]


def test_classification_uses_each_rows_own_threshold():
    out = decompose.classify(energy=np.array([250.0, 250.0]), losses=np.array([0.0, 0.0]),
                             threshold=np.array([200.0, 450.0]))
    assert list(out) == ["system", "congestion"]


def test_component_shares_add_to_one():
    df = pd.DataFrame({"lbmp": [400.0, 250.0], "energy": [100.0, 240.0],
                       "losses": [20.0, 15.0], "congestion": [280.0, -5.0]})
    sh = decompose.shares(df)
    assert np.allclose(sh.sum(axis=1), 1.0)
    assert sh["congestion_share"].iloc[0] == pytest.approx(0.70)
    assert sh["congestion_share"].iloc[1] < 0


def stamps(n):
    return list(pd.date_range("2021-06-01 12:00", periods=n, freq="5min", tz="UTC"))


def spike_table(pairs):
    return pd.DataFrame(pairs, columns=["zone", "ts_utc"])


def test_breadth_counts_zones_in_spike_at_the_same_time():
    t = stamps(3)
    sp = spike_table([("A", t[0]), ("B", t[0]), ("C", t[0]), ("A", t[1]), ("B", t[2])])
    dist = decompose.breadth(sp)
    assert dist.to_dict() == {1: 2, 3: 1}


def test_conditional_co_spike_table():
    t = stamps(4)
    sp = spike_table([("A", t[0]), ("A", t[1]), ("A", t[2]), ("A", t[3]), ("B", t[0]), ("B", t[1])])
    cond, _ = decompose.co_spike(sp, ["A", "B", "C"])
    assert cond.loc["A", "A"] == 1.0
    assert cond.loc["A", "B"] == pytest.approx(0.5)    # B spikes in half of A's spike intervals
    assert cond.loc["B", "A"] == pytest.approx(1.0)    # A spikes whenever B does
    assert cond.loc["A", "C"] == 0.0
    assert np.isnan(cond.loc["C", "A"])                # C never spikes


def test_jaccard_overlap_is_symmetric():
    t = stamps(4)
    sp = spike_table([("A", t[0]), ("A", t[1]), ("A", t[2]), ("B", t[2]), ("B", t[3])])
    _, jac = decompose.co_spike(sp, ["A", "B"])
    assert jac.loc["A", "B"] == jac.loc["B", "A"] == pytest.approx(1 / 4)
    assert jac.loc["A", "A"] == 1.0


def test_anatomy_summary_reports_dollars_shares_and_class_mix():
    sp = pd.DataFrame({
        "zone": ["A", "A", "B"],
        "lbmp": [400.0, 300.0, 1000.0],
        "energy": [100.0, 250.0, 900.0],
        "losses": [20.0, 10.0, 50.0],
        "congestion": [280.0, 40.0, 50.0],
        "threshold": [200.0, 200.0, 200.0],
    })
    out = decompose.anatomy(sp).set_index("zone")
    assert out.loc["A", "n"] == 2
    assert out.loc["A", "mean_congestion"] == pytest.approx(160.0)
    assert out.loc["A", "share_system"] == pytest.approx(0.5)
    assert out.loc["A", "share_congestion"] == pytest.approx(0.5)
    assert out.loc["B", "share_system"] == 1.0
    # Dollar-weighted share: congestion dollars over price dollars.
    assert out.loc["A", "congestion_dollar_share"] == pytest.approx(320.0 / 700.0)
