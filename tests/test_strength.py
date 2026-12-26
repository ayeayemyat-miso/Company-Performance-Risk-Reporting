"""The Financial Strength Score, checked against numbers worked out by hand."""
import numpy as np
import pandas as pd
import pytest

from reporting.quarters import total_debt
from reporting.strength import AREAS, build_strength, points

END = pd.Timestamp("2025-12-31")
# debt 400, equity 600, so leverage 40%. Cash 110 / debt 400 = 27.5%. Profit 72 + 8 = 80. 80 / assets 1000 = 8%. 80 / 8 = 10 times.
FIGURES = {"assets": (1000, None), "total_equity": (600, None), "total_debt": (400, None), "current_assets": (250, None),
           "current_liabilities": (200, None), "pretax_income": (18, 72), "interest_expense": (2, 8), "operating_income": (19, 75),
           "operating_cash_flow": (30, 110)}


def score(**changes):
    figures = {**FIGURES, **changes}
    rows = [("AAA", END, m, *v) for m, v in figures.items() if v is not None]
    areas, total = build_strength(pd.DataFrame(rows, columns=["ticker", "period_end", "metric", "value", "ttm"]).astype({"value": float, "ttm": float}))
    return areas.set_index("area"), total.iloc[0]


def test_weights_add_up_to_100():
    assert sum(a["weight"] for a in AREAS) == 100


@pytest.mark.parametrize("value, weak, strong, expected", [
    (0.45, 0.80, 0.10, 50), (0.90, 0.80, 0.10, 0), (0.05, 0.80, 0.10, 100),     # lower is better
    (8, 1, 15, 50), (0.5, 1, 15, 0), (-4, 1, 15, 0), (99, 1, 15, 100)])          # higher is better
def test_points(value, weak, strong, expected):
    assert points(value, weak, strong) == pytest.approx(expected)


def test_score_by_hand():
    areas, total = score()
    by_hand = {"leverage": (0.80 - 0.40) / 0.70 * 100,       # 57.14
               "cash_flow": (0.275 - 0.05) / 0.45 * 100,     # 50
               "profitability": 0.08 / 0.20 * 100,           # 40
               "interest_cover": (10 - 1) / 14 * 100,        # 64.29
               "liquidity": (1.25 - 0.5) / 1.5 * 100}        # 50
    for area, expected in by_hand.items():
        assert areas.points[area] == pytest.approx(expected)
    # 0.25 x 57.14 + 0.25 x 50 + 0.20 x 40 + 0.20 x 64.29 + 0.10 x 50 = 52.64
    assert total.score == pytest.approx(52.642857) and total.weight_used == 100
    assert "8% of assets" in total.weak_text


def test_missing_interest_leaves_the_area_out():
    areas, total = score(interest_expense=None)
    assert np.isnan(areas.points["interest_cover"]) and "not in the filing data" in areas.reason["interest_cover"]
    # profit falls back to operating income: 75 / 1000 = 7.5% = 37.5 points. (14.286 + 12.5 + 7.5 + 5) / 0.80 = 49.11
    assert total.score == pytest.approx(49.107143) and total.weight_used == 80
    assert "Interest cover" in total.missing_text


def test_net_interest_gives_profit_but_no_interest_cover():
    areas, total = score(interest_expense=None, net_interest=(1, 5))
    assert areas.measure["profitability"] == pytest.approx(77 / 1000)       # 72 + 5
    assert np.isnan(areas.points["interest_cover"]) and total.weight_used == 80


def test_operating_income_is_named_when_it_is_used_instead():
    areas, total = score(pretax_income=None)
    assert areas.measure["interest_cover"] == pytest.approx(75 / 8) and "Operating income is used" in areas.reason["interest_cover"]
    assert "operating income is 8% of assets" in total.weak_text


def test_missing_debt_gives_no_score():
    areas, total = score(total_debt=None)
    assert np.isnan(total.score) and total.weight_used == 50
    assert areas.points[["leverage", "cash_flow"]].isna().all()


def test_restated_year_is_named_as_the_reason():
    areas, total = score(interest_expense=(2, None), pretax_income=(18, None), operating_income=(19, None))
    assert areas.reason["interest_cover"] == "No reliable 12-month figure" and np.isnan(total.score)


def test_negative_equity_is_the_weakest_leverage():
    areas, total = score(total_equity=(-50, None))
    assert areas.points["leverage"] == 0 and "negative" in areas.reason["leverage"]
    assert total.score == pytest.approx(52.642857 - 0.25 * 57.142857) and "negative" in total.weak_text


def test_loss_gets_no_points():
    areas, _ = score(pretax_income=(-40, -100))
    assert areas.points["profitability"] == 0 and areas.points["interest_cover"] == 0


def test_no_debt():
    assert score(total_debt=(0, None))[0].points[["leverage", "cash_flow"]].tolist() == [100, 100]
    assert score(total_debt=(0, None), operating_cash_flow=(-5, -20))[0].points["cash_flow"] == 0


@pytest.mark.parametrize("parts, expected", [
    ({"debt_long": 100, "debt_current": 30, "debt_short": 20, "debt_long_current": 10}, 130),   # not counted twice
    ({"debt_long": 100, "debt_short": 20, "debt_long_current": 10}, 130),
    ({"debt_long": 100, "debt_long_current": 0}, 100),
    ({"debt_long": 100}, None), ({"debt_current": 30}, None), ({}, None)])                      # missing is not zero
def test_total_debt(parts, expected):
    assert total_debt(parts) == expected


def test_rating_comparison_keeps_every_notch():
    from tools.compare_ratings import compare
    table, rho = compare({"A": 90, "B": 80, "C": 70, "D": 60}, {"A": "AA+", "B": "AA", "C": "AA-", "D": "A+"})
    assert rho == pytest.approx(1) and table.notch.tolist() == [1, 2, 3, 4]
    # one swap of neighbours in four: 1 - 6 x 2 / (4 x 15) = 0.8
    assert compare({"A": 90, "B": 80, "C": 70, "D": 60}, {"A": "AA", "B": "AA+", "C": "AA-", "D": "A+"})[1] == pytest.approx(0.8)
    # no rating found means the company is left out, not guessed
    assert len(compare({"A": 90, "B": 80, "C": 70}, {"A": "AAA", "B": "A"})[0]) == 2


def test_estimated_rating_from_interest_cover():
    from tools.compare_ratings import ROOT, estimate, yaml
    table = yaml.safe_load((ROOT / "config/estimated_ratings.yaml").read_text(encoding="utf-8"))["lowest_cover"]
    assert [estimate(c, table) for c in (8.5, 8.49, 3, 2.99, 0.1, -5)] == ["AAA", "AA", "A-", "BBB", "D", "D"]
    assert estimate(float("nan"), table) is None
