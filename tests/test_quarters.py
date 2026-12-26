"""Quarters built from small made-up filings with answers worked out by hand."""
import pandas as pd
import pytest

from reporting.quarters import build_quarters

TAG = {"revenue": "Revenues", "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities", "assets": "Assets"}


def fact(metric, start, end, value, accession, form, filed, tag=None, rank=0):
    return ("AAA", metric, tag or TAG[metric], rank, start, end, value, accession, form, filed)


def filing(accession, form, filed, end, *flows):
    """An assets figure marks the reporting date. Flows are (metric, start, end, value)."""
    return [fact("assets", None, end, 1000, accession, form, filed)] + [fact(*f, accession, form, filed) for f in flows]


def quarters(*filings):
    frame = pd.DataFrame([row for f in filings for row in f], columns=[
        "ticker", "metric", "tag", "tag_rank", "start_date", "end_date", "value", "accession", "form", "filed"])
    for c in ("start_date", "end_date", "filed"):
        frame[c] = pd.to_datetime(frame[c])
    return build_quarters(frame).set_index(["metric", "period_end"])


def two_years(fy24_in_2025=460, h1_2024_again=210):
    """2024 quarters: 100, 110, 120, 130. 2025 quarters: 150, 160, 170, 180."""
    R, C = "revenue", "operating_cash_flow"
    return [
        filing("24q1", "10-Q", "2024-05-01", "2024-03-31", (R, "2024-01-01", "2024-03-31", 100), (C, "2024-01-01", "2024-03-31", 10)),
        filing("24q2", "10-Q", "2024-08-01", "2024-06-30", (R, "2024-04-01", "2024-06-30", 110), (R, "2024-01-01", "2024-06-30", 210),
               (C, "2024-01-01", "2024-06-30", 30)),
        filing("24q3", "10-Q", "2024-11-01", "2024-09-30", (R, "2024-07-01", "2024-09-30", 120), (R, "2024-01-01", "2024-09-30", 330),
               (C, "2024-01-01", "2024-09-30", 60)),
        filing("24k", "10-K", "2025-02-15", "2024-12-31", (R, "2024-01-01", "2024-12-31", 460), (C, "2024-01-01", "2024-12-31", 100)),
        filing("25q1", "10-Q", "2025-05-01", "2025-03-31", (R, "2025-01-01", "2025-03-31", 150), (R, "2024-01-01", "2024-03-31", 100),
               (C, "2025-01-01", "2025-03-31", 20), (C, "2024-01-01", "2024-03-31", 10)),
        filing("25q2", "10-Q", "2025-08-01", "2025-06-30", (R, "2025-04-01", "2025-06-30", 160), (R, "2024-04-01", "2024-06-30", 110),
               (R, "2025-01-01", "2025-06-30", 310), (R, "2024-01-01", "2024-06-30", h1_2024_again),
               (C, "2025-01-01", "2025-06-30", 55), (C, "2024-01-01", "2024-06-30", 30)),
        filing("25q3", "10-Q", "2025-11-01", "2025-09-30", (R, "2025-07-01", "2025-09-30", 170), (R, "2024-07-01", "2024-09-30", 120),
               (R, "2025-01-01", "2025-09-30", 480), (R, "2024-01-01", "2024-09-30", 330)),
        filing("25k", "10-K", "2026-02-15", "2025-12-31", (R, "2025-01-01", "2025-12-31", 660), (R, "2024-01-01", "2024-12-31", fy24_in_2025)),
    ]


def test_quarter_four_is_year_less_nine_months():
    row = quarters(*two_years()).loc[("revenue", "2025-12-31")]
    assert (row.value, row.prior_year, row.ttm) == (180, 130, 660)
    assert row.method == "year less nine months"


def test_cash_flow_quarter_is_the_step_in_the_year_to_date_figure():
    row = quarters(*two_years()).loc[("operating_cash_flow", "2025-06-30")]
    assert (row.value, row.prior_year) == (35, 20)


def test_twelve_months_is_year_plus_this_year_less_last_year():
    result = quarters(*two_years())
    assert result.loc[("revenue", "2025-06-30")].ttm == 460 + 310 - 210
    assert result.loc[("operating_cash_flow", "2025-06-30")].ttm == 100 + 55 - 30


def test_restated_year_leaves_quarter_four_empty():
    row = quarters(*two_years(fy24_in_2025=400)).loc[("revenue", "2025-12-31")]
    assert pd.isna(row.value) and row.ttm == 660
    assert "restated" in row.note


def test_restated_comparative_leaves_twelve_months_empty():
    row = quarters(*two_years(h1_2024_again=150)).loc[("revenue", "2025-06-30")]
    assert row.value == 160 and pd.isna(row.ttm)
    assert "restated" in row.note


def test_growth_uses_the_comparative_in_the_same_filing():
    data = two_years()
    data[4][2] = fact("revenue", "2024-01-01", "2024-03-31", 90, "25q1", "10-Q", "2025-05-01")   # was 100 when first published
    assert quarters(*data).loc[("revenue", "2025-03-31")].prior_year == 90


def test_first_filing_wins_over_a_later_one_for_the_same_date():
    again = filing("late", "10-Q", "2024-09-01", "2024-06-30", ("revenue", "2024-04-01", "2024-06-30", 999))
    assert quarters(*two_years(), again).loc[("revenue", "2024-06-30")].value == 110


def test_result_does_not_change_when_later_filings_are_removed():
    """What the report knew on a day must not depend on filings made after that day."""
    full = quarters(*two_years())
    early = quarters(*two_years()[:6])
    kept = full[full.filed <= "2025-08-01"]
    pd.testing.assert_frame_equal(kept.sort_index(), early.sort_index())


@pytest.mark.parametrize("gap", ["24q3", "24q2"])
def test_missing_filing_gives_an_empty_value_not_a_wrong_one(gap):
    result = quarters(*[f for f in two_years() if f[0][7] != gap])
    end = {"24q3": ("revenue", "2024-12-31"), "24q2": ("operating_cash_flow", "2024-09-30")}[gap]
    assert end not in result.index or pd.isna(result.loc[end].value)


@pytest.mark.parametrize("leases, expected", [(4, 24), (None, None)])
def test_interest_on_leases_is_added_or_the_sum_is_missing(monkeypatch, leases, expected):
    from reporting import quarters as module
    monkeypatch.setitem(module.EXCEPTIONS, "AAA", {"interest_on_leases": ["FinanceLeaseInterestExpense"]})
    monkeypatch.setitem(TAG, "interest_expense", "InterestExpenseDebt")
    monkeypatch.setitem(TAG, "interest_on_leases", "FinanceLeaseInterestExpense")
    lines = [("interest_expense", "2024-01-01", "2024-03-31", 20)]
    lines += [("interest_on_leases", "2024-01-01", "2024-03-31", leases)] if leases else []
    result = quarters(filing("24q1", "10-Q", "2024-05-01", "2024-03-31", *lines))
    if expected:
        assert result.loc[("interest_expense", "2024-03-31")].value == expected
    else:
        assert ("interest_expense", "2024-03-31") not in result.index


def test_calculated_quarter_four_equals_the_one_some_companies_print():
    """A check against the filings themselves: a few 10-Ks also print the fourth quarter. It was not used in the calculation."""
    from reporting import sources
    from reporting.config import RAW
    if not (RAW / "AAPL.json").exists():
        pytest.skip("Run a download first")
    facts = sources.read_facts()
    days = (facts.end_date - facts.start_date).dt.days
    printed = facts[(facts.form == "10-K") & days.between(75, 125) & facts.metric.isin(["revenue", "net_income", "operating_income"])]
    result = build_quarters(facts)
    calculated = result[result.method == "year less nine months"].dropna(subset=["value"])
    both = calculated.merge(printed.rename(columns={"end_date": "period_end", "value": "printed"})[
        ["ticker", "metric", "period_end", "tag", "accession", "printed"]], on=["ticker", "metric", "period_end", "tag", "accession"])
    assert len(both) >= 30
    assert ((both.value - both.printed).abs() <= 1e6).all(), both[(both.value - both.printed).abs() > 1e6].to_string()     # rounding to $1m
