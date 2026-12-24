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

SRC_MODEL = "Source: NYISO, ERCOT and EIA price files, and this project's walk-forward forecasts."
SRC_MODEL_MAIN = ("Source: NYISO, ERCOT, SPP and CAISO price files, EIA's copy for SPP and CAISO through June 22, 2025, "
                  "and this project's walk-forward forecasts.")
MODEL_TITLE_MAIN = "Adding the model's forecast raised the error in all four markets"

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


def pct_tenths(value: float, _pos=None) -> str:
    """For axes whose ticks fall between whole percents."""
    return f"{value * 100:.1f}%"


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


# ---------------------------------------------------------------------------------------------
# Seven markets and the two storms
# ---------------------------------------------------------------------------------------------

ENDS = "PJM, MISO and ISO-NE data ends June 22, 2025."
SRC_MARKETS = "Source: NYISO and ERCOT price files, and EIA's wholesale market portal for the other five. " + ENDS
SRC_MAIN = ("Source: NYISO, ERCOT, SPP and CAISO price files, with EIA's Wholesale Electricity Market Portal for SPP and "
            "CAISO through June 22, 2025.")
SRC_URI = "Source: ERCOT settlement point prices and ERCOT's hourly load archive. Times are Central."
SRC_ELLIOTT = "Source: PJM prices as republished by EIA, and NYISO zonal prices. PJM data ends June 22, 2025."
GRAY = "#b8c0c8"
RATE_BINS = [2, 5, 10, 15, 20, 30]
RATE_COLORS = SEQ[1:] + ["#0e3d7e"]
PRICE_STEPS = ["#dbe9fb", "#9dc8f7", "#519ced", "#1b64be", "#0e3d7e", "#17212b"]
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def step_color(value, bins: list[float], colors: list[str]) -> str:
    """Color of the step a value falls in. A value on an edge belongs to the step above it."""
    return colors[int(np.searchsorted(bins, value, side="right"))]


def daily_means(hours: list[str], values: list) -> list[tuple[str, float]]:
    """Mean of the hourly values on each calendar day, in order. Missing hours are skipped."""
    days: dict[str, list[float]] = {}
    for stamp, value in zip(hours, values):
        days.setdefault(stamp[:10], [])
        if value is not None:
            days[stamp[:10]].append(float(value))
    return [(day, float(np.mean(vals))) for day, vals in days.items() if vals]


def day_label(iso_day: str) -> str:
    d = date.fromisoformat(iso_day)
    return f"{MONTHS[d.month - 1]} {d.day}"


def clock_label(stamp: str, clock: str) -> str:
    d = date.fromisoformat(stamp[:10])
    hour = int(stamp[11:13])
    return f"{DAYS[d.weekday()]}, {MONTHS[d.month - 1]} {d.day}, {hour % 12 or 12} {'a.m.' if hour < 12 else 'p.m.'} {clock}"


def midnight_ticks(ax, hours: list[str], every: int = 2) -> None:
    ticks = [i for i, h in enumerate(hours) if h.endswith("T00:00")]
    ax.set_xticks(ticks[::every])
    ax.set_xticklabels([day_label(hours[i][:10]) for i in ticks[::every]])
    ax.set_xlim(0, len(hours))
    ax.xaxis.grid(False)


def draw_markets(spec, data):
    f = Frame(spec, height=2.5 + 0.3 * len(data["market"]))
    name = {m["key"]: m["name"] for m in data["markets"]}
    rows = sorted(data["market"], key=lambda r: r["spike_rate"])
    order = [r["market"] for r in rows]
    values = [r["spike_rate"] for r in rows]
    ax = f.axes(0.85, 4.75, 1.38, 0.95)
    ax.barh(range(len(rows)), values, height=0.62, color=BLUE)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([name[k] for k in order], color=INK)
    ax.yaxis.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.set_xlim(0, max(values) * 1.02)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    for i, v in enumerate(values):
        ax.text(v + max(values) * 0.02, i, f"{v:.1f}", va="center", fontsize=9, color=INK)
    end = date.fromisoformat(data["window"]["end"])
    f.note(f.left, f.h - 0.98, f"All of {data['window']['start'][:4]} to {MONTHS[end.month - 1]} {end.year}", va="center", color=INK)

    years = data["years"]
    by = {(r["market"], r["year"]): r["spike_rate"] for r in data["market_year"]}
    grid = f.axes(3.75, 0.25, 1.38, 0.95)
    for i, key in enumerate(order):
        for j, year in enumerate(years):
            v = by.get((key, year))
            if v is None:
                continue
            step = int(np.searchsorted(RATE_BINS, v, side="right"))
            grid.add_patch(plt.Rectangle((j + 0.03, i - 0.42), 0.94, 0.84, color=RATE_COLORS[step], linewidth=0))
            grid.text(j + 0.5, i, f"{v:.1f}", ha="center", va="center", fontsize=9, color=INK if step < 4 else "white")
    grid.set_xlim(0, len(years))
    grid.set_ylim(-0.6, len(rows) - 0.4)
    grid.set_xticks([j + 0.5 for j in range(len(years))])
    grid.set_xticklabels([str(y) for y in years])
    grid.xaxis.tick_top()
    grid.set_yticks([])
    grid.grid(False)
    grid.spines["bottom"].set_visible(False)
    f.note(3.75, f.h - 0.98, "By year", va="center", color=INK)
    f.note(f.left, 0.45, f"Spike hours per 1,000 hours with a real-time price, average across each market's hubs and zones. "
                         f"{end.year} runs through {MONTHS[end.month - 1]} {end.day}.", fontsize=8.5)
    return f.fig


def draw_uri(spec, data):
    f = Frame(spec, height=5.3)
    m = data["markets"][0]
    hours, ref = m["hours"], m["reference"]
    x = np.arange(len(hours)) + 0.5
    rt = np.array([np.nan if v is None else v for v in m["rt"][ref]], dtype=float)
    da = np.array([np.nan if v is None else v for v in m["da"][ref]], dtype=float)
    top = f.axes(0.85, 0.3, 1.1, 2.35)
    top.step(np.arange(len(hours)), da, where="post", color=BLUE, linewidth=1.2, label="Day-ahead")
    top.plot(x, rt, color=INK, linewidth=1.5, label="Real-time")
    top.set_ylim(min(0, np.nanmin(rt)), nice_step(np.nanmax(rt) / 4) * 4)
    top.yaxis.set_major_formatter(FuncFormatter(usd))
    top.legend(loc="upper left", ncol=2, fontsize=9, handlelength=1.6, borderaxespad=0.2)
    midnight_ticks(top, hours)
    top.set_xticklabels([])
    label = next(loc["label"] for loc in m["locations"] if loc["key"] == ref)
    f.note(f.left, f.h - 0.92, f"{label} price, $/MWh, hourly", va="center")

    load = np.array([np.nan if v is None else v / 1000 for v in m["load"]], dtype=float)
    low = f.axes(0.85, 0.3, 3.35, 0.75)
    low.plot(x, load, color=INK, linewidth=1.5)
    low.set_ylim(math.floor(np.nanmin(load) / 10) * 10, math.ceil(np.nanmax(load) / 10) * 10)
    midnight_ticks(low, hours)
    f.note(f.left, f.h - 3.17, f"{m['name']} load served, thousand MW, hourly", va="center")
    return f.fig


def draw_elliott(spec, data):
    f = Frame(spec, height=4.6)
    panels = []
    for m in data["markets"]:
        ref = m["reference"]
        da, rt = daily_means(m["hours"], m["da"][ref]), daily_means(m["hours"], m["rt"][ref])
        label = next(loc["label"] for loc in m["locations"] if loc["key"] == ref)
        panels.append((m["name"], label, da, rt))
    peak = max(v for _, _, da, rt in panels for _, v in da + rt)
    top = nice_step(peak * 1.08 / 4) * 4
    gap = top * 0.07          # two labels closer than this would sit on top of each other
    width = (f.w - 0.85 - 0.3 - 0.55) / len(panels)
    for k, (name, label, da, rt) in enumerate(panels):
        left = 0.85 + k * (width + 0.55)
        ax = f.axes(left, f.w - left - width, 1.35, 0.95)
        pos = np.arange(len(rt))
        ax.bar(pos - 0.21, [v for _, v in da], width=0.38, color=GRAY)
        ax.bar(pos + 0.21, [v for _, v in rt], width=0.38, color=INK)
        for i, ((_, d), (_, r)) in enumerate(zip(da, rt)):
            yd, yr = d + top * 0.015, r + top * 0.015
            if abs(yd - yr) < gap:
                if d >= r:
                    yd = yr + gap
                else:
                    yr = yd + gap
            ax.text(i - 0.21, yd, usd(d), ha="center", va="bottom", fontsize=8, color=INK2)
            ax.text(i + 0.21, yr, usd(r), ha="center", va="bottom", fontsize=8, color=INK, fontweight="bold")
        ax.set_xticks(pos)
        ax.set_xticklabels([day_label(day) for day, _ in rt])
        ax.xaxis.grid(False)
        ax.set_ylim(0, top)
        ax.yaxis.set_major_formatter(FuncFormatter(usd))
        if k:
            ax.set_yticklabels([])
        f.note(left, f.h - 1.13, f"{name}, {label}", va="center", color=INK, fontweight="bold")
    for x, color, text in ((f.w - 2.35, GRAY, "Day-ahead"), (f.w - 1.2, INK, "Real-time")):
        f.fig.patches.append(plt.Rectangle((x / f.w, (f.h - 0.7) / f.h), 0.12 / f.w, 0.12 / f.h, color=color,
                                           transform=f.fig.transFigure))
        f.note(x + 0.18, f.h - 0.64, text, va="center", color=INK)
    f.note(f.left, 0.45, "Average price for each day, $/MWh. The day-ahead price for a day is set the morning before.", fontsize=8.5)
    return f.fig


def usd_cents(value: float, _pos=None) -> str:
    return f"-${abs(value):,.2f}" if value < 0 else f"${value:,.2f}"


def usd_short(value: float, _pos=None) -> str:
    size, sign = abs(value), "-" if value < 0 else ""
    if size >= 1e6:
        return f"{sign}${size / 1e6:g}M"
    if size >= 1e3:
        return f"{sign}${size / 1e3:g}k"
    return f"{sign}${size:,.0f}"


def pct_signed(value: float) -> str:
    return f"{value * 100:+.1f}%"


def interval_panel(ax, rows: list[tuple[float, float, float, bool]], names: list[str] | None, label, tick) -> None:
    """One row per market: a value, its interval and a zero line. Filled dots differ from zero."""
    for i, (value, low, high, passed) in enumerate(rows):
        color = BLUE if passed else INK2
        ax.plot([low, high], [i, i], color=color, linewidth=1.8, solid_capstyle="butt", zorder=2)
        ax.plot([value], [i], marker="o", markersize=7.5, markerfacecolor=BLUE if passed else "white",
                markeredgecolor="white" if passed else INK2, markeredgewidth=1.6, zorder=3)
    low, high = min(0.0, min(r[1] for r in rows)), max(0.0, max(r[2] for r in rows))
    pad = (high - low) * 0.06
    ax.set_xlim(low - pad, high + pad * 4.5)
    for i, (value, _, top, _) in enumerate(rows):
        ax.text(max(top, 0.0) + pad * 0.7, i, label(value), va="center", fontsize=9, color=INK)
    ax.axvline(0, color=INK, linewidth=0.9, zorder=1)
    ax.set_ylim(-0.6, len(rows) - 0.4)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels(names if names else [""] * len(rows), color=INK)
    ax.yaxis.grid(False)
    ax.spines["bottom"].set_visible(False)
    ax.xaxis.set_major_formatter(FuncFormatter(tick))
    ax.xaxis.set_major_locator(plt.MaxNLocator(5))


def draw_model(spec, data):
    f = Frame(spec, height=2.4 + 0.3 * len(data["markets"]))
    rows = sorted(data["markets"], key=lambda r: r["dm_mean"])
    up = {e["key"]: e for e in data["events"] if e["event"] == "up"}
    names = [r["name"] for r in rows]
    error = [(r["dm_mean"], r["dm_mean"] - 1.96 * r["dm_se"], r["dm_mean"] + 1.96 * r["dm_se"],
              bool(r.get("rule1") or r.get("worse"))) for r in rows]
    skill = [(up[r["key"]]["bss"], up[r["key"]]["lo"], up[r["key"]]["hi"], up[r["key"]]["lo"] > 0 or up[r["key"]]["hi"] < 0) for r in rows]
    interval_panel(f.axes(0.85, 4.3, 1.38, 1.05), error, names, lambda v: usd_cents(v), usd_cents)
    interval_panel(f.axes(4.3, 0.3, 1.38, 1.05), skill, None, pct_signed, pct_tenths)
    f.note(0.85, f.h - 0.98, "Error removed by adding the model", va="center", color=INK)
    f.note(4.3, f.h - 0.98, "Skill at calling real-time above day-ahead", va="center", color=INK)
    f.note(0.85, 0.72, "$/MWh. Left of zero, the model added error.", fontsize=8.5)
    f.note(4.3, 0.72, "Brier skill against the trailing-year rate. Below zero is worse.", fontsize=8.5)
    f.note(f.left, 0.42, "Lines are 95% intervals. A filled dot differs from zero. A hollow one cannot be told apart from it.", fontsize=8.5)
    return f.fig


def draw_trading(spec, data):
    """The bankroll of the planned run and of the second run, on one axis."""
    f = Frame(spec, height=4.8)
    ax = f.axes(0.8, 1.75, 1.05, 1.2)
    days = [date.fromisoformat(d) for d in data["days"]]
    x = np.arange(len(days))
    start = float(data["bankroll"])
    runs = [("Planned rule", np.asarray(data["bankroll_path"], dtype=float), BLUE),
            ("Second run", np.asarray(data["run2"]["bankroll"], dtype=float), ORANGE)]
    ax.axhline(0, color=INK, linewidth=0.9, zorder=2)
    ax.axhline(start, color=INK2, linewidth=1.0, linestyle=(0, (4, 3)), zorder=2)
    for _, values, color in runs:
        ax.plot(x, values, color=color, linewidth=1.8, zorder=3, solid_joinstyle="round")
        ax.plot([x[-1]], [values[-1]], marker="o", markersize=6.5, markerfacecolor=color, markeredgecolor="white", markeredgewidth=1.4, zorder=4)
    year_axis(ax, days[0], len(days) - 1)
    ax.yaxis.set_major_formatter(FuncFormatter(usd_short))
    ax.spines["bottom"].set_visible(False)
    low, high = ax.get_ylim()
    gap = (high - low) * 0.13
    labels = [(values[-1], f"{name}\n{usd(values[-1])}", INK) for name, values, _ in runs]
    labels.append((start, f"Both start with\n{usd(start)}", INK2))
    placed = []
    for value, text, color in sorted(labels, key=lambda item: item[0]):
        y = value if not placed else max(value, placed[-1] + gap)
        placed.append(y)
        ax.annotate(text, xy=(x[-1], value), xytext=(x[-1] + len(x) * 0.025, y), fontsize=8.5, color=color, va="center",
                    annotation_clip=False)
    f.note(f.left, f.h - 0.82, "Bankroll after costs. Blue is the rule fixed in advance. Orange is the second run, added after seeing that result.",
           va="center", fontsize=8.5)
    f.note(f.left, 0.82, "The second run puts 1% of its bankroll at risk each day and stops at zero.", fontsize=8.5)
    f.note(f.left, 0.62, "One day made most of its gain, and its average day cannot be told apart from zero.", fontsize=8.5)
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
    "markets_spike_rate.png": {
        "title": "Texas prices spike most often, and California's least",
        "sub": "One spike rule applied to hourly real-time prices in four U.S. markets, January 2021 to November 2026",
        "source": SRC_MAIN, "draw": draw_markets, "data": "markets/main.json",
    },
    "markets_spike_rate_seven.png": {
        "title": "With all seven markets, Texas still leads and the Midwest spikes least",
        "sub": "The same rule in seven U.S. markets, January 2021 to June 22, 2025",
        "source": SRC_MARKETS, "draw": draw_markets, "data": "markets/markets.json",
    },
    "uri_price_and_load.png": {
        "title": "Winter Storm Uri: Texas prices sat at the cap for days while load was cut",
        "sub": "ERCOT, February 10 to 20, 2021",
        "source": SRC_URI, "draw": draw_uri, "data": "cases/uri.json",
    },
    "elliott_day_ahead_by_day.png": {
        "title": "Winter Storm Elliott: the day-ahead price ran a day behind",
        "sub": "PJM and New York, December 22 to 26, 2022",
        "source": SRC_ELLIOTT, "draw": draw_elliott, "data": "cases/elliott.json",
    },
    "model_vs_day_ahead.png": {
        "title": MODEL_TITLE_MAIN,
        "sub": "Walk-forward forecasts of the gap between real-time and day-ahead prices, January 2022 to November 2026",
        "source": SRC_MODEL_MAIN, "draw": draw_model, "data": "model/main.json",
    },
    "model_vs_day_ahead_seven.png": {
        "title": "Adding the model's forecast raised the error in all seven markets",
        "sub": "The preregistered test: the same forecasts, January 2022 to June 22, 2025 (December 2025 for NYISO and ERCOT)",
        "source": SRC_MODEL + " " + ENDS, "draw": draw_model, "data": "model/model.json",
    },
    "paper_trading.png": {
        "title": "Trading on the forecast lost money, as the model's scores predicted",
        "sub": "Two paper trading runs on the same forecasts in seven markets, January 2022 to December 2025",
        "source": SRC_MODEL + " " + ENDS, "draw": draw_trading, "data": "model/trading.json",
    },
}
REPLAY = "uri_replay.gif"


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
            if "data" in spec:
                fig = spec["draw"](spec, json.loads((data_dir / spec["data"]).read_text(encoding="utf-8")))
            else:
                fig = spec["draw"](spec, home, study)
            path = out / name
            fig.savefig(path, dpi=DPI, metadata={"Software": None})
            plt.close(fig)
            written.append(path)
            log(f"figures: {name}")
    return written


PREVIEW = {
    "title": "Power Price Forensics",
    "line": "Where U.S. wholesale electricity prices spike, and how well the day-ahead market sees it coming.",
    "chart": "Highest 5-minute price in any New York zone on each day, 2021 to 2025, in dollars per megawatt-hour",
    "labels": 4,
}
ICON_PATH = [(4, 22), (11, 22), (14, 8), (17.5, 25), (20, 18), (21.5, 22), (28, 22)]      # the mark in favicon.svg, on a 32-unit square
ICONS = {"favicon.png": 48, "apple-touch-icon.png": 180}


def build_preview(out: Path | None = None, data_dir: Path | None = None, log=print) -> Path:
    """The image a chat app or a social site shows next to a link: the title, one line and the
    hero chart, at the 1200 by 630 pixels those previews use."""
    out = Path(out) if out else config.SITE_SRC / "assets"
    data_dir = Path(data_dir) if data_dir else config.SITE_SRC / "data"
    trace = json.loads((data_dir / "nyiso" / "home.json").read_text(encoding="utf-8"))["trace"]
    price = np.asarray(trace["max_price"], dtype=float)
    start, days = date.fromisoformat(trace["start"]), len(price)
    w, h, dpi = 12.0, 6.3, 100
    left, right, top, bottom = 0.95, 0.45, 2.55, 0.6
    with plt.rc_context({**STYLE, "font.size": 13, "xtick.labelsize": 13, "ytick.labelsize": 13}):
        fig = plt.figure(figsize=(w, h), dpi=dpi)
        fig.text(0.45 / w, 1 - 0.42 / h, PREVIEW["title"], fontsize=34, fontweight="bold", va="top")
        fig.text(0.45 / w, 1 - 1.18 / h, PREVIEW["line"], fontsize=15.5, color=INK, va="top")
        fig.text(0.45 / w, 1 - 1.95 / h, PREVIEW["chart"], fontsize=11.5, color=INK2, va="top")
        ax = fig.add_axes([left / w, bottom / h, (w - left - right) / w, (h - top - bottom) / h])
        step = nice_step(np.nanmax(price) / 3)
        y_max = step * math.ceil(np.nanmax(price) * 1.08 / step)
        ax.vlines(np.arange(days) + 0.5, 0, np.nan_to_num(price), color=INK, linewidth=0.9)
        ax.set_ylim(0, y_max)
        ax.yaxis.set_major_locator(FixedLocator(np.arange(0, y_max + 1, step)))
        ax.yaxis.set_major_formatter(FuncFormatter(usd))
        year_axis(ax, start, days)
        ax.set_xlim(0, days + 30)
        w_in, h_in = w - left - right, h - top - bottom
        top_labels = sorted(trace["labels"], key=lambda lab: -lab["price"])[:PREVIEW["labels"]]
        points = [(((date.fromisoformat(lab["date"]) - start).days + 0.5) / (days + 30) * w_in + left,
                   lab["price"] / y_max * h_in + bottom, f"{usd(lab['price'])}, {lab['zone']}") for lab in top_labels]
        halo = [patheffects.withStroke(linewidth=3.5, foreground="white")]
        for (x, y, _), lab in zip(points, place_labels(points, 12, (left, w - 0.05))):
            fig.add_artist(plt.Line2D([x / w], [y / h], marker="o", markersize=7, color=ORANGE, markeredgecolor="white",
                                      markeredgewidth=1.2, linestyle="none", transform=fig.transFigure))
            fig.text(lab["x"] / w, lab["y"] / h, lab["text"], fontsize=12, fontweight="bold", ha=lab["ha"], va=lab["va"],
                     path_effects=halo)
        out.mkdir(parents=True, exist_ok=True)
        path = out / "preview.png"
        fig.savefig(path, dpi=dpi, metadata={"Software": None}, pil_kwargs={"optimize": True})
        plt.close(fig)
    log("figures: preview.png")
    return path


def build_icons(out: Path | None = None, log=print) -> list[Path]:
    """The site's icon as PNGs, for browsers that do not take the SVG one."""
    from PIL import Image, ImageDraw
    out = Path(out) if out else config.SITE_SRC / "assets"
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for name, size in ICONS.items():
        big = size * 8                                   # drawn large and scaled down, for smooth edges
        k = big / 32
        image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle([0, 0, big - 1, big - 1], radius=round(6 * k), fill=INK)
        points = [(x * k, y * k) for x, y in ICON_PATH]
        draw.line(points, fill="white", width=round(2.4 * k), joint="curve")
        r = 1.2 * k
        for x, y in (points[0], points[-1]):
            draw.ellipse([x - r, y - r, x + r, y + r], fill="white")
        path = out / name
        image.resize((size, size), Image.LANCZOS).save(path, format="PNG", optimize=True)
        written.append(path)
        log(f"figures: {name}")
    return written


def build_replay(out: Path | None = None, data_dir: Path | None = None, log=print, step: int = 2) -> Path:
    """An animated replay of Winter Storm Uri: the map, the reference price and load, one frame per `step` hours."""
    from PIL import Image

    out = Path(out) if out else config.FIGURES
    data_dir = Path(data_dir) if data_dir else config.SITE_SRC / "data"
    case = json.loads((data_dir / "cases" / "uri.json").read_text(encoding="utf-8"))
    m = case["markets"][0]
    hours, ref, bins = m["hours"], m["reference"], case["bins"]
    n = len(hours)
    width, height = 7.6, 4.3
    images = []
    with plt.rc_context(STYLE):
        fig = plt.figure(figsize=(width, height), dpi=100)
        fig.text(0.026, 0.955, f"{case['title']} in {m['name']}", fontsize=12.5, fontweight="bold", va="top")
        stamp = fig.text(0.026, 0.885, "", fontsize=11, va="top", color=INK)
        fig.text(0.026, 0.03, "Source: ERCOT settlement point prices and hourly load archive.", fontsize=7.5, color=INK2)

        # the map: longitude squeezed by the cosine of the middle latitude, which is close enough at this size
        lats = [loc["lat"] for loc in m["locations"]]
        lons = [loc["lon"] for loc in m["locations"]]
        squeeze = math.cos(math.radians((min(lats) + max(lats)) / 2))
        chart = fig.add_axes([0.02, 0.2, 0.46, 0.6])
        for shape in case["shapes"]:
            for poly in shape["geometry"]["coordinates"]:
                ring = np.asarray(poly[0], dtype=float)
                chart.fill(ring[:, 0] * squeeze, ring[:, 1], facecolor="#f3f5f7", edgecolor="#cfd5db", linewidth=0.8)
        pad = 1.6
        chart.set_xlim((min(lons) - pad) * squeeze, (max(lons) + pad) * squeeze)
        chart.set_ylim(min(lats) - pad, max(lats) + pad)
        chart.set_aspect("equal")
        chart.axis("off")
        dots = chart.scatter([lon * squeeze for lon in lons], lats, s=95, c=[PRICE_STEPS[0]] * len(lats),
                             edgecolors="white", linewidths=1.2, zorder=3)

        # the key: six steps with the edges written between them
        key = fig.add_axes([0.035, 0.115, 0.42, 0.035])
        for i, color in enumerate(PRICE_STEPS):
            key.add_patch(plt.Rectangle((i, 0), 1, 1, color=color, linewidth=0))
        key.set_xlim(0, len(PRICE_STEPS))
        key.set_ylim(0, 1)
        key.set_yticks([])
        key.set_xticks(range(1, len(PRICE_STEPS)))
        key.set_xticklabels([usd(b) for b in bins], fontsize=8)
        key.grid(False)
        for side in key.spines.values():
            side.set_visible(False)
        fig.text(0.035, 0.165, "Real-time price, $/MWh", fontsize=8.5, color=INK2)

        x = np.arange(n) + 0.5
        rt = np.array([np.nan if v is None else v for v in m["rt"][ref]], dtype=float)
        da = np.array([np.nan if v is None else v for v in m["da"][ref]], dtype=float)
        load = np.array([np.nan if v is None else v / 1000 for v in m["load"]], dtype=float)
        label = next(loc["label"] for loc in m["locations"] if loc["key"] == ref)
        price = fig.add_axes([0.585, 0.5, 0.39, 0.3])
        price.step(np.arange(n), da, where="post", color=BLUE, linewidth=1.1)
        price.plot(x, rt, color=INK, linewidth=1.4)
        price.set_ylim(min(0, np.nanmin(rt)), nice_step(np.nanmax(rt) / 4) * 4)
        price.yaxis.set_major_formatter(FuncFormatter(usd))
        midnight_ticks(price, hours, every=3)
        price.set_xticklabels([])
        fig.text(0.585, 0.835, f"{label}, $/MWh", fontsize=8.5, color=INK2)
        fig.text(0.975, 0.835, "real-time", fontsize=8.5, color=INK, ha="right")
        fig.text(0.865, 0.835, "day-ahead", fontsize=8.5, color=BLUE, ha="right")
        demand = fig.add_axes([0.585, 0.13, 0.39, 0.24])
        demand.plot(x, load, color=INK, linewidth=1.4)
        demand.set_ylim(math.floor(np.nanmin(load) / 10) * 10, math.ceil(np.nanmax(load) / 10) * 10)
        midnight_ticks(demand, hours, every=3)
        fig.text(0.585, 0.4, f"{m['name']} load served, thousand MW", fontsize=8.5, color=INK2)
        cursors = [ax.axvline(0, color=ORANGE, linewidth=1.4) for ax in (price, demand)]

        for i in range(0, n, step):
            stamp.set_text(clock_label(hours[i], m["clock"]))
            dots.set_facecolors([PRICE_STEPS[0] if m["rt"][loc["key"]][i] is None
                                 else step_color(m["rt"][loc["key"]][i], bins, PRICE_STEPS) for loc in m["locations"]])
            for cursor in cursors:
                cursor.set_xdata([i + 0.5, i + 0.5])
            fig.canvas.draw()
            images.append(Image.fromarray(np.asarray(fig.canvas.buffer_rgba())).convert("RGB"))
        plt.close(fig)

    # One palette for every frame, taken from three frames side by side, so colors do not shimmer.
    picks = [images[0], images[len(images) // 2], images[-1]]
    sheet = Image.new("RGB", (picks[0].width * len(picks), picks[0].height))
    for k, im in enumerate(picks):
        sheet.paste(im, (k * im.width, 0))
    palette = sheet.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    # Median cut averages the page white with the pale grays next to it. Put the lightest entry back to white.
    colors = palette.getpalette()[:64 * 3]
    lightest = max(range(64), key=lambda k: sum(colors[3 * k:3 * k + 3]))
    colors[3 * lightest:3 * lightest + 3] = [255, 255, 255]
    table = np.asarray(colors, dtype=np.int32).reshape(-1, 3)

    def to_palette(image):
        """Exact nearest palette color for every pixel. Pillow's own mapping is approximate near white."""
        pixels = np.asarray(image, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        packed, where = np.unique((pixels[:, 0] << 16) | (pixels[:, 1] << 8) | pixels[:, 2], return_inverse=True)
        seen = np.stack([packed >> 16, (packed >> 8) & 255, packed & 255], axis=1)
        nearest = ((seen[:, None, :] - table[None, :, :]) ** 2).sum(axis=2).argmin(axis=1)
        frame = Image.fromarray(nearest.astype(np.uint8)[where.reshape(-1)].reshape(image.height, image.width), mode="P")
        frame.putpalette(colors)
        return frame

    frames = [to_palette(im) for im in images]
    out.mkdir(parents=True, exist_ok=True)
    path = out / REPLAY
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=[110] * (len(frames) - 1) + [1800], loop=0,
                   optimize=False)
    log(f"figures: {REPLAY}, {len(frames)} frames")
    return path
