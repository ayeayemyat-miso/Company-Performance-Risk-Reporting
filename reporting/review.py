"""The review list (alerts) and the data checks."""
import pandas as pd

from .config import ALERT_RULES, COMPANIES, MARKET, TICKERS

SHOW = {None: lambda v: v, "abs": abs, "points": lambda v: abs(v) * 100}
COMPARE = {"<": lambda a, b: a < b, ">": lambda a, b: a > b}


def latest_periods(quarters, month_ends):
    """For each report month, the newest quarter each company had published by then."""
    rows = quarters[["ticker", "period_end", "filed", "form", "accession"]].drop_duplicates()
    out = []
    for as_of in month_ends:
        known = rows[rows.filed <= as_of].sort_values("period_end").groupby("ticker").tail(1)
        out.append(known.assign(report_month=as_of))
    return pd.concat(out, ignore_index=True)


def build_alerts(ratios, risk, latest):
    values = ratios.merge(latest[["report_month", "ticker", "period_end"]], on=["ticker", "period_end"])
    wide = values.pivot(index=["report_month", "ticker"], columns="ratio", values="value")
    change = values.pivot(index=["report_month", "ticker"], columns="ratio", values="change")
    # Companies without an operating income line are watched on pre-tax margin instead.
    change["pretax_only"] = change.pretax_margin.where(wide.operating_margin.isna())
    wide = wide.join(change.add_suffix("_change")).join(risk.set_index(["report_month", "ticker"]))
    out = []
    for rule in ALERT_RULES:
        column = wide[rule["metric"]].dropna()
        for (month, ticker), value in column[COMPARE[rule["op"]](column, rule["value"])].items():
            out.append(dict(report_month=month, ticker=ticker, code=rule["code"], severity=rule["severity"],
                            value=value, message=rule["text"].format(v=SHOW[rule.get("show")](value))))
    return pd.DataFrame(out, columns=["report_month", "ticker", "code", "severity", "value", "message"])


def _row(check, critical, problems, ok):
    status = "pass" if not problems else ("fail" if critical else "warning")
    return dict(check_name=check, critical=critical, status=status, problems=len(problems),
                detail="; ".join(problems[:12]) + (" ..." if len(problems) > 12 else "") if problems else ok)


def _gaps(prices, fx, as_of):
    """Missing days would silently change returns, VaR and the number of breaches. A trading day is a day when most shares have a price."""
    have = prices[(prices.date <= as_of) & prices.adj_close.notna()].pivot(index="date", columns="ticker", values="adj_close").sort_index()
    have = have.reindex(columns=TICKERS + [MARKET])
    days = have[have.notna().mean(axis=1) >= 0.5]
    problems = []
    for ticker, column in days.isna().items():
        if column.any():
            lost = days.index[column]
            problems.append(f"{ticker}: {len(lost)} days without a price, {lost[0]:%Y-%m-%d} to {lost[-1]:%Y-%m-%d}")
    odd = have.index.difference(days.index)
    problems += [f"{d:%Y-%m-%d}: a price for only {int(have.loc[d].notna().sum())} shares" for d in odd]
    rate = fx[fx.date <= as_of].sort_values("date").set_index("date").usd_per_eur
    for what, dates in (("Prices", days.index), ("EUR/USD", rate.index)):
        step = dates.to_series().diff().dt.days      # the longest normal break is 5 days, at Easter
        problems += [f"{what}: nothing for {n:.0f} days before {d:%Y-%m-%d}" for d, n in step[step > 5].items()]
    if rate.empty or rate.index[0] > days.index[0]:
        problems.append("EUR/USD: starts later than the prices")
    jump = rate.pct_change()
    problems += [f"EUR/USD: moved {v:+.0%} on {d:%Y-%m-%d}" for d, v in jump[jump.abs() > 0.05].items()]
    return problems, f"{len(days):,} trading days, {len(rate):,} exchange rates"


def run_checks(quarters, prices, fx, latest, as_of):
    """Critical checks stop the report. Warnings are listed in it."""
    names = {c["ticker"]: c["name"] for c in COMPANIES}
    now = latest[latest.report_month == as_of]
    current = quarters.merge(now[["ticker", "period_end"]], on=["ticker", "period_end"])
    known = quarters[quarters.filed <= as_of]

    # First, because no table can be built from repeated rows. The other checks are not possible after a failure here.
    repeated = quarters[quarters.duplicated(["ticker", "period_end", "metric"])]
    copies, rates = prices[prices.duplicated(["ticker", "date"])], fx[fx.duplicated("date")]
    unique = _row("No duplicate rows", True, [f"{r.ticker} {r.metric} {r.period_end:%Y-%m-%d}" for r in repeated.itertuples()] +
                  [f"{r.ticker} price {r.date:%Y-%m-%d}" for r in copies.itertuples()] + [f"EUR/USD {d:%Y-%m-%d}" for d in rates.date],
                  f"{len(quarters):,} figures, {len(prices):,} prices")
    if unique["status"] == "fail":
        return pd.DataFrame([unique])
    wide = known.pivot(index=["ticker", "period_end"], columns="metric", values="value")
    checks = [unique]

    missing = [names[t] for t in TICKERS if t not in set(now.ticker)]
    checks.append(_row("Every company has a filing", True, missing, f"{len(now)} companies"))

    have = current[current.value.notna()].groupby("metric").ticker.apply(set)
    empty = [f"{names[t]}: {m.replace('_', ' ')}" for m in ("revenue", "net_income", "assets", "total_equity")
             for t in now.ticker if t not in have.get(m, set())]
    checks.append(_row("Key figures present in the latest quarter", True, empty, "Revenue, net income, assets, equity"))

    gap = (wide.assets - wide.liabilities_and_equity).abs()
    off = gap[gap > 0.001 * wide.assets]
    checks.append(_row("Assets equal liabilities plus equity", True, [f"{names[t]} {e:%Y-%m-%d}" for t, e in off.index],
                       f"{int(gap.notna().sum())} balance sheets"))

    seen = prices[prices.date <= as_of].groupby("ticker").date.max()
    stale = [f"{t}: {d:%Y-%m-%d}" for t, d in seen.items() if (as_of - d).days > 5]
    stale += [f"{t}: none" for t in TICKERS + [MARKET] if t not in seen.index]
    rate_date = fx[fx.date <= as_of].date.max()
    if (as_of - rate_date).days > 5:
        stale.append(f"EUR/USD: {rate_date:%Y-%m-%d}")
    checks.append(_row("Prices and exchange rate are current", True, stale, f"Up to {seen.min():%Y-%m-%d}"))

    checks.append(_row("No missing trading days or exchange rates", True, *_gaps(prices, fx, as_of)))

    bad = prices[(prices.adj_close.isna()) | (prices.adj_close <= 0)]
    checks.append(_row("No empty or negative prices", True, [f"{r.ticker} {r.date:%Y-%m-%d}" for r in bad.itertuples()],
                       f"{len(prices):,} prices"))

    revenue = known[known.metric == "revenue"].sort_values("period_end")
    wrong, tested = [], 0
    for ticker, rows in revenue.groupby("ticker"):
        four = rows.value.rolling(4, min_periods=4).sum()
        for row, total in zip(rows.itertuples(), four):
            if row.form == "10-K" and pd.notna(total) and pd.notna(row.ttm):
                tested += 1
                if abs(total - row.ttm) > 0.01 * row.ttm:
                    wrong.append(f"{names[ticker]} {row.period_end:%Y-%m-%d}")
    checks.append(_row("Four quarters add up to the year (revenue)", False, wrong, f"{tested} financial years"))

    both = wide.dropna(subset=["gross_profit", "cost_of_sales", "revenue"])
    odd = both[(both.revenue - both.cost_of_sales - both.gross_profit).abs() > 0.01 * both.revenue]
    checks.append(_row("Gross profit equals revenue less cost of sales", False,
                       [f"{names[t]} {e:%Y-%m-%d}" for t, e in odd.index], f"{len(both)} quarters"))

    parts = wide.dropna(subset=["debt_long", "debt_long_current", "debt_long_reported"])
    gap = (parts.debt_long + parts.debt_long_current - parts.debt_long_reported).abs()
    checks.append(_row("Long-term debt lines add up to the reported total", False,
                       [f"{names[t]} {e:%Y-%m-%d}" for t, e in gap[gap > 0.02 * parts.debt_long_reported].index], f"{len(parts)} balance sheets"))

    late = [f"{names[r.ticker]}: quarter to {r.period_end:%Y-%m-%d}" for r in now.itertuples()
            if (as_of - r.period_end).days > 135]
    checks.append(_row("Filings are recent (135 days)", False, late, f"Oldest quarter: {now.period_end.min():%Y-%m-%d}"))

    noted = current[current.note.notna()].groupby(["ticker", "note"]).metric.nunique()
    checks.append(_row("No restated or renamed items in the latest quarter", False,
                       [f"{names[t]}: {note} ({n} items)" for (t, note), n in noted.items()], "None"))

    days = current[(current.metric == "revenue") & ((current.quarter_days - current.prior_quarter_days).abs() > 5)]
    checks.append(_row("Quarter has the same length as last year", False,
                       [f"{names[r.ticker]}: {r.quarter_days:.0f} days against {r.prior_quarter_days:.0f}"
                        for r in days.itertuples()], "All within 5 days"))

    year = wide.groupby(level="ticker").tail(4)      # these quarters are all inside the 12-month figures, such as return on equity
    above = year[(year.net_income - year.pretax_income) > 0.10 * year.pretax_income.abs()].index
    share = year.net_income / year.groupby(level="ticker").net_income.transform("sum")
    half = share[share > 0.5].index.difference(above)
    checks.append(_row("No unusual net income in the last 4 quarters", False,
                       [f"{names[t]} {e:%Y-%m-%d}: above pre-tax income, check for discontinued operations or a tax credit" for t, e in above] +
                       [f"{names[t]} {e:%Y-%m-%d}: more than half of the 12-month profit, so return on equity is not typical" for t, e in half], "None"))

    table = prices[prices.date <= as_of].pivot(index="date", columns="ticker", values="adj_close").sort_index()
    moves = table.pct_change(fill_method=None).tail(252).stack()
    jumps = moves[moves.abs() > 0.15]
    checks.append(_row("Daily price moves above 15% to look at (12 months)", False,
                       [f"{t} {d:%Y-%m-%d}: {v:+.0%}" for (d, t), v in jumps.items()], "None"))
    return pd.DataFrame(checks)
