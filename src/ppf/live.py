"""The live store and the daily update (docs/plan.md, Q11).

The store is the folder live/ in the repository. For each of the four markets that update it holds
hourly day-ahead and real-time prices and every stored forecast: one Parquet file per market for
the past, then one small CSV per market and operating day. Values are written exactly as they were
computed, so a price reads back the same from either kind of file.
"""
from __future__ import annotations

import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import config, extend, markets, model
from .ingest import daily

ROOT = config.ROOT / "live"
MARKETS = daily.MARKETS
KEYS = ["zone", "ts_utc"]
# What is kept of each forecast: the mean premium, its 5%, 50% and 95% quantiles, and the
# probability that real-time comes in above day-ahead. These are the columns the page reports.
FORECAST_COLUMNS = ["prem_mean", "prem_q05", "prem_q50", "prem_q95", "p_up"]
TABLES = {"prices": ["da", "rt"], "forecasts": FORECAST_COLUMNS + ["made_utc"]}
LOOK_BACK = 10          # days back that a day with a hole is asked for again
SETTLE_DAYS = 3         # a day older than this is stored with whatever hours the operator has
STATUS_DAYS = 14        # days of per-day notes kept in status.json


class UpdateFailed(Exception):
    """No market could be updated."""


def _root(root) -> Path:
    return Path(root) if root is not None else ROOT


def history_path(table: str, market: str, root=None) -> Path:
    return _root(root) / "history" / f"{market}_{table}.parquet"


def day_path(table: str, market: str, day: date, root=None) -> Path:
    return _root(root) / table / market / f"{day:%Y}" / f"{day:%Y-%m-%d}.csv"


def _tidy(table: str, frame: pd.DataFrame) -> pd.DataFrame:
    cols = KEYS + TABLES[table]
    out = frame.reindex(columns=cols).copy()
    out["zone"] = out["zone"].astype(str)
    out["ts_utc"] = pd.to_datetime(out["ts_utc"], utc=True).astype("datetime64[ns, UTC]")
    if "made_utc" in out.columns:
        out["made_utc"] = pd.to_datetime(out["made_utc"], utc=True).astype("datetime64[ns, UTC]")
    for col in cols:
        if col not in KEYS and col != "made_utc":
            out[col] = out[col].astype(float)
    return out.sort_values(KEYS, kind="stable").reset_index(drop=True)


def _empty(table: str) -> pd.DataFrame:
    return _tidy(table, pd.DataFrame(columns=KEYS + TABLES[table]))


def write_day(table: str, market: str, day: date, frame: pd.DataFrame, root=None) -> Path:
    path = day_path(table, market, day, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = _tidy(table, frame)
    for col in ("ts_utc", "made_utc"):
        if col in out.columns:
            out[col] = out[col].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    out.to_csv(path, index=False, lineterminator="\n")
    return path


def _read_day(path: Path) -> pd.DataFrame:
    """A day file, with every number read back to the last digit it was written with."""
    return pd.read_csv(path, float_precision="round_trip")


def day_files(table: str, market: str, root=None) -> list[Path]:
    return sorted((_root(root) / table / market).glob("*/*.csv"))


def read(table: str, market: str, root=None) -> pd.DataFrame:
    """Everything stored for one market. Where a day file and the history file both hold an hour,
    the day file is the one read."""
    parts = []
    history = history_path(table, market, root)
    if history.exists():
        parts.append(_tidy(table, pd.read_parquet(history)))
    for path in day_files(table, market, root):
        parts.append(_tidy(table, _read_day(path)))
    if not parts:
        return _empty(table)
    out = pd.concat(parts, ignore_index=True).drop_duplicates(KEYS, keep="last")
    return out.sort_values(KEYS, kind="stable").reset_index(drop=True)


def write_history(table: str, market: str, frame: pd.DataFrame, root=None) -> Path:
    path = history_path(table, market, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    _tidy(table, frame).to_parquet(path, compression="zstd", index=False)
    return path


def compact(table: str, market: str, through: date, root=None) -> int:
    """Fold every day file up to `through` into the history file. Returns how many were folded."""
    everything = read(table, market, root)
    old = [p for p in day_files(table, market, root) if date.fromisoformat(p.stem) <= through]
    if not old:
        return 0
    keep = [p for p in day_files(table, market, root) if p not in old]
    recent = pd.concat([_tidy(table, _read_day(p)) for p in keep], ignore_index=True) if keep else _empty(table)
    stays = everything.merge(recent[KEYS], on=KEYS, how="left", indicator=True)
    write_history(table, market, everything[(stays["_merge"] == "left_only").to_numpy()], root)
    for path in old:
        path.unlink()
    return len(old)


def local_days(market: str, ts_utc: pd.Series) -> pd.Series:
    """The operating day of each hour, as a midnight stamp with no zone."""
    return ts_utc.dt.tz_convert(markets.MARKETS[market].tz).dt.tz_localize(None).dt.normalize()


def today(market: str, now: pd.Timestamp) -> date:
    return now.tz_convert(markets.MARKETS[market].tz).date()


def complete_days(market: str, prices: pd.DataFrame, kind: str) -> set[date]:
    """Operating days with a price at every location in every hour."""
    have = prices[prices[kind].notna() & prices["zone"].isin(daily.LOCATIONS[market])]
    if have.empty:
        return set()
    counts = have.groupby(local_days(market, have["ts_utc"])).size()
    need = len(daily.LOCATIONS[market])
    return {d.date() for d, n in counts.items() if n == need * daily.expected_hours(market, d.date())}


def wanted_days(market: str, prices: pd.DataFrame, today_: date,
                since: date | None = None) -> tuple[list[date], list[date]]:
    """The operating days to ask the operator for: (day-ahead, real-time).

    Asked for: every day after the last complete one, and any day in the look-back window that has
    a hole. Day-ahead prices run through today, real-time through yesterday.
    """
    out = []
    for kind, last in (("da", today_), ("rt", today_ - timedelta(days=1))):
        full = complete_days(market, prices, kind)
        start = today_ - timedelta(days=LOOK_BACK)
        if since is not None:
            start = since
        elif full:
            start = min(start, max(full) + timedelta(days=1))
        days = []
        day = start
        while day <= last:
            if day not in full:
                days.append(day)
            day += timedelta(days=1)
        out.append(days)
    return out[0], out[1]


def stored_markets(root=None) -> set[str]:
    """Every market the store holds anything for."""
    base = _root(root)
    found = {p.name for table in TABLES for p in (base / table).glob("*") if p.is_dir()}
    found |= {p.name.rsplit("_", 1)[0] for p in (base / "history").glob("*_*.parquet")}
    return found | set(read_status(root))


def remove_market(market: str, root=None) -> None:
    """Take everything stored for a market out of the store."""
    base = _root(root)
    for folder in base.glob(f"*/{market}"):
        shutil.rmtree(folder, ignore_errors=True)
    for path in (base / "history").glob(f"{market}_*.parquet"):
        path.unlink()
    status = read_status(root)
    if status.pop(market, None) is not None:
        write_status(status, root)


def clear(table: str, market: str, root=None) -> None:
    """Take every stored row of one table out for one market: its day files and its history file."""
    shutil.rmtree(_root(root) / table / market, ignore_errors=True)
    history_path(table, market, root).unlink(missing_ok=True)


def status_path(root=None) -> Path:
    return _root(root) / "status.json"


def read_status(root=None) -> dict:
    path = status_path(root)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def write_status(status: dict, root=None) -> None:
    path = status_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for market in sorted(status):               # one line per day, so a daily change is a short diff
        entry = status[market]
        days = entry.get("days", {})
        rest = {k: v for k, v in entry.items() if k != "days"}
        noted = ",\n".join(f"   {json.dumps(day)}: {json.dumps(days[day], sort_keys=True)}" for day in sorted(days))
        head = "".join(f"  {json.dumps(k)}: {json.dumps(rest[k])},\n" for k in sorted(rest))
        lines.append(f" {json.dumps(market)}: {{\n{head}  \"days\": {{\n{noted}\n  }}\n }}")
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")


def _merge_day(market: str, prices: pd.DataFrame, day: date, got: dict) -> pd.DataFrame:
    """The stored rows of one operating day with the newly fetched prices laid over them."""
    start, end = daily.day_start(market, day), daily.day_start(market, day + timedelta(days=1))
    frame = prices[(prices["ts_utc"] >= start) & (prices["ts_utc"] < end)].set_index(KEYS)[["da", "rt"]]
    for kind, (rows, _) in got.items():
        new = rows.set_index(KEYS)["price"].astype(float)
        frame = frame.reindex(frame.index.union(new.index))
        frame.loc[new.index, kind] = new
    return frame.reset_index()


def update(root=None, files=None, now: pd.Timestamp | None = None, markets: list[str] | None = None,
           fetch=daily.fetch_days, log=print, since: date | None = None) -> dict:
    """One run of the daily update: fetch what is new for each market and store it.

    A market whose files cannot be read is skipped and keeps its last day. If that happens to
    every market the run fails.
    """
    now = now or pd.Timestamp.now(tz="UTC")
    wanted = markets or MARKETS
    failed = []
    for market in wanted:
        entry = read_status(root).get(market, {})
        notes = entry.setdefault("days", {})
        today_ = today(market, now)
        prices = read("prices", market, root)
        da_days, rt_days = wanted_days(market, prices, today_, since)
        got: dict[date, dict] = {}
        entry["error"] = None
        try:
            for kind, days in (("da", da_days), ("rt", rt_days)):
                for day, rows, version in fetch(market, kind, days, files, today_ - timedelta(days=SETTLE_DAYS)):
                    got.setdefault(day, {})[kind] = (rows, version)
        except Exception as exc:            # a day that is not posted yet never gets here
            entry["error"] = f"{type(exc).__name__}: {exc}"[:300]
            failed.append(market)
            log(f"  {market}: could not be read. {entry['error']}")
        for day in sorted(got):
            write_day("prices", market, day, _merge_day(market, prices, day, got[day]), root)
            note = notes.setdefault(day.isoformat(), {})
            note.update({kind: version for kind, (_, version) in got[day].items()})
        cutoff = (today_ - timedelta(days=STATUS_DAYS)).isoformat()
        entry["days"] = {d: n for d, n in notes.items() if d >= cutoff}
        entry["checked_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
        # Saved market by market, straight after its day files, so the two never disagree. The
        # file is read again first because another run may have written other markets meanwhile.
        write_status({**read_status(root), market: entry}, root)
        log(f"  {market}: asked for {len(da_days)} day-ahead and {len(rt_days)} real-time days, "
            f"stored {sum('da' in g for g in got.values())} and {sum('rt' in g for g in got.values())}")
    if failed and len(failed) == len(wanted):
        raise UpdateFailed("no market could be read: " + ", ".join(failed))
    return read_status(root)


# ---------------------------------------------------------------------------------------------
# Forecasts
# ---------------------------------------------------------------------------------------------

# The day after the four-market window ends: where the study's forecasts stop and these begin.
FIRST_DAY = {m: pd.Timestamp(extend.LAST_DAY) + pd.Timedelta(days=1) for m in MARKETS}
READY_HOURS = 23        # hours of real-time price the reference location needs for a day to count as in
MODELS = config.DATA / "models"


def hourly_table(market: str, prices: pd.DataFrame) -> pd.DataFrame:
    """Stored prices in the layout the feature code reads."""
    from . import clean
    out = prices[KEYS + ["da", "rt"]].sort_values(KEYS, kind="stable").reset_index(drop=True)
    parts = clean.local_parts(out["ts_utc"], markets.MARKETS[market].tz)
    out["local_date"], out["local_hour"] = parts["local_date"], parts["local_hour"]
    return out


def days_in(market: str, hourly: pd.DataFrame, col: str = "rt") -> set[pd.Timestamp]:
    """Operating days with enough hours of one price at the market's reference location."""
    ref = hourly[(hourly["zone"] == markets.MARKETS[market].reference) & hourly[col].notna()]
    counts = ref.groupby("local_date").size()
    return set(counts.index[counts >= READY_HOURS])


def forecast_days(market: str, hourly: pd.DataFrame, done: set, first: pd.Timestamp, today_: date) -> list[pd.Timestamp]:
    """Days to forecast now: from the first live day through today, not forecast before, and with
    the previous day's real-time prices in the store."""
    have_rt = days_in(market, hourly)
    days = pd.DatetimeIndex(sorted(set(hourly["local_date"])))
    return [d for d in days
            if first <= d <= pd.Timestamp(today_) and d not in done and d - pd.Timedelta(days=1) in have_rt]


def _model_mark(params: dict) -> str:
    import hashlib

    import lightgbm
    from . import features
    settings = {k: v for k, v in params.items() if k not in ("n_jobs", "verbose")}
    text = json.dumps([features.PRICE_FEATURES, settings, lightgbm.__version__, model.TRAIN_GAP_DAYS,
                       model.REFIT_MONTHS], sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:8]


def model_path(market: str, block: pd.Timestamp, params: dict, models_dir=None) -> Path:
    return Path(models_dir or MODELS) / f"{market}_{block:%Y-%m-%d}_{_model_mark(params)}.json.gz"


def forget_models(market: str, models_dir=None) -> int:
    """Remove a market's kept models, so the next forecast fits them again. Returns how many.

    A kept model is named by its settings and not by the prices it was fit on. After a store is
    rebuilt, one kept from before would be reused on prices it never saw.
    """
    kept = list(Path(models_dir or MODELS).glob(f"{market}_*.json.gz"))
    for path in kept:
        path.unlink()
    return len(kept)


def block_models(market: str, block: pd.Timestamp, X: pd.DataFrame, table: pd.DataFrame, params: dict,
                 models_dir=None, keep: bool = True, log=print) -> dict:
    """The models of one block: read back if this block was fit before, otherwise fit now on
    operating days up to two days before the block starts."""
    import gzip
    path = model_path(market, block, params, models_dir)
    if path.exists():
        return model.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
    train = np.asarray(pd.DatetimeIndex(table["local_date"]) <= block - pd.Timedelta(days=model.TRAIN_GAP_DAYS))
    log(f"    {market}: fitting the block that starts {block:%Y-%m-%d} on {int(train.sum()):,} rows")
    fitted = model.fit_models(X[train], table.loc[train, model.TARGETS], params)
    if keep:
        path.parent.mkdir(parents=True, exist_ok=True)
        for old in path.parent.glob(f"{market}_*.json.gz"):      # one block per market is ever needed again
            old.unlink()
        path.write_bytes(gzip.compress(model.dumps(fitted).encode("utf-8"), mtime=0))
    return fitted


def forecast(market: str, root=None, now: pd.Timestamp | None = None, first: pd.Timestamp | None = None,
             params: dict = model.PARAMS, models_dir=None, log=print) -> list[date]:
    """Make and store the forecast for every day that is ready and has none. Returns those days.

    The inputs are built by the same code as the study's, which refuses any value that was not
    public before the market's bidding deadline on the day before the operating day.
    """
    from . import features
    now = now or pd.Timestamp.now(tz="UTC")
    first = FIRST_DAY[market] if first is None else pd.Timestamp(first)
    prices = read("prices", market, root)
    if prices.empty:
        return []
    hourly = hourly_table(market, prices)
    stored = read("forecasts", market, root)
    done = set(local_days(market, stored["ts_utc"])) if len(stored) else set()
    todo = forecast_days(market, hourly, done, first, today(market, now))
    if not todo:
        return []
    table = model.add_targets(features.build(market, hourly)[0], hourly)
    X = model.design(table, features.PRICE_FEATURES)
    days = pd.DatetimeIndex(table["local_date"])
    current = model.block_start(pd.Timestamp(today(market, now)))
    made = []
    for block in sorted({model.block_start(d) for d in todo}):
        fitted = block_models(market, block, X, table, params, models_dir, keep=block == current, log=log)
        for day in [d for d in todo if model.block_start(d) == block]:
            rows = np.asarray(days == day)
            preds = model.predict(fitted, X[rows])
            frame = pd.concat([table.loc[rows, KEYS], preds], axis=1).assign(made_utc=now)
            write_day("forecasts", market, day.date(), frame, root)
            made.append(day.date())
    return made
