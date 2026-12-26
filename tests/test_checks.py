"""Each critical check must fail when the data is broken. The real downloaded data is used, then damaged."""
import pandas as pd
import pytest

from reporting import sources
from reporting.config import RAW
from reporting.pipeline import parse_month
from reporting.quarters import build_quarters
from reporting.review import latest_periods, run_checks

pytestmark = pytest.mark.skipif(not (RAW / "prices.csv").exists(), reason="Run a download first")
MONTH = pd.Timestamp("2026-11-30")


@pytest.fixture(scope="module")
def data():
    quarters = build_quarters(sources.read_facts())
    return quarters[quarters.period_end >= "2024-01-01"], sources.read_prices(), sources.read_fx()


def status(quarters, prices, fx):
    checks = run_checks(quarters, prices, fx, latest_periods(quarters, [MONTH]), MONTH)
    return checks.set_index("check_name").status


def test_good_data_has_no_failures(data):
    assert (status(*data) != "fail").all()


def test_missing_company_fails(data):
    q, p, fx = data
    assert status(q[q.ticker != "MSFT"], p, fx)["Every company has a filing"] == "fail"


def test_missing_revenue_fails(data):
    q, p, fx = data
    broken = q[~((q.ticker == "KO") & (q.metric == "revenue"))]
    assert status(broken, p, fx)["Key figures present in the latest quarter"] == "fail"


def test_duplicate_price_fails(data):
    """The copy is inside the report month. A copy after the month end would never reach the other checks."""
    q, p, fx = data
    copy = p[(p.ticker == "KO") & (p.date == "2026-11-10")]
    assert len(copy) == 1 and status(q, pd.concat([p, copy]), fx)["No duplicate rows"] == "fail"


def test_duplicate_figure_or_rate_fails(data):
    q, p, fx = data
    assert status(pd.concat([q, q[q.ticker == "KO"].tail(1)]), p, fx)["No duplicate rows"] == "fail"
    assert status(q, p, pd.concat([fx, fx.tail(1)]))["No duplicate rows"] == "fail"


GAPS = "No missing trading days or exchange rates"


@pytest.mark.parametrize("ticker, first, last", [("KO", "2026-11-09", "2026-11-20"), ("KO", "2026-11-10", "2026-11-10"),
                                                 ("SPY", "2025-03-03", "2025-03-05")])
def test_missing_price_days_fail(data, ticker, first, last):
    q, p, fx = data
    broken = p[~((p.ticker == ticker) & p.date.between(first, last))]
    assert status(q, broken, fx)[GAPS] == "fail"


def test_days_missing_for_every_share_fail(data):
    q, p, fx = data
    assert status(q, p[~p.date.between("2026-10-05", "2026-10-09")], fx)[GAPS] == "fail"


def test_missing_or_wrong_exchange_rate_fails(data):
    q, p, fx = data
    assert status(q, p, fx[~fx.date.between("2026-06-01", "2026-11-24")])[GAPS] == "fail"
    wrong = fx.copy()
    wrong.loc[wrong.date == "2026-11-12", "usd_per_eur"] *= 100
    assert status(q, p, wrong)[GAPS] == "fail"


def test_balance_sheet_that_does_not_balance_fails(data):
    q, p, fx = data
    broken = q.copy()
    row = broken[(broken.ticker == "PG") & (broken.metric == "assets") & (broken.filed <= MONTH)].index[-1]
    broken.loc[row, "value"] *= 1.05
    assert status(broken, p, fx)["Assets equal liabilities plus equity"] == "fail"


def test_old_prices_fail(data):
    q, p, fx = data
    broken = p[~((p.ticker == "ETN") & (p.date > "2026-11-15"))]
    assert status(q, broken, fx)["Prices and exchange rate are current"] == "fail"


def test_zero_price_fails(data):
    q, p, fx = data
    broken = p.copy()
    broken.loc[broken.index[100], "adj_close"] = 0
    assert status(q, broken, fx)["No empty or negative prices"] == "fail"


def test_month_must_be_finished():
    assert parse_month("2026-11", today="2026-12-25") == MONTH
    assert parse_month(None, today="2026-12-25") == MONTH
    for bad in ("2026-12", "2023-05"):
        with pytest.raises(ValueError):
            parse_month(bad, today="2026-12-25")
