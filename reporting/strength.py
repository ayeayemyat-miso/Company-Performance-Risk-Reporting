"""Financial Strength Score, 0 to 100. The rules and the reason for each are in config/strength.yaml.

A missing figure stays missing: the area shows "not enough data" and is left out of the average.
Below the minimum weight there is no score at all.
"""
import numpy as np
import pandas as pd

from .config import NOT_COMPARABLE, STRENGTH

AREAS = STRENGTH["areas"]
STRONG, WEAK = 75, 40      # an area at or above / at or below these points is named as a reason
WORDS = {"leverage": "debt is {v:.0%} of debt plus equity", "cash_flow": "a year of cash flow covers {v:.0%} of debt",
         "profitability": "profit is {v:.0%} of assets", "interest_cover": "profit covers interest {v:.1f} times",
         "liquidity": "current assets are {v:.2f} times current liabilities"}


USED_INSTEAD = "Operating income is used, because pre-tax income or interest is not in the data"


def points(value, weak, strong):
    """0 at the weak limit, 100 at the strong limit, a straight line in between."""
    if value is None or pd.isna(value):
        return np.nan
    return 100 * min(1.0, max(0.0, (value - weak) / (strong - weak)))


def measures(f):
    """{area: (measure, fixed points, reason)} for one company and quarter. `f` holds the figures, NaN when missing."""
    nan = np.nan
    # Profit before interest and tax. Two companies publish only net interest: adding it back gives profit without interest income.
    profit = f["pretax_income"] + (f["interest_expense"] if pd.notna(f["interest_expense"]) else f["net_interest"])
    instead = None
    if pd.isna(profit) and pd.notna(f["operating_income"]):
        profit, instead = f["operating_income"], USED_INSTEAD
    debt, equity, cash, interest = f["total_debt"], f["total_equity"], f["operating_cash_flow"], f["interest_expense"]
    no_debt = "Total debt cannot be read from the filing data"
    no_year = "No reliable 12-month figure"

    if pd.isna(debt) or pd.isna(equity):
        leverage = (nan, nan, no_debt)
    elif equity <= 0:
        leverage = (nan, 0.0 if debt > 0 else nan, "Equity is zero or negative")
    else:
        leverage = (debt / (debt + equity), nan, None)

    if pd.isna(debt) or pd.isna(cash):
        cash_flow = (nan, nan, no_debt if pd.isna(debt) else no_year)
    elif debt == 0:
        cash_flow = (nan, 100.0 if cash > 0 else 0.0, "No debt")
    else:
        cash_flow = (cash / debt, nan, None)

    profitability = (profit / f["assets"], nan, instead if pd.notna(profit) else no_year)
    if pd.isna(profit) or pd.isna(interest) or interest <= 0:
        in_quarter = pd.notna(f["interest_quarter"]) or pd.notna(interest)
        cover = (nan, nan, no_year if in_quarter else "Interest expense is not in the filing data")
    else:
        cover = (profit / interest, nan, instead)
    liquidity = f["current_assets"] / f["current_liabilities"]
    return {"leverage": leverage, "cash_flow": cash_flow, "profitability": profitability, "interest_cover": cover,
            "liquidity": (liquidity, nan, None if pd.notna(liquidity) else "Not in the filing data")}


def total(area_points):
    """(score, weight used). `area_points` is {area: points}, NaN when there is not enough data."""
    known = [(a["weight"], area_points[a["code"]]) for a in AREAS if pd.notna(area_points[a["code"]])]
    weight = float(sum(w for w, _ in known))
    if weight < STRENGTH["minimum_weight"]:
        return np.nan, weight
    return sum(w * p for w, p in known) / weight, weight


def build_strength(quarters):
    """Two tables: points per area, and the score with its reasons."""
    index = ["ticker", "period_end"]
    now = quarters.pivot(index=index, columns="metric", values="value")
    year = quarters.pivot(index=index, columns="metric", values="ttm")
    figures = pd.concat([now.reindex(columns=["assets", "total_equity", "total_debt", "current_assets", "current_liabilities"]),
                         year.reindex(columns=["pretax_income", "interest_expense", "net_interest", "operating_income", "operating_cash_flow"]),
                         now.reindex(columns=["interest_expense"]).set_axis(["interest_quarter"], axis=1)], axis=1)
    area_rows, score_rows = [], []
    for (ticker, end), f in figures.iterrows():
        found, strong, weak, missing, by_area = measures(f), [], [], [], {}
        for a in AREAS:
            value, fixed, reason = found[a["code"]]
            if a["code"] == "interest_cover" and pd.isna(value):
                reason = NOT_COMPARABLE.get(ticker, {}).get("interest_cover_ttm", reason)
            p = fixed if pd.notna(fixed) else points(value, a["weak"], a["strong"])
            by_area[a["code"]] = p
            area_rows.append((ticker, end, a["code"], value, p, reason))
            if pd.isna(p):
                missing.append(f"{a['label']}: {reason[0].lower() + reason[1:]}")
            elif p >= STRONG or p <= WEAK:
                words = WORDS[a["code"]].format(v=value) if pd.notna(value) else reason.lower()
                (strong if p >= STRONG else weak).append(words.replace("profit", "operating income", 1) if reason == USED_INSTEAD else words)
        score, weight = total(by_area)
        score_rows.append((ticker, end, score, weight, *("; ".join(t) or None for t in (strong, weak, missing))))
    return (pd.DataFrame(area_rows, columns=[*index, "area", "measure", "points", "reason"]),
            pd.DataFrame(score_rows, columns=[*index, "score", "weight_used", "strong_text", "weak_text", "missing_text"]))


def rule_table():
    return pd.DataFrame([{"area": a["code"], **{k: a[k] for k in ("label", "measure", "unit", "weight", "weak", "strong")}} for a in AREAS])
