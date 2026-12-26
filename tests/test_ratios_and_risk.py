import numpy as np
import pandas as pd
import pytest

from reporting.commentary import company_comment
from reporting.ratios import build_ratios
from reporting.risk import backtest, kupiec, max_drawdown, portfolio_risk, value_at_risk

NOW, OLD = pd.Timestamp("2025-12-31"), pd.Timestamp("2024-12-31")
FIGURES = {  # metric: (quarter, same quarter last year, 12 months)
    "revenue": (200, 160, 800), "cost_of_sales": (120, 100, 480), "gross_profit": (np.nan, np.nan, np.nan),
    "operating_income": (30, 32, 120), "pretax_income": (25, 28, 90), "interest_expense": (5, 4, 30),
    "net_income": (20, 24, 70), "total_profit": (22, 25, 75), "operating_cash_flow": (40, 30, 160),
    "assets": (1000, np.nan, np.nan), "total_equity": (400, np.nan, np.nan),
    "current_assets": (300, np.nan, np.nan), "current_liabilities": (150, np.nan, np.nan)}


def frame(changes=None, ticker="AAA"):
    figures = {**FIGURES, **(changes or {})}
    rows = [(ticker, NOW, m, *v, None) for m, v in figures.items()]
    rows += [(ticker, OLD, "total_equity", 350, np.nan, np.nan, None), (ticker, OLD, "revenue", 160, np.nan, np.nan, None)]
    return pd.DataFrame(rows, columns=["ticker", "period_end", "metric", "value", "prior_year", "ttm", "note"])


def ratio(name, changes=None, ticker="AAA"):
    r = build_ratios(frame(changes, ticker)).set_index(["period_end", "ratio"])
    return r.loc[(NOW, name)]


@pytest.mark.parametrize("name, expected", [
    ("revenue_growth_yoy", 0.25), ("gross_margin", 0.40), ("operating_margin", 0.15), ("net_margin", 0.10),
    ("return_on_equity_ttm", 75 / 375), ("cash_flow_margin_ttm", 0.20), ("current_ratio", 2.0),
    ("liabilities_to_equity", 1.5), ("interest_cover_ttm", 4.0)])
def test_ratio_by_hand(name, expected):
    assert ratio(name).value == pytest.approx(expected)


def test_margin_change_uses_last_year():
    assert ratio("operating_margin").change == pytest.approx(0.15 - 0.20)


def test_negative_equity_gives_no_ratio():
    row = ratio("liabilities_to_equity", {"total_equity": (-50, np.nan, np.nan)})
    assert pd.isna(row.value) and row.reason


def test_ratio_marked_not_comparable_is_empty_with_a_reason():
    row = ratio("gross_margin", ticker="CVX")
    assert pd.isna(row.value) and "purchased oil" in row.reason


def test_var_and_shortfall():
    returns = np.arange(-50, 50) / 1000          # -5.0% ... +4.9%
    var, shortfall = value_at_risk(returns)
    assert var == pytest.approx(0.04505)          # 5% quantile between the 5th and 6th worst day
    assert shortfall == pytest.approx(np.mean([0.050, 0.049, 0.048, 0.047, 0.046]))


def test_max_drawdown():
    assert max_drawdown([100, 120, 90, 110, 80, 130]) == pytest.approx(80 / 120 - 1)


def test_kupiec_accepts_expected_breaches_and_rejects_many():
    assert kupiec(12, 250) > 0.8
    assert kupiec(30, 250) < 0.001
    assert kupiec(0, 250) < 0.001


def test_backtest_uses_only_earlier_days():
    """A crash on the last day must count as a breach. It would not if the crash were in its own limit."""
    rng = np.random.default_rng(1)
    r = pd.Series(rng.normal(0, 0.01, 800))
    before = backtest(r, 100)[0]
    r.iloc[-1] = -0.5
    assert backtest(r, 100)[0] in (before, before + 1)
    assert backtest(r, 1)[0] == 1


def test_euro_return_falls_when_the_dollar_weakens(monkeypatch):
    from reporting import risk
    monkeypatch.setattr(risk, "TICKERS", ["AAA"])
    days = pd.bdate_range("2022-01-03", periods=900)
    prices = pd.DataFrame({"date": days, "ticker": "AAA", "adj_close": 100.0 * (1 + 0.001 * (np.arange(900) % 2))})
    fx = pd.DataFrame({"date": days, "usd_per_eur": np.linspace(1.0, 1.2, 900)})
    month = days[-1] + pd.offsets.MonthEnd(0) if days[-1].is_month_end else days[-1] - pd.offsets.MonthEnd(1)
    result = portfolio_risk(prices, fx, [month]).set_index("currency")
    assert result.loc["EUR"].return_12m < result.loc["USD"].return_12m


def test_comment_adds_up():
    row = pd.Series(dict(revenue=200e6, revenue_growth=0.25, profit=30e6, profit_line="Operating income",
                         profit_change=-2e6, growth_effect=8e6, margin_effect=-10e6))
    assert company_comment(row) == ("Revenue rose 25.0% to $200m. Operating income fell $2m: "
                                    "sales growth added $8m and a lower margin took away $10m.")


def test_comment_says_when_the_quarter_is_longer():
    row = pd.Series(dict(revenue=200e6, revenue_growth=0.25, profit=30e6, profit_line="Operating income", profit_change=-2e6,
                         growth_effect=8e6, margin_effect=-10e6, quarter_days=97, prior_quarter_days=90))
    assert company_comment(row).endswith("Not like for like: this quarter has 97 days, last year's had 90.")
    assert "like for like" not in company_comment(row.replace(97, 91))


def test_missing_interest_is_named_as_the_reason():
    assert "Interest expense" in ratio("interest_cover_ttm", {"interest_expense": (np.nan,) * 3}).reason
    assert "Pre-tax income" in ratio("interest_cover_ttm", {"pretax_income": (np.nan,) * 3}).reason
