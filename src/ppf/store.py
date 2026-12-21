"""The Parquet store: one file per market, dataset and source month, queried with DuckDB."""
from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from . import config


def partition_path(market: str, dataset: str, year: int, month: int, lake: Path | None = None) -> Path:
    lake = Path(lake or config.LAKE)
    return lake / market / dataset / f"year={year:04d}" / f"month={month:02d}" / "part.parquet"


def write_partition(market: str, dataset: str, year: int, month: int, df: pd.DataFrame,
                    lake: Path | None = None) -> Path:
    path = partition_path(market, dataset, year, month, lake)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pandas(df.reset_index(drop=True), preserve_index=False)
    pq.write_table(table, path, compression="zstd")
    return path


def glob(market: str, dataset: str, lake: Path | None = None) -> str:
    lake = Path(lake or config.LAKE)
    return (lake / market / dataset / "*" / "*" / "*.parquet").as_posix()


def connect() -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("SET TimeZone = 'UTC'")
    return con


def read(market: str, dataset: str, columns: str = "*", where: str | None = None,
         lake: Path | None = None) -> pd.DataFrame:
    """Read a dataset through DuckDB. `columns` and `where` are plain SQL fragments."""
    sql = f"SELECT {columns} FROM read_parquet('{glob(market, dataset, lake)}', hive_partitioning = false)"
    if where:
        sql += f" WHERE {where}"
    con = connect()
    try:
        df = con.execute(sql).fetch_arrow_table().to_pandas()
    finally:
        con.close()
    return _utc_ns(df)


def _utc_ns(df: pd.DataFrame) -> pd.DataFrame:
    """Time stamps come back from Parquet in microseconds. Keep one type everywhere."""
    for col in df.columns:
        if isinstance(df[col].dtype, pd.DatetimeTZDtype):
            df[col] = df[col].dt.tz_convert("UTC").astype("datetime64[ns, UTC]")
    return df


def write_table(name: str, df: pd.DataFrame, derived: Path | None = None) -> Path:
    """Write a derived analysis table as a single Parquet file."""
    derived = Path(derived or config.DERIVED)
    derived.mkdir(parents=True, exist_ok=True)
    path = derived / f"{name}.parquet"
    pq.write_table(pa.Table.from_pandas(df.reset_index(drop=True), preserve_index=False), path,
                   compression="zstd")
    return path


def read_table(name: str, derived: Path | None = None) -> pd.DataFrame:
    derived = Path(derived or config.DERIVED)
    return _utc_ns(pd.read_parquet(derived / f"{name}.parquet"))
