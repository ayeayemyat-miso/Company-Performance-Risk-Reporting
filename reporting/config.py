"""Settings: folders, companies, metric definitions and alert rules."""
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RAW = Path(os.getenv("RAW_DIR", ROOT / "data" / "raw"))
OUTPUT = Path(os.getenv("OUTPUT_DIR", ROOT / "output"))
SQL = ROOT / "sql"
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+psycopg://reporting:reporting@127.0.0.1:5433/reporting")

# The SEC asks automated clients to say who they are. Set your own value in .env if you want to add a contact.
USER_AGENT = os.getenv("SEC_USER_AGENT", "company-reporting-portfolio-project/0.1")
PRICE_START = "2021-01-01"
MARKET = "SPY"  # S&P 500 fund, used for beta


def _load(name):
    return yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))


_companies = _load("companies.yaml")
COMPANIES = _companies["companies"]
NOT_COMPARABLE = _companies["not_comparable"]
TICKERS = [c["ticker"] for c in COMPANIES]
METRICS = _load("metrics.yaml")
FLOWS, BALANCES = METRICS["flows"], METRICS["balances"]
ALERT_RULES = _load("alerts.yaml")
EXCEPTIONS = METRICS["exceptions"]
STRENGTH = _load("strength.yaml")
