"""What the project is made of: each data source with its terms of use, and the counts the home
page's "How it's built" section shows. The counts go into the registry like every other number."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import config
from .results import Results, fmt_int, fmt_num

TERMS_READ = "December 22, 2026"
TERMS_READ_AGAIN = "December 28, 2026"       # for the files the study of causes added


@dataclass(frozen=True)
class Source:
    name: str
    used_for: str       # what this project takes from it, and for which dates
    terms: str          # what its terms of use say about reuse, in a line
    link: str           # the page those terms are on
    gives: str = "rows"     # "rows" that the row count holds, other "data", "reports", or "nothing" when its own files are not read

    @property
    def read(self) -> bool:
        return self.gives != "nothing"


SOURCES = [
    Source("NYISO", "Its own price, load, load forecast and fuel mix files, for every date, and its line cost, outage, reserve price, flow and log files.",
           "Says nothing on reusing its data files. It grants no license and names no restriction on data.",
           "https://www.nyiso.com/legal-notice"),
    Source("ERCOT", "Its own settlement point price and load files, for every date. Its yearly files of system prices, price adders and reserve "
           "prices. Line costs, prices by dispatch run, wind and solar with their forecasts, and plants out: since 2021 from the archive behind its "
           "free account, and from its open page for the newest days.",
           "Public data may be used, reproduced and redistributed in compilations, charts and analyses. The archive's own terms, read on "
           "December 29, 2026, allow three downloads of a report in twelve months.",
           "https://www.ercot.com/help/terms"),
    Source("SPP", "Its own price files after June 22, 2025, repriced intervals, and hours EIA's copy lacks before then. Its line cost, reserve price, "
           "forecast, outage and flow files, and its market monitor's reports.",
           "Copying and distribution are allowed with a citation, for non-commercial use.",
           "https://www.spp.org/terms-conditions/"),
    Source("CAISO", "Its own price files after June 22, 2025, and hours EIA's copy lacks before then. Its line cost, reserve, demand, wind and solar, "
           "tie flow and plant outage files, its emergency notices, and its market monitor's reports.",
           "Material may be used if CAISO is credited and its notices are kept.",
           "https://www.caiso.com/privacy-terms-of-use"),
    Source("EIA", "PJM, MISO, SPP, CAISO and ISO-NE prices to June 22, 2025, and hourly demand, demand forecasts and power traded between grids.",
           "Public domain. It asks for a source line with a date.",
           "https://www.eia.gov/about/copyrights_reuse.php"),
    Source("Open-Meteo", "Temperature: ERA5 history and archived GFS forecasts.",
           "Data is under CC BY 4.0. The free service is for non-commercial use.",
           "https://open-meteo.com/en/licence", gives="data"),
    Source("Potomac Economics", "Facts from its reports as the market monitor of New York and of Texas, each with a link and a page. None is copied.",
           "No terms page was found. Its site carries a copyright line.",
           "https://www.potomaceconomics.com/", gives="reports"),
    Source("PJM", "Not read. PJM's prices come from EIA's copy and end June 22, 2025.",
           "Data Miner data may not be redistributed by non-members.",
           "https://www.pjm.com/-/media/DotCom/etools/edatafeed/data-license-agreement-edata-feed-data-miner-2.pdf", gives="nothing"),
    Source("MISO", "Not read. MISO's prices come from EIA's copy and end June 22, 2025.",
           "Bars reproducing, distributing or making derivative works of site content, and bars scripted access.",
           "https://www.misoenergy.org/meet-miso/legal-and-privacy/", gives="nothing"),
    Source("ISO-NE", "Not read. ISO-NE's prices come from EIA's copy and end June 22, 2025.",
           "Says duplication or non-personal use of its content may violate copyright. It grants no permission.",
           "https://www.iso-ne.com/legal-privacy", gives="nothing"),
]


def source_of(dataset: str) -> str:
    """The source a dataset of the store came from. EIA's copies of the operators' prices and its hourly demand
    carry its name, and every other dataset is an operator's own."""
    market, name = dataset.split("/")[:2]
    return "EIA" if name.startswith("eia") else {"nyiso": "NYISO", "ercot": "ERCOT", "spp": "SPP", "caiso": "CAISO"}[market]


def store_counts(manifest: Path | None = None) -> dict:
    """Rows, monthly files, datasets and sources in the Parquet store, from its manifest. The temperatures and the
    daily price files read since the archives end are kept outside that manifest and have never been in this count."""
    listed = json.loads(Path(manifest or config.LAKE / "manifest.json").read_text(encoding="utf-8"))
    entries = {name: e for name, e in listed.items() if "rows" in e}       # the rest are notes on source files
    datasets = {"/".join(name.split("/")[:2]) for name in entries}
    return {"rows": int(sum(e["rows"] for e in entries.values())), "partitions": len(entries), "datasets": len(datasets),
            "sources": {source_of(d) for d in datasets}}


def causes_counts(lake: Path | None = None) -> dict:
    """The same for the files the study of causes reads, from each Parquet file's own footer. Their manifest
    keeps checksums and no counts."""
    import pyarrow.parquet as pq

    from . import causes_data
    lake = Path(lake or config.LAKE)
    rows = files = 0
    found = set()
    for market, names in causes_data.STORED.items():
        for name in names:
            for f in sorted((lake / market / name).rglob("*.parquet")):
                rows, files = rows + pq.ParquetFile(f).metadata.num_rows, files + 1
                found.add((market, name.removesuffix("_day")))      # SPP's latest days are the same table, a file a day
    return {"rows": int(rows), "partitions": files, "datasets": len(found), "sources": {source_of("/".join(d)) for d in found}}


def amendments(text: str) -> dict:
    """Rows of the plan's amendment log, and how many were made before and after seeing results."""
    log = text[text.index("## Amendment log"):]
    rows = [line for line in log.splitlines() if re.match(r"\|\s*\d{4}-\d{2}-\d{2}\s*\|", line)]
    after = sum(row.rstrip().rstrip("|").split("|")[-1].strip().startswith("After") for row in rows)
    return {"total": len(rows), "after": int(after), "before": len(rows) - int(after)}


def count_tests(folder: Path | None = None) -> int:
    """How many tests pytest would run in a folder."""
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", str(folder or config.ROOT / "tests")],
                         capture_output=True, text=True, cwd=str(folder or config.ROOT))
    found = re.search(r"(\d+) tests? collected", out.stdout)
    if found:
        return int(found.group(1))
    per_file = re.findall(r"^\S+\.py: (\d+)$", out.stdout, flags=re.MULTILINE)     # what a quieter pytest prints
    if not per_file:
        raise RuntimeError(f"could not count the tests:\n{out.stdout[-2000:]}\n{out.stderr[-2000:]}")
    return sum(int(n) for n in per_file)


def register(res: Results, counts: dict | None = None, raw_files: int | None = None, tests: int | None = None,
             plan: dict | None = None) -> None:
    src = "ppf.facts.register"
    if counts is None:
        first, more = store_counts(), causes_counts()
        counts = {k: first[k] | more[k] if k == "sources" else first[k] + more[k] for k in first}
    if counts["sources"] != {s.name for s in SOURCES if s.gives == "rows"}:
        raise ValueError(f"the counted rows come from {sorted(counts['sources'])}, which is not what SOURCES says")
    raw_files = sum(1 for f in config.RAW.rglob("*") if f.is_file()) if raw_files is None else raw_files
    tests = count_tests() if tests is None else tests
    plan = plan or amendments((config.ROOT / "docs" / "plan.md").read_text(encoding="utf-8"))
    res.drop_prefix("build.")
    numbers = sum(1 for key in res.entries if not key.startswith("live."))
    res.add("build.rows", counts["rows"], fmt_int(counts["rows"]), src, "rows of source data parsed into the Parquet store, every dataset")
    res.add("build.rows_millions", counts["rows"] / 1e6, fmt_num(counts["rows"] / 1e6, 1), src, "the same in millions")
    res.add("build.partitions", counts["partitions"], fmt_int(counts["partitions"]), src, "monthly Parquet files in the store")
    res.add("build.datasets", counts["datasets"], fmt_int(counts["datasets"]), src, "datasets in the store")
    res.add("build.raw_files", raw_files, fmt_int(raw_files), src, "source files downloaded and kept with a checksum")
    res.add("build.sources", len(SOURCES), fmt_int(len(SOURCES)), src, "data sources whose terms of use were read")
    read = sum(s.read for s in SOURCES)
    res.add("build.sources_read", read, fmt_int(read), src, "of those, sources this project reads files from")
    data = sum(s.gives in ("rows", "data") for s in SOURCES)
    res.add("build.sources_data", data, fmt_int(data), src, "of those, sources of data. The rest give facts from reports")
    res.add("build.sources_rows", len(counts["sources"]), fmt_int(len(counts["sources"])), src, "sources whose rows are in the row count")
    res.add("build.tests", tests, fmt_int(tests), src, "automated tests in the suite")
    res.add("build.numbers", numbers, fmt_int(numbers), src, "study numbers in this registry, not counting the daily ones or these counts")
    res.add("build.amendments", plan["total"], fmt_int(plan["total"]), src, "entries in the plan's amendment log")
    res.add("build.amendments_after", plan["after"], fmt_int(plan["after"]), src, "of those, changes made after seeing a result")
    res.add("build.amendments_before", plan["before"], fmt_int(plan["before"]), src, "of those, changes made before the result they affect")
