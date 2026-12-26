"""Market risk from daily prices, measured at each month end."""
import numpy as np
import pandas as pd
from scipy.stats import chi2

from .config import MARKET, TICKERS

YEAR = 252          # trading days
VAR_WINDOW = 500    # about two years of returns
CONFIDENCE = 0.95


def value_at_risk(returns, confidence=CONFIDENCE):
    """Historical one-day VaR and expected shortfall, both as positive losses."""
    returns = np.asarray(returns, dtype=float)
    cut = np.quantile(returns, 1 - confidence)
    return -cut, -returns[returns <= cut].mean()


def max_drawdown(prices):
    """Largest fall from an earlier high, as a negative number."""
    prices = np.asarray(prices, dtype=float)
    return (prices / np.maximum.accumulate(prices) - 1).min()


def kupiec(exceptions, days, confidence=CONFIDENCE):
    """p-value of the Kupiec test. Below 0.05 means the number of VaR breaches does not fit the model."""
    p, share = 1 - confidence, exceptions / days

    def log_likelihood(q):
        return (days - exceptions) * np.log(1 - q) + (exceptions * np.log(q) if exceptions else 0)

    fitted = 0.0 if share in (0, 1) else log_likelihood(share)
    return float(chi2.sf(max(0.0, -2 * (log_likelihood(p) - fitted)), 1))


def backtest(returns, days=250):
    """Each day's loss against the VaR known the evening before, over the last `days` days."""
    limit = returns.rolling(VAR_WINDOW).quantile(1 - CONFIDENCE).shift(1)
    tested = pd.DataFrame({"r": returns, "limit": limit}).dropna().tail(days)
    breaches = int((tested.r < tested.limit).sum())
    return breaches, len(tested), kupiec(breaches, len(tested)) if len(tested) else np.nan


def price_table(prices, column="adj_close"):
    return prices.pivot(index="date", columns="ticker", values=column).sort_index()


def company_risk(prices, month_ends):
    table = price_table(prices)
    returns = table.pct_change(fill_method=None)
    rows = []
    for as_of in month_ends:
        known, r = table.loc[:as_of], returns.loc[:as_of]
        for ticker in TICKERS:
            series, own = known[ticker].dropna(), r[ticker].dropna()
            year = own.tail(YEAR)
            var, shortfall = value_at_risk(own.tail(VAR_WINDOW))
            pair = r[[ticker, MARKET]].dropna().tail(YEAR)
            volatility = year.std() * np.sqrt(YEAR)
            rows.append(dict(
                report_month=as_of, ticker=ticker, price_date=series.index[-1],
                return_1m=series.iloc[-1] / known[ticker].loc[:as_of - pd.offsets.MonthEnd(1)].dropna().iloc[-1] - 1,
                return_12m=series.iloc[-1] / known[ticker].loc[:as_of - pd.offsets.MonthEnd(12)].dropna().iloc[-1] - 1,
                volatility_1y=volatility,
                volatility_ratio=volatility / (own.tail(3 * YEAR).std() * np.sqrt(YEAR)),
                beta_1y=pair.cov().iloc[0, 1] / pair[MARKET].var(),
                var_95_1d=var, shortfall_95_1d=shortfall,
                max_drawdown_1y=max_drawdown(series.tail(YEAR)),
                drawdown_now=series.iloc[-1] / series.tail(YEAR).max() - 1))
    return pd.DataFrame(rows)


def portfolio_risk(prices, fx, month_ends):
    """An equal-weight portfolio of the 20 companies, in dollars and seen by a euro investor.

    The average of the daily returns means the weights are set back to equal every day, without costs.
    """
    table = price_table(prices)[TICKERS]
    usd = table.pct_change(fill_method=None).mean(axis=1, skipna=False).dropna()
    rate = fx.set_index("date").usd_per_eur.reindex(table.index.union(fx.date)).ffill().reindex(table.index)
    eur = ((1 + usd) / (1 + rate.pct_change(fill_method=None)) - 1).dropna()
    rows = []
    for as_of in month_ends:
        for currency, returns in (("USD", usd), ("EUR", eur)):
            r = returns.loc[:as_of]
            var, shortfall = value_at_risk(r.tail(VAR_WINDOW))
            breaches, days, p_value = backtest(r)
            year = r.tail(YEAR)
            rows.append(dict(
                report_month=as_of, currency=currency, return_1m=(1 + r.loc[as_of.replace(day=1):]).prod() - 1,
                return_12m=(1 + r.loc[as_of - pd.offsets.MonthEnd(12) + pd.Timedelta(days=1):]).prod() - 1,
                volatility_1y=year.std() * np.sqrt(YEAR), var_95_1d=var, shortfall_95_1d=shortfall,
                max_drawdown_1y=max_drawdown(np.r_[1.0, (1 + year).cumprod()]),
                var_breaches=breaches, var_days=days, kupiec_p=p_value))
    return pd.DataFrame(rows)
