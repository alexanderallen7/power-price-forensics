"""Static figures for the README and docs/figures.

Everything is drawn from the same pre-aggregated JSON the site uses, so the
figures can be rebuilt without the raw data. Output is repeatable byte for
byte: fixed sizes, a font that ships with matplotlib, no timestamps in the file.
"""
from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib import patheffects  # noqa: E402
from matplotlib.colors import BoundaryNorm, ListedColormap  # noqa: E402
from matplotlib.ticker import FixedLocator, FuncFormatter, NullLocator  # noqa: E402

from . import config  # noqa: E402

DPI = 160
INK, INK2, GRID, AXIS = "#17212b", "#5a6570", "#e7e7e7", "#c2c2c2"
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
SEQ = ["#eaf2fd", "#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#1b64be", "#0f4a96"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

STYLE = {
    "font.family": "DejaVu Sans", "font.size": 9.5, "text.color": INK,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "axes.labelsize": 9, "axes.linewidth": 0.8,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 0.8,
    "xtick.color": INK2, "ytick.color": INK2, "xtick.labelsize": 9, "ytick.labelsize": 9,
    "xtick.major.size": 0, "ytick.major.size": 0, "xtick.major.pad": 5, "ytick.major.pad": 5,
    "figure.facecolor": "white", "savefig.facecolor": "white", "legend.frameon": False,
}

SRC_RT = "Source: NYISO real-time zonal prices (report P-24A), 2021 to 2025."
SRC_BOTH = "Source: NYISO day-ahead and hourly real-time zonal prices (reports P-2A and P-4A), 2021 to 2025."
SRC_DRIVERS = ("Source: NYISO prices, load and load forecast (reports P-4A, P-58C and P-7), 2021 to 2025. "
               "Temperature: ERA5 reanalysis via Open-Meteo.")

BIN_NAMES = {
    "load_bin": {"0-50": "Bottom half", "50-80": "50th to 80th", "80-95": "80th to 95th",
                 "95-99": "95th to 99th", "99-100": "Top 1%"},
    "temp_bin": {"<20": "Below 20°F", "20-40": "20 to 40°F", "40-75": "40 to 75°F",
                 "75-85": "75 to 85°F", ">=85": "85°F and up"},
    "hour_block": {"0-5": "12 to 6 a.m.", "6-9": "6 to 10 a.m.", "10-15": "10 a.m. to 4 p.m.",
                   "16-20": "4 to 9 p.m.", "21-23": "9 p.m. to 12 a.m."},
    "error_bin": {"<-3": "Over 3% below", "-3 to -1": "1 to 3% below", "-1 to 1": "Within 1%",
                  "1 to 3": "1 to 3% above", ">3": "Over 3% above"},
}
DRIVER_PANELS = [
    ("load_bin", "Load", "Zone load as a percentile of its own five years"),
    ("temp_bin", "Temperature", "At the zone's largest city"),
    ("hour_block", "Hour of day", "Eastern time"),
    ("error_bin", "Load against the forecast", "Statewide load compared with the day-ahead forecast"),
]


def usd(value: float, _pos=None) -> str:
    return f"-${abs(value):,.0f}" if value < 0 else f"${value:,.0f}"


def pct(value: float, _pos=None) -> str:
    return f"{value * 100:.0f}%"


def nice_step(raw: float) -> float:
    """Smallest round step at or above raw (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8 or 10 times a power of ten)."""
    if raw <= 0:
        return 1.0
    power = 10 ** math.floor(math.log10(raw))
    for mult in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if mult * power >= raw - 1e-12:
            return mult * power
    return 10 * power


def text_box(x: float, y: float, text: str, size: float, ha: str, va: str) -> tuple[float, float, float, float]:
    """Rough box of a label in inches (left, bottom, right, top). An estimate is enough to keep labels apart."""
    w, h = len(text) * 0.6 * size / 72, 1.25 * size / 72
    left = x - w / 2 if ha == "center" else (x if ha == "left" else x - w)
    bottom = y if va == "bottom" else y - h / 2
    return left, bottom, left + w, bottom + h


def overlaps(a, b, pad: float = 0.03) -> bool:
    return not (a[2] + pad < b[0] or b[2] + pad < a[0] or a[3] + pad < b[1] or b[3] + pad < a[1])


def place_labels(points: list[tuple[float, float, str]], size: float, x_range: tuple[float, float]) -> list[dict]:
    """Greedy label placement in inches, tallest point first. Tries above, right, left, then higher above."""
    order = sorted(range(len(points)), key=lambda i: -points[i][1])
    dots = [(x - 0.05, y - 0.05, x + 0.05, y + 0.05) for x, y, _ in points]
    placed, out = [], [None] * len(points)
    for i in order:
        x, y, text = points[i]
        options = [(x, y + 0.11, "center", "bottom"), (x + 0.1, y, "left", "center"),
                   (x - 0.1, y, "right", "center"), (x, y + 0.32, "center", "bottom")]
        pick = None
        for ox, oy, ha, va in options:
            box = text_box(ox, oy, text, size, ha, va)
            inside = box[0] >= x_range[0] and box[2] <= x_range[1]
            clear = all(not overlaps(box, b) for b in placed) and all(
                not overlaps(box, d, 0) for j, d in enumerate(dots) if j != i)
            if inside and clear:
                pick = (ox, oy, ha, va, box)
                break
        if pick is None:
            ox, oy, ha, va = options[0]
            pick = (ox, oy, ha, va, text_box(ox, oy, text, size, ha, va))
        placed.append(pick[4])
        out[i] = {"x": pick[0], "y": pick[1], "ha": pick[2], "va": pick[3], "text": text}
    return out


class Frame:
    """A figure with a title block on top, a source line at the bottom, and margins set in inches."""

    def __init__(self, spec: dict, width: float = 8.0, height: float = 4.7):
        self.w, self.h = width, height
        self.fig = plt.figure(figsize=(width, height), dpi=DPI)
        self.left = 0.2
        self.fig.text(self.left / width, 1 - 0.17 / height, spec["title"], fontsize=12.5, fontweight="bold", va="top")
        self.fig.text(self.left / width, 1 - 0.47 / height, spec["sub"], fontsize=9.5, color=INK2, va="top")
        self.fig.text(self.left / width, 0.13 / height, spec["source"], fontsize=7.5, color=INK2, va="bottom")

    def axes(self, left: float, right: float, top: float, bottom: float):
        """Axes inset from the figure edges by the given inches."""
        return self.fig.add_axes([left / self.w, bottom / self.h,
                                  (self.w - left - right) / self.w, (self.h - top - bottom) / self.h])

    def note(self, x: float, y: float, text: str, **kw):
        """Text at a position given in inches from the figure's left and bottom edges."""
        kw.setdefault("fontsize", 9)
        kw.setdefault("color", INK2)
        return self.fig.text(x / self.w, y / self.h, text, **kw)


def zone_names(zones: list[dict]) -> dict[str, str]:
    return {z["id"]: f"{z['label']} ({z['id']})" for z in zones}


def year_axis(ax, start: date, days: int) -> None:
    first = date(start.year + (0 if (start.month, start.day) == (1, 1) else 1), 1, 1)
    ticks, labels, d = [], [], first
    while (d - start).days <= days:
        ticks.append((d - start).days)
        labels.append(str(d.year))
        d = date(d.year + 1, 1, 1)
    ax.xaxis.set_major_locator(FixedLocator(ticks))
    ax.set_xticklabels(labels)
    ax.set_xlim(0, days)
    ax.xaxis.grid(False)


# The figures ------------------------------------------------------------------------------

def draw_hero(spec, home, study):
    f = Frame(spec, width=12.0, height=4.8)
    left, right, top, bottom = 0.8, 0.3, 1.0, 0.75
    ax = f.axes(left, right, top, bottom)
    trace = home["trace"]
    price = np.asarray(trace["max_price"], dtype=float)
    start = date.fromisoformat(trace["start"])
    days = len(price)
    step = nice_step(np.nanmax(price) / 4)
    y_max = step * math.ceil(np.nanmax(price) * 1.05 / step)
    ax.vlines(np.arange(days) + 0.5, 0, np.nan_to_num(price), color=INK, linewidth=0.7)
    ax.set_ylim(0, y_max)
    ax.yaxis.set_major_locator(FixedLocator(np.arange(0, y_max + 1, step)))
    ax.yaxis.set_major_formatter(FuncFormatter(usd))
    year_axis(ax, start, days)
    ax.set_xlim(0, days + 30)
    f.note(f.left, f.h - top + 0.12, "$/MWh")

    w_in, h_in = f.w - left - right, f.h - top - bottom
    points = []
    for lab in trace["labels"]:
        x = ((date.fromisoformat(lab["date"]) - start).days + 0.5) / (days + 30) * w_in + left
        y = lab["price"] / y_max * h_in + bottom
        points.append((x, y, f"{usd(lab['price'])}, {lab['zone']}"))
    halo = [patheffects.withStroke(linewidth=3, foreground="white")]
    for (x, y, _), lab in zip(points, place_labels(points, 9, (left, f.w - 0.05))):
        f.fig.add_artist(plt.Line2D([x / f.w], [y / f.h], marker="o", markersize=5.5, color=ORANGE,
                                    markeredgecolor="white", markeredgewidth=1, linestyle="none",
                                    transform=f.fig.transFigure))
        f.fig.text(lab["x"] / f.w, lab["y"] / f.h, lab["text"], fontsize=9, fontweight="bold",
                   ha=lab["ha"], va=lab["va"], path_effects=halo)
    return f.fig


def draw_zone_hours(spec, home, study):
    f = Frame(spec)
    names = zone_names(study["zones"])
    rows = sorted(study["spike_zone"], key=lambda r: r["hours_per_year"])
    ax = f.axes(1.75, 0.6, 0.85, 0.85)
    values = [r["hours_per_year"] for r in rows]
    ax.barh(range(len(rows)), values, height=0.62, color=BLUE)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([names[r["zone"]] for r in rows], color=INK)
    ax.yaxis.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xlim(0, max(values) * 1.02)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.set_xlabel("Spike hours per year (5-minute spike intervals divided by 12)")
    for i, v in enumerate(values):
        ax.text(v + max(values) * 0.012, i, f"{v:,.0f}", va="center", fontsize=9, color=INK)
    return f.fig


def draw_month_hour(spec, home, study):
    f = Frame(spec, height=5.05)
    grid = np.zeros((12, 24))
    for r in study["spike_month_hour"]:
        grid[r["local_month"] - 1, r["local_hour"]] = r["spikes"]
    step = nice_step(grid.max() / len(SEQ))
    bounds = np.arange(0, step * len(SEQ) + 1, step)
    ax = f.axes(0.75, 0.3, 1.42, 0.95)
    ax.pcolormesh(np.arange(25), np.arange(13), grid, cmap=ListedColormap(SEQ), norm=BoundaryNorm(bounds, len(SEQ)),
                  edgecolors="white", linewidth=1.6)
    ax.invert_yaxis()
    ax.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_yticks(np.arange(12) + 0.5)
    ax.set_yticklabels(MONTHS, color=INK)
    hours = [0, 3, 6, 9, 12, 15, 18, 21]
    ax.set_xticks([h + 0.5 for h in hours])
    ax.set_xticklabels(["12 a.m.", "3 a.m.", "6 a.m.", "9 a.m.", "12 p.m.", "3 p.m.", "6 p.m.", "9 p.m."])
    ax.set_xlabel("Hour of day, Eastern time")
    # stepped key above the plot
    key_y, x, cell = f.h - 0.93, f.left + 1.2, 0.46
    f.note(f.left, key_y, "Spike intervals", va="center")
    for i, color in enumerate(SEQ):
        f.fig.add_artist(plt.Rectangle(((x + i * cell) / f.w, (key_y - 0.07) / f.h), (cell - 0.02) / f.w, 0.14 / f.h,
                                       color=color, transform=f.fig.transFigure))
    for i, edge in enumerate(bounds):
        f.note(x + i * cell - 0.01, key_y - 0.13, f"{edge:,.0f}", va="top", ha="center", fontsize=7.5)
    return f.fig


def draw_type_by_zone(spec, home, study):
    f = Frame(spec)
    names = zone_names(study["zones"])
    order = [z["id"] for z in study["zones"]]
    rows = {r["zone"]: r for r in study["anatomy_zone"]}
    ax = f.axes(1.75, 0.3, 1.2, 0.85)
    parts = [("share_system", "System-wide", BLUE), ("share_congestion", "Local congestion", ORANGE),
             ("share_losses", "Losses-tipped", AQUA)]
    y = np.arange(len(order))[::-1]
    start = np.zeros(len(order))
    for key, _, color in parts:
        vals = np.array([rows[z][key] for z in order])
        ax.barh(y, vals, left=start, height=0.66, color=color, edgecolor="white", linewidth=1.4)
        for yi, s, v in zip(y, start, vals):
            if v >= 0.12:
                ax.text(s + v / 2, yi, pct(v), ha="center", va="center", color="white", fontsize=8.5, fontweight="bold")
        start += vals
    ax.set_yticks(y)
    ax.set_yticklabels([names[z] for z in order], color=INK)
    ax.set_xlim(0, 1)
    ax.set_ylim(-0.6, len(order) - 0.4)
    ax.xaxis.set_major_formatter(FuncFormatter(pct))
    ax.yaxis.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xlabel("Share of the zone's spike intervals")
    x, key_y = f.left, f.h - 0.97
    for _, label, color in parts:
        f.fig.add_artist(plt.Rectangle((x / f.w, (key_y - 0.07) / f.h), 0.14 / f.w, 0.14 / f.h, color=color,
                                       transform=f.fig.transFigure))
        f.note(x + 0.2, key_y, label, va="center", color=INK)
        x += 0.2 + len(label) * 0.6 * 9 / 72 + 0.3
    return f.fig


def draw_drivers(spec, home, study):
    f = Frame(spec, height=5.6)
    by_driver: dict[str, list[dict]] = {}
    for r in study["driver_rates"]:
        by_driver.setdefault(r["driver"], []).append(r)
    top_rate = max(r["rate"] for d, *_ in DRIVER_PANELS for r in by_driver[d])
    x_max = top_rate * 1.22
    col_w, row_h = (f.w - 0.2) / 2, (f.h - 0.85 - 0.55) / 2
    for i, (driver, title, sub) in enumerate(DRIVER_PANELS):
        col, row = i % 2, i // 2
        x0 = 0.2 + col * col_w
        y_top = f.h - 0.85 - row * row_h
        f.note(x0, y_top - 0.12, title, fontsize=10, fontweight="bold", color=INK, va="top")
        f.note(x0, y_top - 0.34, sub, fontsize=8.5, va="top")
        ax = f.fig.add_axes([(x0 + 1.35) / f.w, (y_top - row_h + 0.42) / f.h, (col_w - 1.35 - 0.3) / f.w,
                             (row_h - 0.42 - 0.62) / f.h])
        rows = by_driver[driver][::-1]
        vals = [r["rate"] for r in rows]
        ax.barh(range(len(rows)), vals, height=0.62, color=BLUE)
        ax.set_yticks(range(len(rows)))
        ax.set_yticklabels([BIN_NAMES[driver].get(r["bin"], r["bin"]) for r in rows], color=INK, fontsize=8.5)
        ax.set_xlim(0, x_max)
        ax.set_ylim(-0.6, len(rows) - 0.4)
        ax.xaxis.set_major_formatter(FuncFormatter(pct))
        ax.tick_params(axis="x", labelsize=8)
        ax.yaxis.grid(False)
        ax.spines["bottom"].set_visible(False)
        if row == 1:
            ax.set_xlabel("Share of zone-hours with a spike", fontsize=8.5)
        for j, v in enumerate(vals):
            ax.text(v + x_max * 0.015, j, f"{v * 100:.1f}%", va="center", fontsize=8.5, color=INK)
    return f.fig


def draw_da_vs_rt(spec, home, study):
    f = Frame(spec, height=5.0)
    da = np.asarray(study["da_vs_rt"]["da"], dtype=float)
    rt = np.asarray(study["da_vs_rt"]["rt"], dtype=float)
    keep = (da > 0) & (rt > 0)
    da, rt = da[keep], rt[keep]
    ax = f.axes(0.85, 2.3, 1.12, 0.95)
    lo_x, hi_x = rt.min() * 0.9, rt.max() * 1.15
    lo_y, hi_y = min(da.min() * 0.85, lo_x), max(da.max() * 1.15, hi_x)
    ax.plot([lo_y, hi_y], [lo_y, hi_y], color=INK, linewidth=1.1)
    ax.scatter(rt, da, s=7, color=BLUE, alpha=0.28, linewidths=0)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlim(lo_x, hi_x)
    ax.set_ylim(lo_y, hi_y)
    ticks = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000]
    for axis, lo, hi in ((ax.xaxis, lo_x, hi_x), (ax.yaxis, lo_y, hi_y)):
        axis.set_major_locator(FixedLocator([t for t in ticks if lo <= t <= hi]))
        axis.set_minor_locator(NullLocator())
        axis.set_major_formatter(FuncFormatter(usd))
    ax.set_xlabel("Real-time price in the spike hour, $/MWh (log scale)")
    f.note(f.left, f.h - 0.95, "Day-ahead price for the same hour, $/MWh (log scale)", va="center")
    x_note = f.w - 2.12
    f.note(x_note, f.h - 1.3, "On the line, day-ahead\nmatched real-time.", va="top", color=INK, linespacing=1.4)
    f.note(x_note, f.h - 1.95, "Below the line, real-time\ncame in higher than\nday-ahead expected.", va="top",
           linespacing=1.4)
    return f.fig


def draw_premium(spec, home, study):
    f = Frame(spec)
    cum = study["spread_cumulative"]
    start = date.fromisoformat(cum["start"])
    days = len(cum["all"])
    ax = f.axes(0.9, 1.45, 1.0, 0.75)
    series = [("outside_spikes", "All other hours", BLUE), ("all", "Every hour", INK), ("in_spikes", "Spike hours", ORANGE)]
    x = np.arange(days)
    for key, label, color in series:
        y = np.asarray(cum[key], dtype=float)
        ax.plot(x, y, color=color, linewidth=1.25)
        ax.plot([x[-1]], [y[-1]], marker="o", markersize=5, color=color, clip_on=False)
        ax.annotate(label, (x[-1], y[-1]), xytext=(8, 0), textcoords="offset points", va="center", fontsize=9,
                    color=INK, annotation_clip=False)
    ax.axhline(0, color=AXIS, linewidth=0.8)
    ax.yaxis.set_major_formatter(FuncFormatter(usd))
    ax.spines["bottom"].set_visible(False)
    year_axis(ax, start, days)
    f.note(f.left, f.h - 0.86, "$/MWh, added up day by day", va="center")
    return f.fig


FIGURES: dict[str, dict] = {
    "hero.png": {
        "title": "The highest 5-minute price in any New York zone, each day, 2021 to 2025",
        "sub": "Dollars per megawatt-hour. Selected peaks are labeled with the zone that set the price.",
        "source": SRC_RT, "draw": draw_hero,
    },
    "spike_hours_by_zone.png": {
        "title": "Long Island spikes most often, and the west of the state least",
        "sub": "Spike hours per year by zone, 2021 to 2025",
        "source": SRC_RT, "draw": draw_zone_hours,
    },
    "spikes_by_month_and_hour.png": {
        "title": "Spikes cluster in winter and on summer evenings",
        "sub": "Spike intervals by month and hour of day, all zones, 2021 to 2025",
        "source": SRC_RT, "draw": draw_month_hour,
    },
    "spike_type_by_zone.png": {
        "title": "Upstate spikes are statewide events and downstate spikes are often local",
        "sub": "Share of each zone's spike intervals, by type. Zones run west to east, then south.",
        "source": SRC_RT, "draw": draw_type_by_zone,
    },
    "spike_rate_by_condition.png": {
        "title": "How often a spike happens under different conditions",
        "sub": "Share of zone-hours with a spike. Each panel splits the same hours a different way.",
        "source": SRC_DRIVERS, "draw": draw_drivers,
    },
    "day_ahead_vs_real_time.png": {
        "title": "In spike hours the day-ahead price is usually well below real-time",
        "sub": "Each dot is one zone and hour in which the real-time price spiked",
        "source": SRC_BOTH, "draw": draw_da_vs_rt,
    },
    "premium_given_back.png": {
        "title": "A small premium in most hours, given back in the spikes",
        "sub": "Running total of the daily average gap, day-ahead minus real-time, all zones",
        "source": SRC_BOTH, "draw": draw_premium,
    },
}


def build(out: Path | None = None, data_dir: Path | None = None, log=print) -> list[Path]:
    """Draw every figure from the site's JSON. Returns the files written, in the order of FIGURES."""
    out = Path(out) if out else config.FIGURES
    data_dir = Path(data_dir) if data_dir else config.SITE_SRC / "data"
    home = json.loads((data_dir / "nyiso" / "home.json").read_text(encoding="utf-8"))
    study = json.loads((data_dir / "nyiso" / "study.json").read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    written = []
    with plt.rc_context(STYLE):
        for name, spec in FIGURES.items():
            fig = spec["draw"](spec, home, study)
            path = out / name
            fig.savefig(path, dpi=DPI, metadata={"Software": None})
            plt.close(fig)
            written.append(path)
            log(f"figures: {name}")
    return written
