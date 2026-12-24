"""Static figures: drawn from the same JSON the site uses, and repeatable byte for byte."""
import json

import numpy as np
import pytest

from ppf import config, figures, sitedata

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
    write_phase2(tmp_path / "data", rng)
    write_phase3(tmp_path / "data", rng)
    return tmp_path / "data"


SQUARE = [{"type": "Feature", "properties": {"name": "Somewhere"},
           "geometry": {"type": "MultiPolygon", "coordinates": [[[[-106, 26], [-93, 26], [-93, 36], [-106, 36], [-106, 26]]]]}}]


def made_up_case(key, title, markets, days, rng, bins):
    """A storm payload in the shape sitedata.cases writes: hourly prices that jump for the middle third."""
    hours = [f"2021-02-{10 + h // 24:02d}T{h % 24:02d}:00" for h in range(days * 24)]
    n = len(hours)
    storm = (np.arange(n) > n // 3) & (np.arange(n) < 2 * n // 3)
    out = []
    for name, zones in markets:
        rt = {z: np.where(storm, 3000.0, 30.0) + rng.uniform(0, 5, n) for z in zones}
        out.append({
            "key": name.lower(), "name": name, "region": "Somewhere", "clock": "Central", "reference": zones[0],
            "locations": [{"key": z, "label": z.title(), "kind": "hub", "lat": 28 + 2 * i, "lon": -104 + 3 * i}
                          for i, z in enumerate(zones)],
            "hours": hours, "rt": {z: v.round(2).tolist() for z, v in rt.items()},
            "da": {z: np.roll(v, 24).round(2).tolist() for z, v in rt.items()},
            "load": (50000 + 8000 * np.sin(np.arange(n) / 4)).round().tolist(),
            "fine": {"minutes": 60, "series": {}},
        })
    return {"key": key, "title": title, "start": "2021-02-10", "end": f"2021-02-{9 + days}", "cap": None, "bins": bins,
            "shapes": SQUARE, "markets": out, "temps": {"hours": hours, "cities": []}}


def write_phase2(data_dir, rng):
    keys = ["nyiso", "ercot", "pjm", "miso", "spp", "caiso", "isone"]
    rates = {k: float(r) for k, r in zip(keys, [9.9, 19.0, 6.6, 6.4, 11.6, 7.4, 10.9])}
    markets = {
        "window": {"start": "2021-01-01", "end": "2022-06-30"}, "years": [2021, 2022],
        "markets": [{"key": k, "name": k.upper(), "region": "", "clock": "", "reference": "", "reference_label": ""} for k in keys],
        "market": [{"market": k, "spike_rate": rates[k]} for k in keys],
        "market_year": [{"market": k, "year": y, "spike_rate": rates[k] * f} for k in keys for y, f in ((2021, 0.6), (2022, 1.4))],
    }
    (data_dir / "markets").mkdir(parents=True)
    (data_dir / "markets" / "markets.json").write_text(json.dumps(markets))
    four = ["nyiso", "ercot", "spp", "caiso"]
    main = {**markets, "window": {"start": "2021-01-01", "end": "2022-11-30"},
            "markets": [m for m in markets["markets"] if m["key"] in four],
            "market": [m for m in markets["market"] if m["market"] in four],
            "market_year": [m for m in markets["market_year"] if m["market"] in four]}
    (data_dir / "markets" / "main.json").write_text(json.dumps(main))
    (data_dir / "cases").mkdir(parents=True)
    uri = made_up_case("uri", "Winter Storm Uri", [("ERCOT", ["north", "south", "west"])], 3, rng, [50, 200, 1000, 5000, 8900])
    elliott = made_up_case("elliott", "Winter Storm Elliott", [("PJM", ["western"]), ("NYISO", ["hudson"])], 3, rng,
                           [50, 200, 500, 1000, 2000])
    (data_dir / "cases" / "uri.json").write_text(json.dumps(uri))
    (data_dir / "cases" / "elliott.json").write_text(json.dumps(elliott))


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


def draw_from_site_data(name):
    """One figure laid out from the committed site data, as the README shows it."""
    import matplotlib.pyplot as plt
    folder, spec = config.SITE_SRC / "data", figures.FIGURES[name]
    files = [spec["data"]] if "data" in spec else ["nyiso/home.json", "nyiso/study.json"]
    with plt.rc_context(figures.STYLE):
        fig = spec["draw"](spec, *(json.loads((folder / f).read_text(encoding="utf-8")) for f in files))
        fig.canvas.draw()
    return fig


def test_every_figure_carries_a_source_line_and_no_text_runs_off_its_edge():
    import matplotlib.pyplot as plt
    assert all(spec["source"].startswith("Source") for spec in figures.FIGURES.values())
    cut = []
    for name in figures.FIGURES:
        fig = draw_from_site_data(name)
        width, height = fig.canvas.get_width_height()
        boxes = [(t.get_text(), t.get_window_extent()) for t in fig.texts]      # title, subtitle, notes and source
        plt.close(fig)
        cut += [(name, text) for text, b in boxes if b.x0 < 0 or b.y0 < 0 or b.x1 > width or b.y1 > height]
    assert not cut


def write_phase3(data_dir, rng):
    keys = ["nyiso", "ercot", "pjm", "miso", "spp", "caiso", "isone"]
    gains = rng.normal(0, 0.3, len(keys))
    model = {
        "markets": [{"key": k, "name": k.upper(), "dm_mean": float(g), "dm_se": 0.15, "rule1": bool(g > 0.3),
                     "mae_change": float(-g / 12), "mae_da": 12.0, "mae_model": float(12 - g)} for k, g in zip(keys, gains)],
        "events": [{"key": k, "event": e, "bss": float(b), "lo": float(b - 0.01), "hi": float(b + 0.01)}
                   for k in keys for e, b in (("up", rng.normal(0.01, 0.01)), ("up10", 0.0), ("down10", 0.0))],
    }
    days = 500
    cum = np.cumsum(rng.normal(20, 900, days))
    mid = np.cumsum(rng.normal(0, 300, days))
    trading = {
        "days": [str(np.datetime64("2022-01-01") + int(i)) for i in range(days)],
        "cum": cum.round().tolist(), "profit": float(cum[-1]), "p95": float(mid[-1] + 9000),
        "band": {"lo": (mid - 9000).round().tolist(), "mid": mid.round().tolist(), "hi": (mid + 9000).round().tolist()},
        "shuffles": {"edges": [-20000.0, 0.0, 20000.0], "count": [480, 520]},
        "bankroll": 100000.0, "bankroll_path": (100000 + cum).round().tolist(),
        "run2": {"bankroll": (100000 + cum / 20).round().tolist(), "profit": float(cum[-1] / 20)},
    }
    four = ["nyiso", "ercot", "spp", "caiso"]
    main = {"markets": [m for m in model["markets"] if m["key"] in four], "events": [e for e in model["events"] if e["key"] in four]}
    (data_dir / "model").mkdir(parents=True)
    (data_dir / "model" / "model.json").write_text(json.dumps(model))
    (data_dir / "model" / "main.json").write_text(json.dumps(main))
    (data_dir / "model" / "trading.json").write_text(json.dumps(trading))


def test_phase_three_figures_are_in_the_set():
    assert {"model_vs_day_ahead.png", "paper_trading.png"} <= set(figures.FIGURES)
    assert figures.FIGURES["paper_trading.png"]["data"] == "model/trading.json"


def test_each_window_has_its_own_figures():
    assert figures.FIGURES["markets_spike_rate.png"]["data"] == "markets/main.json"
    assert figures.FIGURES["markets_spike_rate_seven.png"]["data"] == "markets/markets.json"
    assert figures.FIGURES["model_vs_day_ahead.png"]["data"] == "model/main.json"
    assert figures.FIGURES["model_vs_day_ahead_seven.png"]["data"] == "model/model.json"


def test_both_model_figures_are_titled_by_the_finding_and_label_their_ticks_exactly():
    import matplotlib.pyplot as plt
    for name, count in (("model_vs_day_ahead.png", "four"), ("model_vs_day_ahead_seven.png", "seven")):
        assert figures.FIGURES[name]["title"] == f"Adding the model's forecast raised the error in all {count} markets"
        fig = draw_from_site_data(name)
        skill = fig.axes[1]
        low, high = skill.get_xlim()
        ticks = [(value, label.get_text()) for value, label in zip(skill.get_xticks(), skill.get_xticklabels())
                 if low <= value <= high]
        plt.close(fig)
        assert len(ticks) >= 3
        assert all(abs(float(text.rstrip("%")) / 100 - value) < 1e-9 for value, text in ticks), ticks


def test_figures_with_the_three_markets_from_the_public_copy_say_where_their_data_ends():
    for name in ("markets_spike_rate_seven.png", "model_vs_day_ahead_seven.png", "paper_trading.png", "elliott_day_ahead_by_day.png"):
        spec = figures.FIGURES[name]
        assert "data ends June 22, 2025" in spec["sub"] + " " + spec["source"], name


def test_the_trading_figure_is_titled_by_the_finding_and_draws_both_runs(data_dir, tmp_path):
    spec = figures.FIGURES["paper_trading.png"]
    assert "lost money" in spec["title"] and "whole bankroll" not in spec["title"]
    data = json.loads((data_dir / "model" / "trading.json").read_text())
    import matplotlib.pyplot as plt
    with plt.rc_context(figures.STYLE):
        fig = spec["draw"](spec, data)
    lines = [line for ax in fig.axes for line in ax.get_lines() if len(line.get_xdata()) == len(data["days"])]
    plt.close(fig)
    assert len(lines) == 2                                 # the planned run's bankroll and the second run's


def test_phase_two_figures_are_in_the_set():
    assert {"markets_spike_rate.png", "uri_price_and_load.png", "elliott_day_ahead_by_day.png"} <= set(figures.FIGURES)


def test_daily_means_group_hours_by_calendar_day():
    hours = ["2021-02-10T22:00", "2021-02-10T23:00", "2021-02-11T00:00", "2021-02-11T01:00"]
    assert figures.daily_means(hours, [10.0, 30.0, None, 50.0]) == [("2021-02-10", 20.0), ("2021-02-11", 50.0)]


def test_replay_is_a_short_looping_gif_that_fits_in_a_readme(data_dir, tmp_path):
    from PIL import Image
    path = figures.build_replay(out=tmp_path / "figures", data_dir=data_dir, log=lambda *_: None)
    assert path.name == "uri_replay.gif" and path.read_bytes().startswith(b"GIF89a")
    with Image.open(path) as im:
        assert im.n_frames == 36                      # 72 made-up hours, one frame for every two
        assert 600 <= im.width <= 900 and im.info.get("loop") == 0
    assert path.stat().st_size < 3_000_000


def test_same_data_gives_an_identical_replay(data_dir, tmp_path):
    one = figures.build_replay(out=tmp_path / "one", data_dir=data_dir, log=lambda *_: None)
    two = figures.build_replay(out=tmp_path / "two", data_dir=data_dir, log=lambda *_: None)
    assert one.read_bytes() == two.read_bytes()


def _png_size(path):
    import struct
    head = path.read_bytes()[:24]
    assert head[:8] == PNG_MAGIC
    return struct.unpack(">II", head[16:24])


def test_the_link_preview_is_a_1200_by_630_png_drawn_from_the_hero_data(data_dir, tmp_path):
    path = figures.build_preview(tmp_path / "assets", data_dir, log=lambda _: None)
    assert path.name == "preview.png" and _png_size(path) == (1200, 630)
    again = figures.build_preview(tmp_path / "again", data_dir, log=lambda _: None)
    assert path.read_bytes() == again.read_bytes()
    assert path.stat().st_size < 400_000                    # link previews are fetched by chat apps on phones


def test_the_icons_are_square_pngs_of_the_sizes_the_pages_link(tmp_path):
    paths = figures.build_icons(tmp_path, log=lambda _: None)
    assert {p.name: _png_size(p) for p in paths} == {"favicon.png": (48, 48), "apple-touch-icon.png": (180, 180)}
    again = figures.build_icons(tmp_path / "again", log=lambda _: None)
    assert [p.read_bytes() for p in paths] == [p.read_bytes() for p in again]
