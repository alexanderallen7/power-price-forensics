"""Pre-aggregated JSON for the site. Everything the pages draw comes from these files."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, spreads, store
from .ingest import http

ZONES = config.NYISO_ZONE_ORDER
START = pd.Timestamp(config.START)
TZ = config.NYISO_TZ
ATLAS_URL = "https://cdn.jsdelivr.net/npm/us-atlas@3.0.1/states-10m.json"
MAP_STATES = {"36": "New York", "42": "Pennsylvania", "34": "New Jersey", "09": "Connecticut",
              "25": "Massachusetts", "50": "Vermont", "33": "New Hampshire", "44": "Rhode Island"}


def letter(zone: str) -> str:
    return config.zone_letter(zone)


def dump(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, separators=(",", ":"), allow_nan=False), encoding="utf-8", newline="\n")


def clean(values, decimals: int | None = 0, scale: float = 1.0) -> list:
    """Numbers to a compact JSON list. Missing values become null."""
    arr = np.asarray(values, dtype=float) * scale
    out = []
    for v in arr:
        if np.isnan(v):
            out.append(None)
        elif decimals in (0, None):
            out.append(int(round(v)))
        else:
            out.append(round(float(v), decimals))
    return out


def records(df: pd.DataFrame, decimals: int = 4) -> list[dict]:
    out = []
    for row in df.to_dict("records"):
        item = {}
        for k, v in row.items():
            if isinstance(v, (np.floating, float)):
                item[k] = None if np.isnan(v) else round(float(v), decimals)
            elif isinstance(v, (np.integer,)):
                item[k] = int(v)
            elif isinstance(v, (np.bool_,)):
                item[k] = bool(v)
            elif isinstance(v, pd.Timestamp):
                item[k] = v.isoformat()
            else:
                item[k] = v
        out.append(item)
    return out


# ---------------------------------------------------------------------------------------------
# Map shapes
# ---------------------------------------------------------------------------------------------

def topo_to_features(topo: dict, object_name: str, keep: dict[str, str], min_step: float = 0.012) -> list[dict]:
    """Decode a TopoJSON object into GeoJSON features, thinned to about one point per kilometer."""
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in arc:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)

    def ring(indices):
        pts = []
        for i in indices:
            seg = arcs[i] if i >= 0 else arcs[~i][::-1]
            pts.extend(seg if not pts else seg[1:])
        thin = [pts[0]]
        for p in pts[1:-1]:
            if abs(p[0] - thin[-1][0]) + abs(p[1] - thin[-1][1]) >= min_step:
                thin.append(p)
        thin.append(pts[-1])
        return [[round(p[0], 3), round(p[1], 3)] for p in thin]

    features = []
    for geom in topo["objects"][object_name]["geometries"]:
        if geom["id"] not in keep:
            continue
        polys = [geom["arcs"]] if geom["type"] == "Polygon" else geom["arcs"]
        coords = [[ring(r) for r in poly] for poly in polys]
        coords = [[r for r in poly if len(r) >= 4] for poly in coords]
        coords = [poly for poly in coords if poly]
        features.append({"type": "Feature", "properties": {"name": keep[geom["id"]]},
                         "geometry": {"type": "MultiPolygon", "coordinates": coords}})
    return sorted(features, key=lambda f: f["properties"]["name"])


def atlas(cache: http.Cache | None = None) -> dict:
    cache = cache or http.Cache(config.RAW)
    return json.loads(cache.get(ATLAS_URL, "geo/us-atlas-states-10m.json"))


def map_shapes(cache: http.Cache | None = None) -> list[dict]:
    return topo_to_features(atlas(cache), "states", MAP_STATES)


# FIPS codes left off the national map: Alaska, Hawaii and the territories.
NOT_LOWER_48 = {"02", "15", "60", "66", "69", "72", "78"}


def state_shapes(topo: dict, ids: list[str] | None = None, min_step: float = 0.05) -> list[dict]:
    """State outlines by name. All of the lower 48 and DC unless `ids` (FIPS codes) is given."""
    names = {g["id"]: g["properties"]["name"] for g in topo["objects"]["states"]["geometries"]}
    keep = {i: n for i, n in names.items() if (i in ids if ids is not None else i not in NOT_LOWER_48)}
    return topo_to_features(topo, "states", keep, min_step)


# ---------------------------------------------------------------------------------------------
# Home
# ---------------------------------------------------------------------------------------------

def zone_meta() -> list[dict]:
    return [{"id": letter(z), "name": z, "label": config.NYISO_ZONES[z][1], "city": config.NYISO_ZONES[z][2],
             "lat": config.NYISO_ZONES[z][3], "lon": config.NYISO_ZONES[z][4]} for z in ZONES]


def home(out: Path) -> None:
    days = store.read_table("nyiso_flagged_days")
    rt = store.read_table("nyiso_rt5m")
    rt = rt[rt["local_date"] >= START]
    by = rt.groupby(["zone", "local_year"], observed=True)["lbmp"].agg(["mean", "max"]).reset_index()
    spikes = (days.assign(year=days["local_date"].dt.year).groupby(["zone", "year"], observed=True)["spikes"]
              .sum().reset_index())
    table = []
    for r in by.itertuples():
        n = int(spikes[(spikes["zone"] == r.zone) & (spikes["year"] == r.local_year)]["spikes"].iloc[0])
        table.append({"zone": letter(r.zone), "year": int(r.local_year), "mean_price": round(float(r.mean), 2),
                      "max_price": round(float(r.max), 2), "spike_intervals": n, "spike_hours": round(n * 5 / 60, 1)})
    all_years = rt.groupby("zone", observed=True)["lbmp"].agg(["mean", "max"])
    total_spikes = days.groupby("zone", observed=True)["spikes"].sum()
    n_years = config.END.year - config.START.year + 1
    for zone in ZONES:
        n = int(total_spikes[zone])
        table.append({"zone": letter(zone), "year": 0, "mean_price": round(float(all_years.loc[zone, "mean"]), 2),
                      "max_price": round(float(all_years.loc[zone, "max"]), 2), "spike_intervals": n,
                      "spike_hours": round(n * 5 / 60 / n_years, 1)})

    daily = days.groupby("local_date").agg(max_price=("max_price", "max"), spikes=("spikes", "sum")).sort_index()
    top_zone = days.loc[days.groupby("local_date")["max_price"].idxmax()].set_index("local_date")["zone"]
    peaks = daily.nlargest(400, "max_price")
    picked: list[pd.Timestamp] = []
    for d in peaks.index:                      # label the tallest days, at least 120 days apart
        if all(abs((d - p).days) >= 120 for p in picked):
            picked.append(d)
        if len(picked) == 5:
            break
    dump(out / "nyiso" / "home.json", {
        "zones": zone_meta(),
        "years": list(range(config.START.year, config.END.year + 1)),
        "zone_year": table,
        "trace": {"start": daily.index[0].strftime("%Y-%m-%d"), "max_price": clean(daily["max_price"]),
                  "spikes": clean(daily["spikes"]),
                  "labels": [{"date": d.strftime("%Y-%m-%d"), "price": round(float(daily.loc[d, "max_price"])),
                              "zone": config.zone_label(top_zone[d])} for d in sorted(picked)]},
        "shapes": map_shapes(),
    })


# ---------------------------------------------------------------------------------------------
# Spike explorer
# ---------------------------------------------------------------------------------------------

def _local_matrix(df: pd.DataFrame, col: str, days: pd.DatetimeIndex, how: str) -> np.ndarray:
    """Day by local-hour matrix. The repeated fall-back hour is combined; the skipped hour is missing."""
    grid = df.pivot_table(index="local_date", columns="local_hour", values=col, aggfunc=how)
    return grid.reindex(index=days, columns=range(24)).to_numpy()


def _slots(day: pd.Timestamp) -> int:
    """Number of 5-minute intervals in a local day: 288, or 276 and 300 on clock-change days."""
    from . import clean as _clean
    return _clean.expected_intervals(pd.Timestamp(day).date(), TZ, 5)


def energy_detail_name(year: int, month: int) -> str:
    """Statewide energy price, 5-minute, for the spike days of one month. Not a zone letter: zone E exists."""
    return f"energy_{year}-{month:02d}.json"


def zone_detail_name(zone_letter: str, year: int, month: int) -> str:
    return f"{zone_letter}_{year}-{month:02d}.json"


def explorer(out: Path) -> dict:
    rt = store.read_table("nyiso_rt5m")
    rt = rt[rt["local_date"] >= START]
    hourly = store.read_table("nyiso_hourly")
    hourly = hourly[hourly["local_date"] >= START]
    days_tbl = store.read_table("nyiso_flagged_days")
    spikes = store.read_table("nyiso_spikes")[["zone", "ts_utc"]].assign(spike=1)
    rt = rt.merge(spikes, on=["zone", "ts_utc"], how="left")
    rt["spike"] = rt["spike"].fillna(0)
    # Slot = 5-minute intervals elapsed since local midnight, so clock-change days have 276 or 300 slots.
    day_start = rt["local_date"].dt.tz_localize(TZ).dt.tz_convert("UTC")
    rt["slot"] = ((rt["ts_utc"] - day_start) / pd.Timedelta(minutes=5)).astype(int)

    spike_days_any = sorted(days_tbl.loc[days_tbl["spikes"] > 0, "local_date"].unique())
    energy = rt[rt["zone"] == ZONES[0]].set_index(["local_date", "slot"])["energy"]
    index = {"zones": zone_meta(), "years": list(range(config.START.year, config.END.year + 1)),
             "scale": 0.1, "files": 0, "bytes": 0}

    for year in index["years"]:
        days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
        for month in range(1, 13):
            wanted = [d for d in spike_days_any if d.year == year and d.month == month]
            payload = {}
            for d in wanted:
                payload[f"{d.day:02d}"] = clean(energy.loc[d].reindex(range(_slots(d))).to_numpy(), scale=10)
            dump(out / "nyiso" / "min5" / energy_detail_name(year, month), payload)

    for zone in ZONES:
        z = letter(zone)
        rz = rt[rt["zone"] == zone]
        hz = hourly[hourly["zone"] == zone]
        dz = days_tbl[days_tbl["zone"] == zone].set_index("local_date")
        for year in index["years"]:
            days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="D")
            ry, hy = rz[rz["local_year"] == year], hz[hz["local_year"] == year]
            dump(out / "nyiso" / "hours" / f"{z}_{year}.json", {
                "zone": z, "year": year, "days": len(days),
                "peak": clean(_local_matrix(ry, "lbmp", days, "max").ravel()),
                "spikes": clean(np.nan_to_num(_local_matrix(ry, "spike", days, "sum")).ravel()),
                "rt": clean(_local_matrix(hy, "rt", days, "mean").ravel(), 1),
                "e": clean(_local_matrix(hy, "rt_energy", days, "mean").ravel(), 1),
                "c": clean(_local_matrix(hy, "rt_congestion", days, "mean").ravel(), 1),
                "l": clean(_local_matrix(hy, "rt_losses", days, "mean").ravel(), 1),
                "da": clean(_local_matrix(hy, "da", days, "mean").ravel(), 1),
                "threshold": clean(dz["threshold"].reindex(days).to_numpy(), 1),
                "day_spikes": clean(dz["spikes"].reindex(days).to_numpy()),
            })
            for month in range(1, 13):
                rm = ry[ry["local_month"] == month]
                wanted = dz.index[(dz.index.year == year) & (dz.index.month == month) & (dz["spikes"] > 0)]
                payload = {}
                for d in wanted:
                    one = rm[rm["local_date"] == d].set_index("slot")
                    n = _slots(d)
                    payload[f"{d.day:02d}"] = {
                        "c": clean(one["congestion"].reindex(range(n)).to_numpy(), scale=10),
                        "l": clean(one["losses"].reindex(range(n)).to_numpy(), scale=10),
                    }
                dump(out / "nyiso" / "min5" / zone_detail_name(z, year, month), payload)

    files = list((out / "nyiso").rglob("*.json"))
    index["files"] = len(files)
    index["bytes"] = sum(f.stat().st_size for f in files)
    return index


# ---------------------------------------------------------------------------------------------
# Deep dive
# ---------------------------------------------------------------------------------------------

def study(out: Path) -> None:
    t = lambda name: store.read_table(f"t_{name}")
    sp = store.read_table("nyiso_spikes")
    zone_ids = {z: letter(z) for z in ZONES}

    def z(df, cols=("zone",)):
        df = df.copy()
        for c in cols:
            df[c] = df[c].astype(str).map(zone_ids)
        return df

    monthly = (sp.assign(ym=sp["local_date"].dt.strftime("%Y-%m")).groupby(["ym", "cls"]).size()
               .unstack(fill_value=0).reindex(pd.period_range("2021-01", "2025-12", freq="M").astype(str), fill_value=0))
    for cls in ("system", "congestion", "losses"):
        if cls not in monthly:
            monthly[cls] = 0

    hourly = store.read_table("nyiso_hourly")
    hourly = hourly[hourly["local_date"] >= START].dropna(subset=["da", "rt"])
    s = spreads.spread(hourly)
    edges = np.arange(-100, 105, 5)
    hist, _ = np.histogram(s.clip(-100, 100 - 1e-9), bins=edges)
    daily = s.groupby(hourly["local_date"]).mean().sort_index()
    flagged = store.read_table("nyiso_hourly_flagged")
    fs = spreads.spread(flagged)
    daily_spike = fs.where(flagged["rt_spike"], 0.0).groupby(flagged["local_date"]).sum() / len(ZONES) / 24
    daily_other = fs.where(~flagged["rt_spike"], 0.0).groupby(flagged["local_date"]).sum() / len(ZONES) / 24
    in_spike = flagged[flagged["rt_spike"]]

    dump(out / "nyiso" / "study.json", {
        "zones": zone_meta(),
        "spike_zone": records(z(t("spike_zone"))),
        "spike_zone_year": records(z(t("spike_zone_year"))),
        "spike_month_hour": records(t("spike_month_hour")),
        "spike_hour": records(t("spike_hour")),
        "spike_month": records(t("spike_month")),
        "monthly_class": {"months": list(monthly.index), "system": clean(monthly["system"]),
                          "congestion": clean(monthly["congestion"]), "losses": clean(monthly["losses"])},
        "event_minutes": records(t("event_minutes")),
        "anatomy_zone": records(z(t("anatomy_zone"))),
        "anatomy_year": records(t("anatomy_year")),
        "breadth": records(t("breadth")),
        "co_spike": records(z(t("co_spike"), ("given", "other"))),
        "driver_rates": records(t("driver_rates"), 5),
        "logit": records(t("logit")),
        "da_warning": records(t("da_warning")),
        "da_vs_rt": {"da": clean(in_spike["da"], 0), "rt": clean(in_spike["rt"], 0)},
        "spread_zone": records(z(t("spread_zone"))),
        "spread_grid": records(z(t("spread_grid"))),
        "spread_year": records(t("spread_year")),
        "spread_hour": records(t("spread_hour")),
        "spread_hist": {"edges": [int(e) for e in edges], "counts": [int(c) for c in hist]},
        "spread_cumulative": {"start": daily.index[0].strftime("%Y-%m-%d"),
                              "all": clean(daily.cumsum() / 1.0, 1),
                              "outside_spikes": clean(daily_other.sort_index().cumsum(), 1),
                              "in_spikes": clean(daily_spike.sort_index().cumsum(), 1)},
        "quality": records(t("quality")),
    })


# ---------------------------------------------------------------------------------------------
# Seven markets
# ---------------------------------------------------------------------------------------------

FULL = 12     # decimals kept where a page formats the value itself
MARKET_COLUMNS = ["spike_rate", "ref_spike_rate", "rt_mean", "da_mean", "rt_sd", "abs_change", "tail", "rt_max",
                  "spread_mean", "spread_median", "spread_mean_abs", "hours", "locations"]


def markets_payload(tables_prefix: str, start: str, end: str, keys: list[str]) -> dict:
    """What a comparison page draws, for the markets in `keys`, from the tables one comparison wrote."""
    from . import markets as mk

    t = lambda name: store.read_table(f"{tables_prefix}_{name}")  # noqa: E731
    chosen = [mk.MARKETS[k] for k in keys]
    loc = t("location").assign(year=0)
    loc_year = t("location_year").rename(columns={"local_year": "year"})
    cols = ["spike_rate", "rt_mean", "rt_sd", "spread_mean"]
    by_loc = pd.concat([loc, loc_year], ignore_index=True)[["market", "zone", "year"] + cols]
    by_loc = by_loc.rename(columns={"market": "m", "zone": "z"})
    market_year = t("year").rename(columns={"local_year": "year"})[["market", "year", "spike_rate", "rt_mean", "rt_sd", "spread_mean"]]
    return {
        "window": {"start": start, "end": end},
        "years": sorted(int(y) for y in market_year["year"].unique()),
        "markets": [{"key": m.key, "name": m.name, "region": m.region, "clock": m.clock, "reference": m.reference,
                     "reference_label": m.location(m.reference).label} for m in chosen],
        "locations": [{"m": m.key, "z": loc.key, "label": loc.label, "kind": loc.kind, "lat": loc.lat, "lon": loc.lon,
                       "ref": loc.key == m.reference} for m in chosen for loc in m.locations],
        # Not rounded here: the page rounds once, from the same value the registry formats.
        "loc_year": records(by_loc, FULL),
        "market": records(t("market")[["market"] + MARKET_COLUMNS], FULL),
        "market_common": records(t("common")[["market"] + MARKET_COLUMNS], FULL),
        "market_year": records(market_year, FULL),
        "market_season": records(t("season")[["market", "season", "spike_rate"]], FULL),
        "tests": records(t("tests"), FULL),
        "coverage": records(t("coverage"), FULL),
    }


def markets(out: Path, shapes: list[dict] | None = None, res=None) -> None:
    """The seven-market comparison, through the end of EIA's copy."""
    from . import markets as mk
    from .results import Results

    res = res or Results.load()
    payload = markets_payload("t_markets", res.value("markets.q6.window_start"), res.value("markets.q6.window_end"), mk.ORDER)
    payload["quality"] = records(store.read_table("t_markets_quality"))
    payload["shapes"] = state_shapes(atlas()) if shapes is None else shapes
    dump(out / "markets" / "markets.json", payload)


def markets_main(out: Path, res=None) -> None:
    """The four-market comparison, through the last complete month of the operators' own files."""
    from . import extend
    from .results import Results

    res = res or Results.load()
    dump(out / "markets" / "main.json",
         markets_payload("t_main", res.value("main.window.start"), res.value("main.window.end"), extend.MARKETS))


# ---------------------------------------------------------------------------------------------
# Case studies
# ---------------------------------------------------------------------------------------------

# Upper edges of the replay's price steps, dollars per megawatt-hour. One fixed scale per case.
CASE_BINS = {"uri": [50, 200, 1000, 5000, 8900], "elliott": [50, 200, 500, 1000, 2000]}
# States drawn behind each case's map (FIPS codes): the market's footprint and its neighbors.
CASE_STATES = {
    "uri": ["48", "40", "35", "22", "05"],
    "elliott": ["17", "18", "39", "42", "34", "10", "24", "11", "51", "54", "21", "37", "26", "47", "36", "09", "25",
                "50", "33", "44", "55"],
}


def cases(out: Path, keys: list[str] | None = None, shapes: dict[str, list] | None = None) -> None:
    for key in keys or list(CASE_BINS):
        payload = json.loads((config.DERIVED / f"case_{key}.json").read_text(encoding="utf-8"))
        for market in payload["markets"]:
            series = market["fine"]["series"]
            market["fine"]["series"] = {z: [None if v is None else int(round(v)) for v in vals] for z, vals in series.items()}
        payload["bins"] = CASE_BINS[key]
        payload["shapes"] = shapes[key] if shapes is not None else state_shapes(atlas(), CASE_STATES[key], min_step=0.03)
        dump(out / "cases" / f"{key}.json", payload)


# ---------------------------------------------------------------------------------------------
# The model and the trading test
# ---------------------------------------------------------------------------------------------

def quarterly(by_month: pd.DataFrame) -> pd.DataFrame:
    """Monthly errors rolled up to calendar quarters, each month weighted by its hours."""
    df = by_month.copy()
    month = pd.DatetimeIndex(df["month"])
    df["quarter"] = [f"{y} Q{q}" for y, q in zip(month.year, month.quarter)]
    cols = ["mae_da", "mae_model", "mae_median"]
    for c in cols:
        df[c] = df[c] * df["n"]
    out = df.groupby(["key", "quarter"], as_index=False, sort=True)[["n"] + cols].sum()
    for c in cols:
        out[c] = out[c] / out["n"]
    out["change"] = out["mae_model"] / out["mae_da"] - 1.0
    return out


def histogram(values, bins: int = 30) -> dict:
    """Counts on even steps that span every value."""
    values = np.asarray(values, dtype=float)
    count, edges = np.histogram(values, bins=bins)
    return {"edges": [float(e) for e in edges], "count": [int(c) for c in count]}


def model_payload(tables: dict, order: list[str], names: dict[str, str]) -> dict:
    scores = tables["scores"].merge(tables["verdicts"], on="key", how="left")
    scores["first"], scores["last"] = scores["first"].astype(str).str[:10], scores["last"].astype(str).str[:10]
    rows = {r["key"]: r for r in records(scores, FULL)}
    for key, row in rows.items():
        row["name"] = names.get(key.split("_")[0], key)
    quarters = quarterly(tables["by_month"])
    return {
        "markets": [rows[k] for k in order],
        "other": [rows[k] for k in sorted(rows) if k not in order],
        "events": records(tables["events"], FULL),
        "reliability": records(tables["reliability"], 6),
        "quarters": sorted(quarters["quarter"].unique()),
        "by_quarter": records(quarters[["key", "quarter", "n", "mae_da", "mae_model", "change"]], 6),
        "by_hour": records(tables["by_hour"], 4),
    }


def trading_payload(tables: dict, profit: float, bankroll: float) -> dict:
    daily = tables["daily"]
    per_market = {c[4:]: clean(daily[c]) for c in daily.columns if c.startswith("cum_")}
    payload = {
        "days": [str(d)[:10] for d in daily["local_date"]],
        "cum": clean(daily["cum"]),
        "trades": [int(v) for v in daily["trades"]],
        "band": {k: clean(daily[k]) for k in ("lo", "mid", "hi")},
        "by_market": per_market,
        "profit": float(profit),
        "bankroll": float(bankroll),
        "shuffles": histogram(tables["shuffles"]["profit"]),
        "markets": records(tables["markets"], FULL),
        "years": records(tables["years"], 2),
        "costs": records(tables["costs"], FULL),
        "flat": {
            "cum": clean(daily["flat_cum"]),
            "band": {k: clean(daily[f"flat_{k}"]) for k in ("lo", "mid", "hi")},
            "shuffles": histogram(tables["shuffles"]["flat"]),
            "markets": records(tables["flat"], FULL),
        },
    }
    if "run2" in tables:
        payload["bankroll_path"] = clean(bankroll + daily["cum"])
        payload["run2"] = {
            "cum": clean(daily["run2_cum"]),
            "bankroll": clean(daily["run2_bankroll"]),
            "band": {k: clean(daily[f"run2_{k}"]) for k in ("lo", "mid", "hi")},
            "shuffles": histogram(tables["shuffles"]["run2"]),
            "markets": records(tables["run2"], FULL),
        }
        if "run2_market" in tables["shuffles"]:
            payload["run2"]["shuffles_market"] = histogram(tables["shuffles"]["run2_market"])
    return payload


MODEL_TABLES = ("scores", "events", "reliability", "by_month", "by_hour", "verdicts")


def explore_payload(versus: pd.DataFrame, order: list[str], names: dict[str, str]) -> list[dict]:
    """One row per market: the headline and the exploratory model, each against the day-ahead price."""
    rows = {r["market"]: r for r in records(versus, FULL)}
    for key, row in rows.items():
        row["name"] = names.get(key, key)
    return [rows[k] for k in order if k in rows]


def model(out: Path) -> None:
    from . import extend
    from . import markets as mk
    from . import model as md
    from .results import fmt_usd

    names = {m.key: m.name for m in mk.MARKETS.values()}
    event_names = [
        {"key": key, "label": "Real-time above day-ahead" if level == 0 else
         f"More than {fmt_usd(abs(level), 0)} {'above' if kind == 'above' else 'below'}"}
        for key, (kind, level) in md.EVENTS.items()]
    for file, prefix, order in (("model.json", "t_model", mk.ORDER), ("main.json", "t_main_model", extend.MARKETS)):
        if not (config.DERIVED / f"{prefix}_scores.parquet").exists():
            continue
        tables = {name: store.read_table(f"{prefix}_{name}") for name in MODEL_TABLES}
        payload = model_payload(tables, order, names)
        payload["event_names"] = event_names
        dump(out / "model" / file, payload)
    if (config.DERIVED / "t_explore_versus.parquet").exists():
        scores = store.read_table("t_explore_scores")
        versus = store.read_table("t_explore_versus").merge(
            scores[["key", "dm_p"]].rename(columns={"key": "market", "dm_p": "dm_p_vs_da"}), on="market", how="left")
        dump(out / "model" / "explore.json", {"markets": explore_payload(versus, mk.ORDER, names)})


def trading(out: Path, res=None) -> None:
    from . import markets as mk
    from .results import Results

    res = res or Results.load()
    names = ["daily", "markets", "years", "shuffles", "costs", "flat"]
    if (config.DERIVED / "t_trading_run2.parquet").exists():
        names.append("run2")
    tables = {name: store.read_table(f"t_trading_{name}") for name in names}
    payload = trading_payload(tables, res.value("trading.total.profit"), res.value("trading.rules.bankroll"))
    if "run2" in payload:
        payload["run2"]["profit"] = res.value("trading.run2.total.profit")
        payload["run2"]["p95"] = res.value("trading.run2.shuffle.p95")
        payload["run2"]["p95_market"] = res.value("trading.run2.shuffle_market.p95")
    payload["names"] = {m.key: m.name for m in mk.MARKETS.values()}
    payload["p95"], payload["median"] = res.value("trading.shuffle.p95"), res.value("trading.shuffle.median")
    payload["flat"]["profit"], payload["flat"]["p95"] = res.value("trading.flat.profit"), res.value("trading.flat.shuffle_p95")
    payload["last_trade"] = res.value("trading.total.last_trade_day")
    payload["cost"] = res.value("trading.rules.cost")
    dump(out / "model" / "trading.json", payload)


def build(out: Path | None = None, log=print) -> None:
    out = Path(out or (config.SITE_SRC / "data"))
    for folder in ("nyiso", "markets", "cases", "model"):
        if (out / folder).exists():
            shutil.rmtree(out / folder)
    if (config.DERIVED / "t_model_scores.parquet").exists():
        model(out)
        log("site data: model")
    if (config.DERIVED / "t_trading_daily.parquet").exists():
        trading(out)
        log("site data: trading test")
    markets(out)
    log("site data: seven markets")
    if (config.DERIVED / "t_main_market.parquet").exists():
        markets_main(out)
        log("site data: four markets")
    cases(out)
    log("site data: case studies")
    home(out)
    log("site data: home")
    study(out)
    log("site data: study")
    index = explorer(out)
    dump(out / "nyiso" / "index.json", index)
    log(f"site data: explorer, {index['files']} files, {index['bytes'] / 1e6:.1f} MB")
