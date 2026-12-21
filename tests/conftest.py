from pathlib import Path

import pandas as pd
import pytest

FIXTURES = Path(__file__).parent / "fixtures" / "nyiso"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


def read_fixture(name: str) -> pd.DataFrame:
    return pd.read_csv(FIXTURES / name)


@pytest.fixture(scope="session")
def rt_fallback_raw():
    return read_fixture("20221106realtime_zone.csv")


@pytest.fixture(scope="session")
def rt_spring_raw():
    return read_fixture("20220313realtime_zone.csv")


@pytest.fixture(scope="session")
def rt_normal_raw():
    return read_fixture("20221101realtime_zone.csv")


@pytest.fixture(scope="session")
def da_fallback_raw():
    return read_fixture("20221106damlbmp_zone.csv")


@pytest.fixture(scope="session")
def da_spring_raw():
    return read_fixture("20220313damlbmp_zone.csv")
