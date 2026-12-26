"""Financial ratios per company and quarter, each with last year's value and the change."""
import numpy as np
import pandas as pd

from .config import NOT_COMPARABLE

# name: (label, unit)   unit: pct = percentage, x = times, usd = US dollars
RATIOS = {
    "revenue_growth_yoy": ("Revenue growth on last year", "pct"),
    "gross_margin": ("Gross margin", "pct"),
    "operating_margin": ("Operating margin", "pct"),
    "pretax_margin": ("Pre-tax margin", "pct"),
    "net_margin": ("Net margin", "pct"),
    "return_on_equity_ttm": ("Return on equity (12 months)", "pct"),
    "cash_flow_margin_ttm": ("Operating cash flow / revenue (12 months)", "pct"),
    "operating_cash_flow_ttm": ("Operating cash flow (12 months)", "usd"),
    "current_ratio": ("Current ratio", "x"),
    "liabilities_to_equity": ("Liabilities to equity", "x"),
    "interest_cover_ttm": ("Interest cover (12 months)", "x"),
}


def _divide(top, bottom):
    """Division that gives an empty result when the bottom is zero or negative."""
    return (top / bottom.where(bottom > 0)).astype(float)


def _year_ago(frame):
    """The same table, shifted so each row holds the figures of about one year earlier."""
    old = frame.reset_index()
    parts = []
    for ticker, rows in old.groupby("ticker"):
        rows = rows.sort_values("period_end")
        target = rows[["ticker", "period_end"]].copy()
        target["wanted"] = target.period_end - pd.Timedelta(days=364)
        match = pd.merge_asof(target, rows.drop(columns="ticker").rename(columns={"period_end": "old_end"}),
                              left_on="wanted", right_on="old_end", direction="nearest",
                              tolerance=pd.Timedelta(days=10))
        parts.append(match)
    return pd.concat(parts).set_index(["ticker", "period_end"]).reindex(frame.index)


def build_ratios(quarters):
    index = ["ticker", "period_end"]
    now = quarters.pivot(index=index, columns="metric", values="value")
    old = quarters.pivot(index=index, columns="metric", values="prior_year").reindex(columns=now.columns)
    ttm = quarters.pivot(index=index, columns="metric", values="ttm").reindex(columns=now.columns)
    balance_old, ttm_old = _year_ago(now), _year_ago(ttm)

    def margins(f):
        gross = f.gross_profit.fillna(f.revenue - f.cost_of_sales)
        return {"gross_margin": _divide(gross, f.revenue), "operating_margin": _divide(f.operating_income, f.revenue),
                "pretax_margin": _divide(f.pretax_income, f.revenue), "net_margin": _divide(f.net_income, f.revenue)}

    def yearly(t):
        return {"cash_flow_margin_ttm": _divide(t.operating_cash_flow, t.revenue),
                "operating_cash_flow_ttm": t.operating_cash_flow,
                "interest_cover_ttm": _divide(t.pretax_income + t.interest_expense, t.interest_expense)}

    def balances(b):
        return {"current_ratio": _divide(b.current_assets, b.current_liabilities),
                "liabilities_to_equity": _divide(b.assets - b.total_equity, b.total_equity)}

    current = {"revenue_growth_yoy": _divide(now.revenue, old.revenue) - 1, **margins(now), **yearly(ttm), **balances(now)}
    average_equity = (now.total_equity + balance_old.total_equity) / 2
    current["return_on_equity_ttm"] = _divide(ttm.total_profit, average_equity)
    before = {**margins(old), **yearly(ttm_old), **balances(balance_old)}
    for name in ("revenue_growth_yoy", "return_on_equity_ttm"):
        before[name] = _year_ago(current[name].to_frame("v"))["v"]

    notes = (quarters[quarters.note.notna()].sort_values("metric").groupby(index).note
             .agg(lambda n: "; ".join(sorted(set(n)))))
    out = []
    for name in RATIOS:
        part = pd.DataFrame({"value": current[name], "year_ago": before[name]}).reset_index()
        part["ratio"] = name
        out.append(part)
    ratios = pd.concat(out, ignore_index=True)
    ratios["reason"] = None
    empty = ratios.value.isna()
    ratios.loc[empty, "reason"] = [notes.get((r.ticker, r.period_end), "Not in the filing data under a known item name")
                                   for r in ratios[empty].itertuples()]
    # Interest cover needs two items, so say which one is missing.
    cover = empty & (ratios.ratio == "interest_cover_ttm") & ~ratios.reason.str.contains("restated|changed", na=False)
    interest = pd.Series([ttm.interest_expense.get((r.ticker, r.period_end)) for r in ratios[cover].itertuples()], index=ratios.index[cover], dtype=float)
    ratios.loc[interest.index, "reason"] = np.where(interest.isna(), "Interest expense is not in the filing data",
                                                    "Pre-tax income for 12 months is not in the filing data")
    for ticker, rules in NOT_COMPARABLE.items():
        for name, reason in rules.items():
            hit = (ratios.ticker == ticker) & (ratios.ratio == name)
            ratios.loc[hit, ["value", "year_ago"]] = np.nan
            ratios.loc[hit, "reason"] = reason
    ratios["change"] = ratios.value - ratios.year_ago
    return ratios[["ticker", "period_end", "ratio", "value", "year_ago", "change", "reason"]]
