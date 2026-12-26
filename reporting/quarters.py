"""Turn SEC filings into clean quarters.

Why this step is needed
- A 10-Q gives the quarter for the income statement, but only year-to-date cash flow.
- A 10-K gives the full year only, so quarter 4 = full year less the first nine months.
- Companies change past figures. Growth is therefore measured against the comparative printed in the
  same filing, not against the number first published a year ago.
- If figures were restated in between, a subtraction would mix two versions of the accounts.
  The result is then left empty with a note, instead of showing a wrong number.
"""
import pandas as pd

from .config import BALANCES, EXCEPTIONS, FLOWS

RESTATED = 0.01           # a change of more than 1% counts as restated
QUARTER_DAYS = (75, 125)  # Costco has 12-week quarters and a 16 or 17-week fourth quarter
YEAR_DAYS = (350, 380)
NOTHING = (None, None)

COLUMNS = ["ticker", "period_end", "metric", "value", "prior_year", "ttm", "method", "note", "tag",
           "accession", "form", "filed", "quarter_days", "prior_quarter_days"]


def _between(days, limits):
    return limits[0] <= days <= limits[1]


def _differs(new, old):
    return new is not None and old is not None and abs(new - old) > RESTATED * max(abs(old), 1)


def _subtract(whole, part):
    return None if whole is None or part is None else whole - part


def _add_lease_interest(debt, leases):
    """Two interest lines of one company become one. If one of them is missing, the sum is missing too."""
    sums = [None if a is None or b is None else a + b for a, b in zip(debt[:3], leases[:3])]     # value, prior year, 12 months
    return (*sums, debt[3], debt[4] or leases[4], f"{debt[5]} + {leases[5]}")


def total_debt(parts):
    """All borrowings on the balance sheet, or None when the long-term or the short-term part is missing.

    Short-term debt can be one line or two. When a company files only one of the two lines, that line is used alone:
    companies leave out a line that is zero, and the filing data does not say so.
    """
    long = parts.get("debt_long")
    short = parts.get("debt_current")
    if short is None:
        pieces = [parts[p] for p in ("debt_short", "debt_long_current") if parts.get(p) is not None]
        short = sum(pieces) if pieces else None
    return None if long is None or short is None else long + short


class Filing:
    """The figures of one filing, looked up by metric and period."""

    def __init__(self, rows, period_end):
        first = rows.iloc[0]
        self.accession, self.form, self.filed = first.accession, first.form, first.filed
        self.end = period_end
        self.is_annual = self.form == "10-K"
        self.data = {}   # (metric, start, end) -> {item name: value}, best item name first
        for r in rows.sort_values("tag_rank").itertuples():
            start = None if pd.isna(r.start_date) else r.start_date
            self.data.setdefault((r.metric, start, r.end_date), {}).setdefault(r.tag, r.value)
        spans = [(end - start).days for (_, start, end) in self.data
                 if start is not None and end == period_end and (end - start).days <= YEAR_DAYS[1]]
        self.length = max(spans) if spans else None   # days from the start of the financial year
        self.start = period_end - pd.Timedelta(days=self.length) if spans else None
        ends = {e for (_, s, e) in self.data if s is not None and _between((period_end - e).days, (357, 373))}
        self.year_ago = max(ends) if ends else None

    def flow(self, metric, end, limits, tag=None):
        """(value, item name) for a period ending on a date, with a length in days within the limits."""
        for (m, start, e), found in self.data.items():
            if m == metric and e == end and start is not None and _between((e - start).days, limits):
                if tag is None:
                    return next(iter(found.values())), next(iter(found))
                if tag in found:
                    return found[tag], tag
        return NOTHING

    def ytd(self, metric, tag=None):
        return NOTHING if self.length is None else self.flow(metric, self.end, (self.length - 3, self.length + 3), tag)

    def ytd_year_ago(self, metric, tag=None):
        if self.length is None or self.year_ago is None:
            return NOTHING
        return self.flow(metric, self.year_ago, (self.length - 9, self.length + 9), tag)

    def balance(self, metric):
        found = self.data.get((metric, None, self.end))
        return (next(iter(found.values())), next(iter(found))) if found else NOTHING

    def days(self, end):
        spans = [(e - s).days for (_, s, e) in self.data
                 if s is not None and e == end and _between((e - s).days, QUARTER_DAYS)]
        return max(spans) if spans else None


def _filings(facts):
    """First filing for each reporting date, in date order."""
    chosen = {}
    for _, rows in facts.groupby("accession"):
        balance_dates = rows.loc[rows.metric == "assets", "end_date"]
        if balance_dates.empty:
            continue
        end = balance_dates.max()
        if end not in chosen or rows.filed.iloc[0] < chosen[end].filed:
            chosen[end] = Filing(rows, end)
    return [chosen[end] for end in sorted(chosen)]


def _restated_this_year(filing, previous):
    """True when the quarter printed in a filing does not equal year to date less the previous year to date."""
    for metric in ("revenue", "pretax_income"):
        quarter, tag = filing.flow(metric, filing.end, QUARTER_DAYS)
        if quarter is not None and _differs(_subtract(filing.ytd(metric, tag)[0], previous.ytd(metric, tag)[0]), quarter):
            return True
    return False


def _annual_flow(metric, filing, previous, last_annual):
    """Quarter 4 and the full year, from a 10-K."""
    method = "year less nine months"
    year, tag = filing.ytd(metric)
    if previous is None:
        return None, None, year, method, None, tag
    nine, nine_tag = previous.ytd(metric)
    if nine_tag is not None and filing.ytd(metric, nine_tag)[0] is not None:
        year, tag = filing.ytd(metric, nine_tag)      # use the same item in both filings
    if year is None or nine is None:
        note = None if nine is None else "Not reported in the 10-K under a known item name"
        return None, None, year, method, note, tag
    if tag != nine_tag:
        return None, None, year, method, "Item name changed between filings", tag
    year_old = filing.ytd_year_ago(metric, tag)[0]
    if last_annual is not None and _differs(year_old, last_annual.ytd(metric, tag)[0]):
        return None, None, year, method, "Accounts restated in the 10-K, so quarter 4 cannot be separated", tag
    return year - nine, _subtract(year_old, previous.ytd_year_ago(metric, tag)[0]), year, method, None, tag


def _quarter_flow(metric, filing, previous, last_annual, year_ago_filing, restated):
    """Quarters 1 to 3, from a 10-Q."""
    method, note = "as reported", None
    value, tag = filing.flow(metric, filing.end, QUARTER_DAYS)
    prior = filing.flow(metric, filing.year_ago, QUARTER_DAYS, tag)[0] if filing.year_ago is not None else None
    ytd, ytd_tag = filing.ytd(metric, tag)
    tag = tag or ytd_tag
    ytd_old = filing.ytd_year_ago(metric, tag)[0]

    if value is None and ytd is not None and previous is not None:   # cash flow: subtract the previous year to date
        method = "year to date less previous"
        if restated:
            note = "Accounts restated during the year, so the quarter cannot be separated"
        else:
            value = _subtract(ytd, previous.ytd(metric, tag)[0])
            prior = _subtract(ytd_old, previous.ytd_year_ago(metric, tag)[0])

    ttm = None   # last 12 months = last full year + this year to date - last year to date
    if last_annual is not None and None not in (ytd, ytd_old):
        year, year_tag = last_annual.ytd(metric, tag)
        published = year_ago_filing.ytd(metric)[0] if year_ago_filing is not None else None
        if year is None and published is not None and not _differs(ytd_old, published):
            year, year_tag = last_annual.ytd(metric)  # item renamed, but last year's figure is unchanged
        if _differs(ytd_old, published):
            note = note or "Last year restated since the 10-K, so no 12-month figure"
        elif year is None:
            note = note or "Item name changed since the 10-K, so no 12-month figure"
        else:
            ttm = year + ytd - ytd_old
    return value, prior, ttm, method, note, tag


def build_quarters(facts):
    """One row per company, quarter and metric.

    Every figure comes from filings made on or before its own "filed" date, so keeping only the rows with
    filed <= a given day shows exactly what was known on that day.
    """
    out = []
    for ticker, rows in facts.groupby("ticker"):
        filings = _filings(rows)
        by_end = {f.end: f for f in filings}
        before = last_annual = None
        for filing in filings:
            same_year = (before is not None and before.start is not None and filing.start is not None
                         and not before.is_annual and abs((before.start - filing.start).days) <= 7)
            # Only the quarter directly before may be subtracted. With a filing missing, the step would cover two quarters.
            next_to_it = same_year and _between((filing.end - before.end).days, QUARTER_DAYS)
            previous = before if next_to_it else None
            restated = previous is not None and not filing.is_annual and _restated_this_year(filing, previous)
            if filing.is_annual:
                days = (filing.end - previous.end).days if previous else None
                old_days = ((filing.year_ago - previous.year_ago).days
                            if previous and filing.year_ago is not None and previous.year_ago is not None else None)
            else:
                days = filing.days(filing.end)
                old_days = filing.days(filing.year_ago) if filing.year_ago is not None else None
            base = (filing.accession, filing.form, filing.filed, days, old_days)
            annual = last_annual if last_annual and (filing.end - last_annual.end).days <= YEAR_DAYS[1] else None

            flows = {}
            for metric in FLOWS:
                if filing.is_annual:
                    flows[metric] = _annual_flow(metric, filing, previous, annual)
                else:
                    flows[metric] = _quarter_flow(metric, filing, previous, annual, by_end.get(filing.year_ago), restated)
            if "interest_on_leases" in EXCEPTIONS.get(ticker, {}):
                flows["interest_expense"] = _add_lease_interest(flows["interest_expense"], flows["interest_on_leases"])
            for metric, (value, prior, ttm, method, note, tag) in flows.items():
                if value is not None or ttm is not None or note:
                    out.append((ticker, filing.end, metric, value, prior, ttm, method, note, tag, *base))
            balances = {metric: filing.balance(metric) for metric in BALANCES}
            for metric, (value, tag) in balances.items():
                if value is not None:
                    out.append((ticker, filing.end, metric, value, None, None, "as reported", None, tag, *base))
            debt = total_debt({metric: value for metric, (value, _) in balances.items()})
            if debt is not None:
                out.append((ticker, filing.end, "total_debt", debt, None, None, "sum of the debt lines", None, None, *base))
            before = filing
            if filing.is_annual:
                last_annual = filing
    quarters = pd.DataFrame(out, columns=COLUMNS)
    for column in ("value", "prior_year", "ttm", "quarter_days", "prior_quarter_days"):
        quarters[column] = pd.to_numeric(quarters[column])
    return quarters
