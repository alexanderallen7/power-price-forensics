"""Static figures: drawn from the same JSON the site uses, and repeatable byte for byte."""
import json

import numpy as np
import pytest

from ppf import figures, sitedata

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@pytest.fixture
def data_dir(tmp_path):
    rng = np.random.default_rng(7)
    zones = sitedata.zone_meta()
    ids = [z["id"] for z in zones]
    days = 400
    price = np.round(rng.gamma(2.0, 60.0, days)).tolist()
    price[100], price[300] = 5200, 7100
    home = {
        "zones": zones, "years": [2021, 2022],
        "trace": {"start": "2021-01-01", "max_price": price, "spikes": [int(p > 300) for p in price],
                  "labels": [{"date": "2021-04-11", "price": 5200, "zone": "Capital"},
                             {"date": "2021-10-28", "price": 7100, "zone": "Long Island"}]},
    }
    shares = rng.dirichlet([5, 3, 1], len(ids))
    drivers = []
    for driver, bins in {"load_bin": ["0-50", "50-80", "80-95", "95-99", "99-100"],
                         "temp_bin": ["<20", "20-40", "40-75", "75-85", ">=85"],
                         "hour_block": ["0-5", "6-9", "10-15", "16-20", "21-23"],
                         "error_bin": ["<-3", "-3 to -1", "-1 to 1", "1 to 3", ">3"]}.items():
        for b in bins:
            drivers.append({"driver": driver, "title": driver, "bin": b, "base": bins[0], "n": 1000,
                            "spikes": 30, "rate": float(rng.uniform(0.01, 0.3)), "ratio_to_base": 1.0})
    rt = rng.uniform(210, 900, 300)
    study = {
        "zones": zones,
        "spike_zone": [{"zone": z, "hours_per_year": float(rng.uniform(50, 210))} for z in ids],
        "spike_month_hour": [{"local_month": m, "local_hour": h, "spikes": int(rng.integers(0, 900))}
                             for m in range(1, 13) for h in range(24)],
        "anatomy_zone": [{"zone": z, "share_system": float(s[0]), "share_congestion": float(s[1]),
                          "share_losses": float(s[2])} for z, s in zip(ids, shares)],
        "driver_rates": drivers,
        "da_vs_rt": {"da": np.round(rt * rng.uniform(0.1, 1.3, 300)).tolist(), "rt": np.round(rt).tolist()},
        "spread_cumulative": {"start": "2021-01-01", "all": np.cumsum(rng.normal(0, 3, days)).round(1).tolist(),
                              "in_spikes": (-np.cumsum(rng.uniform(0, 4, days))).round(1).tolist(),
                              "outside_spikes": np.cumsum(rng.uniform(0, 4, days)).round(1).tolist()},
    }
    out = tmp_path / "data" / "nyiso"
    out.mkdir(parents=True)
    (out / "home.json").write_text(json.dumps(home))
    (out / "study.json").write_text(json.dumps(study))
    return tmp_path / "data"


def test_build_writes_every_named_figure_as_a_png(data_dir, tmp_path):
    out = tmp_path / "figures"
    written = figures.build(out=out, data_dir=data_dir, log=lambda *_: None)
    assert sorted(p.name for p in written) == sorted(figures.FIGURES)
    for path in written:
        blob = path.read_bytes()
        assert blob.startswith(PNG_MAGIC) and len(blob) > 5000


def test_hero_is_wide_enough_for_a_readme(data_dir, tmp_path):
    from PIL import Image
    out = tmp_path / "figures"
    figures.build(out=out, data_dir=data_dir, log=lambda *_: None)
    with Image.open(out / "hero.png") as im:
        assert im.width >= 1600 and im.width / im.height > 2


def test_same_data_gives_identical_figures(data_dir, tmp_path):
    one = figures.build(out=tmp_path / "one", data_dir=data_dir, log=lambda *_: None)
    two = figures.build(out=tmp_path / "two", data_dir=data_dir, log=lambda *_: None)
    assert [p.read_bytes() for p in one] == [p.read_bytes() for p in two]


def test_every_figure_carries_a_source_line():
    assert all("NYISO" in spec["source"] for spec in figures.FIGURES.values())
