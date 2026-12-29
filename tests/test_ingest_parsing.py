"""Parsing of saved API responses (no network)."""

from __future__ import annotations

import traceback
from datetime import date
from pathlib import Path

import httpx
import pandas as pd
import pytest
from pydantic import SecretStr

from cropcast.config import DEFAULT_SOURCES
from cropcast.ingest import agmarknet
from cropcast.ingest.agmarknet import (
    STANDARD_COLUMNS,
    parse_datagov,
    parse_portal_daily,
    parse_portal_month,
)
from cropcast.ingest.mappings import normalize
from cropcast.ingest.weather import parse_openmeteo
from cropcast.validate.schemas import validate
from tests.conftest import load_fixture


def test_parse_datagov_sample() -> None:
    payload = load_fixture("agmarknet_sample.json")
    df = parse_datagov(payload["records"])
    assert list(df.columns) == STANDARD_COLUMNS
    assert set(df["state"]) == {"Kerala"}  # Tamil Nadu row filtered at ingest
    assert len(df) == 5
    assert set(df["date"]) == {date(2026, 10, 3)}  # dd/mm/yyyy parsed
    assert df["modal_price"].dtype == float
    assert set(df["source"]) == {"agmarknet"}
    rubber = df.loc[df["commodity"] == "Rubber"].iloc[0]
    assert (rubber["min_price"], rubber["max_price"], rubber["modal_price"]) == (
        18200,
        18500,
        18400,
    )


def test_parse_datagov_handles_x0020_keys() -> None:
    rec = {
        "State": "Kerala",
        "District": "Kottayam",
        "Market": "Kottayam",
        "Commodity": "Rubber",
        "Variety": "RSS-4",
        "Arrival_Date": "02/10/2026",
        "Min_x0020_Price": "18000",
        "Max_x0020_Price": "18300",
        "Modal_x0020_Price": "18100",
    }
    df = parse_datagov([rec])
    assert df.loc[0, "date"] == date(2026, 10, 2)
    assert df.loc[0, "modal_price"] == 18100.0


def test_parse_portal_daily_sample() -> None:
    payload = load_fixture("agmarknet_v2_daily_sample.json")
    df = parse_portal_daily(payload, date(2026, 10, 1))
    assert list(df.columns) == STANDARD_COLUMNS
    assert set(df["date"]) == {date(2026, 10, 1)}
    # Coriander is priced per bundle -> skipped, never mixed into Rs./quintal data.
    assert "Coriander(Leaves)" not in set(df["commodity"])
    assert {"Banana", "Rubber", "Black pepper", "Tapioca", "Onion"} <= set(df["commodity"])
    assert set(df["source"]) == {"agmarknet_v2"}


def test_portal_daily_end_to_end_normalize_validate() -> None:
    payload = load_fixture("agmarknet_v2_daily_sample.json")
    raw = parse_portal_daily(payload, date(2026, 10, 1))
    prices = normalize(raw)
    assert set(prices["commodity"]) == {"banana", "rubber", "pepper", "coconut", "tapioca"}
    assert prices["district"].notna().all()
    good, rejected = validate(prices, today=date(2026, 10, 4))
    assert len(good) + len(rejected) == len(prices)
    assert len(good) > 0


def test_parse_portal_month_sample() -> None:
    payload = load_fixture("agmarknet_v2_month_sample.json")
    df = parse_portal_month(payload, "Banana")
    assert list(df.columns) == STANDARD_COLUMNS
    assert df["date"].notna().all()
    assert min(df["date"]) >= date(2018, 1, 1) and max(df["date"]) <= date(2018, 1, 31)
    assert set(df["commodity"]) == {"Banana"}
    assert (df["modal_price"] > 0).all()


def test_parse_openmeteo_multi_location() -> None:
    item = {
        "daily": {
            "time": ["2026-10-01", "2026-10-02"],
            "precipitation_sum": [12.0, 3.2],
            "temperature_2m_max": [33.8, 31.1],
            "temperature_2m_min": [25.4, 24.5],
            "temperature_2m_mean": [27.5, 27.4],
        }
    }
    df = parse_openmeteo([item, item], ["Kollam", "Kottayam"])
    assert len(df) == 4
    assert set(df["district"]) == {"Kollam", "Kottayam"}
    assert df.loc[0, "rainfall_mm"] == 12.0
    assert isinstance(df.loc[0, "date"], date)
    assert not pd.isna(df["temp_mean_c"]).any()


def test_frozen_sample_prices_fixture() -> None:
    from tests.conftest import FIXTURES

    df = pd.read_parquet(FIXTURES / "sample_prices.parquet")
    assert set(df["commodity"]) == {"banana", "coconut", "rubber", "pepper", "tapioca"}
    assert df.groupby(["commodity", "market", "variety"]).ngroups == 6
    assert (df["date"].max() - df["date"].min()).days >= 700
    assert not df.duplicated(["date", "market", "commodity", "variety"]).any()
    assert (df["modal_price"] > 0).all()


def test_all_sources_failing_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*_a: object, **_k: object) -> dict[str, object]:
        raise RuntimeError("portal down")

    monkeypatch.setattr(agmarknet, "fetch_portal_daily", down)
    monkeypatch.setattr(agmarknet.settings, "ingest_sources", ["agmarknet", "datagov"])
    # data.gov.in only serves today: a past run date makes the fallback fail too.
    with pytest.raises(RuntimeError, match="all ingest sources failed"):
        agmarknet.fetch_kerala_prices(date(2026, 1, 1), lookback_days=0)


def test_arrivals_parsed_in_tonnes() -> None:
    daily = parse_portal_daily(load_fixture("agmarknet_v2_daily_sample.json"), date(2026, 10, 1))
    assert daily["arrivals_tonnes"].notna().all() and (daily["arrivals_tonnes"] > 0).all()
    month = parse_portal_month(load_fixture("agmarknet_v2_month_sample.json"), "Banana")
    assert month["arrivals_tonnes"].notna().all()
    dg = parse_datagov(load_fixture("agmarknet_sample.json")["records"])
    assert dg["arrivals_tonnes"].isna().all()  # data.gov.in publishes no arrivals


# --- data.gov.in as primary source; Agmarknet behind a CAPTCHA (since 2026-10-10) ------------


@pytest.fixture
def datagov(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[float]:
    """Fast, offline settings with a key; returns the list of recorded sleeps."""
    sleeps: list[float] = []
    monkeypatch.setattr(agmarknet.settings, "datagov_api_key", SecretStr("s3cret"))
    monkeypatch.setattr(agmarknet.settings, "data_dir", tmp_path)
    monkeypatch.setattr(agmarknet.time, "sleep", sleeps.append)
    return sleeps


def _resp(code: int, body: object) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", "https://api.data.gov.in/resource/x?api-key=s3cret")
    resp = httpx.Response(code, json=body, request=req)
    return httpx.HTTPStatusError(f"{code} for url {req.url}", request=req, response=resp)


def test_default_source_order_is_datagov_first() -> None:
    assert DEFAULT_SOURCES == ("datagov", "agmarknet")


@pytest.mark.parametrize("key", [None, SecretStr(""), SecretStr("  ")])
def test_datagov_blank_key_is_reported_as_missing(
    key: SecretStr | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(agmarknet.settings, "datagov_api_key", key)
    with pytest.raises(RuntimeError, match="DATAGOV_API_KEY is not set"):
        agmarknet.fetch_datagov()


def test_datagov_waits_out_connection_failures(
    datagov: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    replies: list[object] = [
        httpx.ConnectError("refused"),
        httpx.ConnectTimeout("timed out"),
        {"total": 1, "records": [{"state": "Kerala"}]},
    ]

    def fake(*_a: object, **_k: object) -> object:
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(agmarknet, "get_json", fake)
    assert agmarknet.fetch_datagov() == [{"state": "Kerala"}]
    assert datagov == [240.0, 240.0]


def test_datagov_bad_key_fails_fast_without_leaking_it(
    datagov: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake(*_a: object, **_k: object) -> object:
        raise _resp(403, {"error": "Key s3cret not authorised"})

    monkeypatch.setattr(agmarknet, "get_json", fake)
    with pytest.raises(RuntimeError, match="HTTP 403") as err:
        agmarknet.fetch_datagov()
    assert "s3cret" not in "".join(traceback.format_exception(err.value))
    assert datagov == []


def test_datagov_tries_the_new_state_name(
    datagov: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake(_c: object, _u: str, params: dict[str, object], **_k: object) -> object:
        hit = params["filters[state.keyword]"] == "Keralam"
        return {"total": int(hit), "records": [{"state": "Keralam"}] if hit else []}

    monkeypatch.setattr(agmarknet, "get_json", fake)
    assert agmarknet.fetch_datagov() == [{"state": "Keralam"}]


def test_portal_captcha_is_named_in_the_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(*_a: object, **_k: object) -> object:
        raise _resp(400, {"code": "TOKEN_OR_CAPTCHA_REQUIRED"})

    monkeypatch.setattr(agmarknet, "get_json", fake)
    with pytest.raises(agmarknet.CaptchaRequiredError, match="CAPTCHA"):
        agmarknet.fetch_portal_daily(date(2026, 12, 24), use_cache=False)
