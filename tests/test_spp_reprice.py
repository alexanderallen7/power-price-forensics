"""SPP's repriced interval files, and laying them over EIA's copy of SPP prices."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from ppf import compare
from ppf.ingest import spp

FIX = Path(__file__).parent / "fixtures" / "spp"
RT = "RTBM-LMP-SL-202102151205-R1-RC6.csv"
DA1 = "DA-LMP-SL-202102130100-R1-RC6.csv"
DA2 = "DA-LMP-SL-202102130100-R2-RC6.csv"


def text(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def test_file_name_gives_market_month_and_revision():
    assert spp.parse_name(RT) == ("rt", 2021, 2, 1)
    assert spp.parse_name(DA2) == ("da", 2021, 2, 2)
    assert spp.parse_name("SPP Repricing.pdf") is None


def test_real_time_file_keeps_the_two_hubs_under_their_study_names():
    df = spp.parse_reprice(text(RT), "rt")
    assert list(df.columns) == ["ts_utc", "zone", "lbmp", "energy", "congestion", "losses", "interval_min"]
    assert set(df["zone"]) == {"North Hub", "South Hub"}
    south = df[df["zone"] == "South Hub"].iloc[0]
    # the interval ending 12:05 Central on 2021-02-15 starts at 18:00 UTC
    assert south["ts_utc"] == pd.Timestamp("2021-02-15 18:00", tz="UTC")
    assert south["interval_min"] == 5
    assert south["lbmp"] == pytest.approx(4277.9466)
    assert south["energy"] + south["congestion"] + south["losses"] == pytest.approx(south["lbmp"], abs=0.001)


def test_day_ahead_file_is_hourly():
    df = spp.parse_reprice(text(DA1), "da")
    assert set(df["interval_min"]) == {60}
    assert df["ts_utc"].iloc[0] == pd.Timestamp("2021-02-13 06:00", tz="UTC")


def test_latest_revision_wins():
    files = [(DA1, text(DA1)), (DA2, text(DA2))]
    out = spp.combine(files, "da")
    assert len(out) == 2
    south = out[out["zone"] == "South Hub"].iloc[0]
    assert south["lbmp"] == pytest.approx(178.5769)
    assert south["revision"] == 2
    # order of the files does not matter
    again = spp.combine(files[::-1], "da")
    assert again[again["zone"] == "South Hub"]["lbmp"].iloc[0] == pytest.approx(178.5769)


def test_repriced_values_replace_the_first_published_ones():
    ts = pd.date_range("2021-02-15 17:55", periods=3, freq="5min", tz="UTC")
    first = pd.DataFrame({"ts_utc": ts, "zone": "South Hub", "lbmp": [3000.0, 53525.5779, 53028.282],
                          "energy": [2900.0, 50000.0, 50000.0], "congestion": 0.0, "losses": 0.0})
    fixes = spp.combine([(RT, text(RT))], "rt")
    out, replaced, added = compare.apply_corrections(first, fixes)
    south = out[out["zone"] == "South Hub"].set_index("ts_utc")
    assert replaced == 1 and added == 1          # South Hub replaced, North Hub was not in the first copy
    assert south.loc[ts[1], "lbmp"] == pytest.approx(4277.9466)
    assert south.loc[ts[1], "energy"] == pytest.approx(3938.1126)
    assert south.loc[ts[0], "lbmp"] == 3000.0 and south.loc[ts[2], "lbmp"] == pytest.approx(53028.282)
    assert not out.duplicated(["zone", "ts_utc"]).any()


def test_no_corrections_leaves_prices_alone():
    first = pd.DataFrame({"ts_utc": pd.date_range("2021-01-01", periods=2, freq="h", tz="UTC"), "zone": "South Hub",
                          "lbmp": [1.0, 2.0], "energy": np.nan, "congestion": np.nan, "losses": np.nan})
    out, replaced, added = compare.apply_corrections(first, None)
    assert (replaced, added) == (0, 0)
    assert out["lbmp"].tolist() == [1.0, 2.0]
