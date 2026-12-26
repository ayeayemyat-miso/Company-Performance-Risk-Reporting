"""Download the raw data. If a download fails the run stops: nothing is replaced with sample data."""
import json
import time
from concurrent.futures import ThreadPoolExecutor
from io import StringIO

import pandas as pd
import requests

from .config import BALANCES, COMPANIES, EXCEPTIONS, FLOWS, MARKET, PRICE_START, RAW, TICKERS, USER_AGENT

FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
FX_URL = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A"


class SourceError(RuntimeError):
    """A data source did not give usable data."""


def _get(url, tries=3, **kwargs):
    for attempt in range(1, tries + 1):
        try:
            reply = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=40, **kwargs)
            reply.raise_for_status()
            return reply
        except requests.RequestException as error:
            refused = getattr(error.response, "status_code", None) in (401, 403, 404)
            if refused or attempt == tries:
                raise SourceError(f"{url}: {error}") from error
            time.sleep(2 * attempt)


def download_filings():
    """One JSON file per company from the SEC. Four at a time stays well under the SEC limit of 10 a second."""
    RAW.mkdir(parents=True, exist_ok=True)

    def one(company):
        reply = _get(FACTS_URL.format(cik=company["cik"]))
        (RAW / f"{company['ticker']}.json").write_bytes(reply.content)

    with ThreadPoolExecutor(4) as pool:
        list(pool.map(one, COMPANIES))


def download_prices():
    import yfinance as yf

    raw = yf.download(TICKERS + [MARKET], start=PRICE_START, auto_adjust=False, progress=False, timeout=30)
    if raw.empty:
        raise SourceError("Yahoo Finance returned no prices")
    prices = (raw[["Close", "Adj Close"]].stack(level="Ticker").reset_index()
              .rename(columns={"Date": "date", "Ticker": "ticker", "Close": "close", "Adj Close": "adj_close"}))
    missing = set(TICKERS + [MARKET]) - set(prices["ticker"])
    if missing:
        raise SourceError(f"No prices for {sorted(missing)}")
    prices[["date", "ticker", "close", "adj_close"]].to_csv(RAW / "prices.csv", index=False)


def download_fx():
    reply = _get(FX_URL, params={"startPeriod": PRICE_START, "format": "csvdata"})
    fx = pd.read_csv(StringIO(reply.text))[["TIME_PERIOD", "OBS_VALUE"]]
    fx.columns = ["date", "usd_per_eur"]
    if fx.empty:
        raise SourceError("ECB returned no exchange rates")
    fx.to_csv(RAW / "fx.csv", index=False)


def download_all():
    download_filings()
    download_prices()
    download_fx()


def read_facts():
    """The filing figures we need, one row per item, period and filing."""
    rows = []
    for company in COMPANIES:
        wanted = {}
        for metric, tags in {**FLOWS, **BALANCES, **EXCEPTIONS.get(company["ticker"], {})}.items():
            for rank, tag in enumerate(tags):
                wanted.setdefault(tag, []).append((metric, rank))
        path = RAW / f"{company['ticker']}.json"
        if not path.exists():
            raise SourceError(f"No filing data for {company['ticker']}. Run a download first.")
        items = json.loads(path.read_bytes())["facts"]["us-gaap"]
        for tag, uses in wanted.items():
            for fact in items.get(tag, {}).get("units", {}).get("USD", []):
                if fact["form"] in ("10-K", "10-Q") and fact["end"] >= "2019-01-01":
                    for metric, rank in uses:
                        rows.append((company["ticker"], metric, tag, rank, fact.get("start"), fact["end"],
                                     fact["val"], fact["accn"], fact["form"], fact["filed"]))
    facts = pd.DataFrame(rows, columns=["ticker", "metric", "tag", "tag_rank", "start_date", "end_date",
                                        "value", "accession", "form", "filed"])
    for column in ("start_date", "end_date", "filed"):
        facts[column] = pd.to_datetime(facts[column])
    return facts.drop_duplicates()


def read_prices():
    return pd.read_csv(RAW / "prices.csv", parse_dates=["date"])


def read_fx():
    return pd.read_csv(RAW / "fx.csv", parse_dates=["date"]).dropna()
