"""Plain sentences built from the numbers by fixed rules. No AI, so every word can be traced to a figure."""
import pandas as pd


def money(value):
    size = abs(value)
    return f"${size / 1e9:,.1f}bn" if size >= 1e9 else f"${size / 1e6:,.0f}m"


def _direction(value, up, down, flat, limit):
    return flat if abs(value) < limit else (up if value > 0 else down)


def company_comment(row):
    """What happened to revenue and profit, and whether growth or margin explains it."""
    if pd.isna(row.revenue_growth):
        return "Growth cannot be shown because last year's comparative is not available."
    way = _direction(row.revenue_growth, "rose", "fell", "was flat", 0.0005)
    text = f"Revenue {way}" + ("" if way == "was flat" else f" {abs(row.revenue_growth):.1%}") + f" to {money(row.revenue)}. "
    if pd.isna(row.profit_change):
        return text + "Profit cannot be compared with last year."
    line = row.profit_line
    if row.profit_change == 0:
        return text + f"{line} did not change."
    text += f"{line} {'rose' if row.profit_change > 0 else 'fell'} {money(row.profit_change)}: "
    parts = [f"{name} {'added' if effect > 0 else 'took away'} {money(effect)}"
             for name, effect in (("sales growth" if row.revenue_growth > 0 else "lower sales", row.growth_effect),
                                  ("a higher margin" if row.margin_effect > 0 else "a lower margin", row.margin_effect))]
    return text + " and ".join(parts) + "." + _calendar(row)


def _calendar(row):
    """An extra week changes growth without any change in the business, so it is said next to the growth."""
    days, before = getattr(row, "quarter_days", None), getattr(row, "prior_quarter_days", None)
    if pd.isna(days) or pd.isna(before) or abs(days - before) <= 5:
        return ""
    return f" Not like for like: this quarter has {days:.0f} days, last year's had {before:.0f}."


def headline(companies, portfolio, checks):
    """The short summary used in the workbook and in the approval message."""
    grew = int((companies.revenue_growth > 0).sum())
    known = int(companies.revenue_growth.notna().sum())
    flagged = companies[companies.high_alerts > 0]
    usd = portfolio.set_index("currency").loc["USD"]
    lines = [f"Revenue grew at {grew} of {known} companies in their latest quarter.",
             f"{int((companies.high_alerts + companies.medium_alerts > 0).sum())} companies are on the review list, "
             f"{len(flagged)} with a high alert" + (f": {', '.join(flagged.name)}." if len(flagged) else "."),
             f"The equal-weight portfolio returned {usd.return_1m:+.1%} in the month (US dollars). "
             f"One-day 95% VaR is {usd.var_95_1d:.2%}. In the last {int(usd.var_days)} days the loss was larger than the VaR of the evening "
             f"before on {int(usd.var_breaches)} days ({0.05 * usd.var_days:.1f} expected).",
             f"Data checks: {(checks.status == 'pass').sum()} passed, {(checks.status == 'warning').sum()} warnings, "
             f"{(checks.status == 'fail').sum()} failed."]
    return lines
