"""The monthly Excel pack. Ratios are live formulas on the Data sheet, checked against Python."""
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.worksheet.pagebreak import Break

from .commentary import company_comment, headline
from .formula_values import save_with_values
from .ratios import RATIOS
from .strength import AREAS
from .config import STRENGTH

NAVY, TEAL, PALE, INPUT = "17324D", "1F7A8C", "EAF1F4", "1F4FBF"
RED, AMBER, GREEN = "F8D7DA", "FFF0C9", "DDF0E3"
THIN = Border(bottom=Side(style="thin", color="D5DEE3"))
PCT, X, USD_M, PTS = "0.0%;[Red]-0.0%", "0.00", "#,##0;[Red]-#,##0", '+0.0" pts";[Red]-0.0" pts"'

# Data sheet columns: (heading, source, metric). value = quarter, prior_year, ttm, year_ago_balance
INPUTS = [("Revenue", "value", "revenue"), ("Revenue last year", "prior_year", "revenue"),
          ("Cost of sales", "value", "cost_of_sales"), ("Gross profit", "value", "gross_profit"),
          ("Operating income", "value", "operating_income"), ("Operating income last year", "prior_year", "operating_income"),
          ("Pre-tax income", "value", "pretax_income"), ("Pre-tax income last year", "prior_year", "pretax_income"),
          ("Net income", "value", "net_income"),
          ("Revenue 12m", "ttm", "revenue"), ("Pre-tax income 12m", "ttm", "pretax_income"),
          ("Interest expense 12m", "ttm", "interest_expense"), ("Operating cash flow 12m", "ttm", "operating_cash_flow"),
          ("Total profit 12m", "ttm", "total_profit"),
          ("Current assets", "value", "current_assets"), ("Current liabilities", "value", "current_liabilities"),
          ("Total assets", "value", "assets"), ("Total equity", "value", "total_equity"),
          ("Total equity a year ago", "equity_year_ago", "total_equity"),
          ("Total debt", "value", "total_debt"), ("Operating income 12m", "ttm", "operating_income"),
          ("Net interest 12m", "ttm", "net_interest")]
FIRST = 5   # first company row on every sheet
COL = {heading: L(i) for i, (heading, _, _) in enumerate(INPUTS, start=4)}


def _lines(text, letters):
    """Lines a wrapped text needs when about `letters` letters fit on one line."""
    return max(1, -(-len(text) // letters))


def _title(ws, title, subtitle, widths):
    ws.sheet_view.showGridLines = False
    ws["A1"], ws["A2"] = title, subtitle
    ws["A1"].font = Font(size=16, bold=True, color=NAVY)
    ws["A2"].font = Font(size=10, italic=True, color="5B6B75")
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[L(i)].width = width


def _header(ws, row, names):
    for i, name in enumerate(names, start=1):
        cell = ws.cell(row, i, name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left" if i <= 2 else "center")
    ws.row_dimensions[row].height = 34


def _write(ws, row, values, formats=()):
    for i, value in enumerate(values, start=1):
        cell = ws.cell(row, i, None if value != value else value)   # NaN becomes an empty cell
        cell.border = THIN
        is_text = isinstance(value, str) and not value.startswith("=")
        cell.alignment = Alignment(vertical="top", wrap_text=is_text, indent=1 if is_text and i > 1 else 0)
        if i <= len(formats) and formats[i - 1]:
            cell.number_format = formats[i - 1]


def _page(ws, freeze=None, landscape=True):
    ws.freeze_panes = freeze
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddFooter.center.text = "Page &P of &N"


def _ratio_formulas(row):
    """Excel formulas for one company, written on the Data sheet row with the same number."""
    def d(name):
        return f"Data!{COL[name]}{row}"

    def divide(top, bottom, *needed):
        blanks = "".join(f',{d(n)}=""' for n in needed)
        return f'=IF(OR({d(bottom)}=""{blanks}),"",IF({d(bottom)}>0,{top}/{d(bottom)},""))'

    gross = f'IF({d("Gross profit")}<>"",{d("Gross profit")},{d("Revenue")}-{d("Cost of sales")})'
    equity = f'AVERAGE({d("Total equity")},{d("Total equity a year ago")})'
    return {
        "revenue_growth_yoy": divide(f'({d("Revenue")}-{d("Revenue last year")})', "Revenue last year", "Revenue"),
        "gross_margin": f'=IF(OR({d("Revenue")}="",AND({d("Gross profit")}="",{d("Cost of sales")}="")),"",{gross}/{d("Revenue")})',
        "operating_margin": divide(d("Operating income"), "Revenue", "Operating income"),
        "pretax_margin": divide(d("Pre-tax income"), "Revenue", "Pre-tax income"),
        "net_margin": divide(d("Net income"), "Revenue", "Net income"),
        "return_on_equity_ttm": f'=IF(OR({d("Total profit 12m")}="",{d("Total equity")}="",{d("Total equity a year ago")}=""),"",'
                                f'IF({equity}>0,{d("Total profit 12m")}/{equity},""))',
        "cash_flow_margin_ttm": divide(d("Operating cash flow 12m"), "Revenue 12m", "Operating cash flow 12m"),
        "current_ratio": divide(d("Current assets"), "Current liabilities", "Current assets"),
        "liabilities_to_equity": divide(f'({d("Total assets")}-{d("Total equity")})', "Total equity", "Total assets"),
        "interest_cover_ttm": divide(f'({d("Pre-tax income 12m")}+{d("Interest expense 12m")})', "Interest expense 12m", "Pre-tax income 12m"),
    }


def _strength_formulas(row):
    """The five measures of the strength score, from the Data sheet."""
    def d(name):
        return f"Data!{COL[name]}{row}"

    debt, equity, assets, interest = d("Total debt"), d("Total equity"), d("Total assets"), d("Interest expense 12m")
    pretax, operating, cash = d("Pre-tax income 12m"), d("Operating income 12m"), d("Operating cash flow 12m")
    net = d("Net interest 12m")
    no_interest = f'AND({interest}="",{net}="")'
    profit = f'IF(OR({pretax}="",{no_interest}),{operating},{pretax}+IF({interest}="",{net},{interest}))'
    no_profit = f'AND(OR({pretax}="",{no_interest}),{operating}="")'
    return {
        "leverage": f'=IF(OR({debt}="",{equity}=""),"",IF({equity}>0,{debt}/({debt}+{equity}),1))',
        "cash_flow": f'=IF(OR({debt}="",{cash}=""),"",IF({debt}>0,{cash}/{debt},IF({cash}>0,1,0)))',
        "profitability": f'=IF({no_profit},"",{profit}/{assets})',
        "interest_cover": f'=IF(OR({interest}="",{no_profit}),"",IF({interest}>0,{profit}/{interest},""))',
        "liquidity": f'=IF(OR({d("Current assets")}="",{d("Current liabilities")}=""),"",{d("Current assets")}/{d("Current liabilities")})',
    }


def _strength_sheet(wb, label, companies, strength):
    """Rules on top, one row per company below. Points and score are live formulas. Returns {ticker: score cell}."""
    ws = wb.create_sheet("Financial strength")
    n = len(AREAS)
    _title(ws, f"Financial Strength Score: {label}",
           "0 = weak, 100 = strong. My own rules (config/strength.yaml). Not a credit rating, not a default probability, not investment advice.",
           [24, 9, 9, 9, 9] + [12] * (2 * n) + [46, 46])
    _header(ws, 4, ["Rules", "", "", "", ""] + [a["measure"] for a in AREAS] + [a["label"] for a in AREAS])
    ws.row_dimensions[4].height = 92
    for r, (name, key) in enumerate((("Weight, of 100", "weight"), ("0 points at", "weak"), ("100 points at", "strong")), start=5):
        _write(ws, r, [name, "", "", "", ""] + [a[key] if key != "weight" else "" for a in AREAS] + [a[key] if key == "weight" else "" for a in AREAS],
               [None] * 5 + ["0%" if a["unit"] == "pct" else "0.0" for a in AREAS] + ["0"] * n)
        for i in range(6, 6 + 2 * n):
            ws.cell(r, i).font = Font(color=INPUT)
    head = 9
    _header(ws, head, ["Company", "Score", "Year ago", "Change", "Weight with data"] + [a["label"] for a in AREAS]
            + [f"{a['label']} points" for a in AREAS] + ["Strong points", "Weak points and missing data"])
    ws.row_dimensions[head].height = 48
    texts = ["strong_text", "weak_text", "missing_text"]
    strength = strength.assign(**{c: strength[c].astype(object).where(strength[c].notna(), None) for c in texts})
    by_ticker, cells = strength.set_index("ticker"), {}
    p1, p2 = L(6 + n), L(5 + 2 * n)
    for i, r in enumerate(companies.itertuples()):
        k, row, measure = by_ticker.loc[r.ticker], head + 1 + i, _strength_formulas(FIRST + i)
        text = "; ".join(t for t in (k.weak_text, f"No data: {k.missing_text}" if k.missing_text else None) if t)
        points = [f'=IF({L(6 + j)}{row}="","",100*MIN(1,MAX(0,({L(6 + j)}{row}-{L(6 + j)}$6)/({L(6 + j)}$7-{L(6 + j)}$6))))' for j in range(n)]
        _write(ws, row, [r.name, f'=IF(E{row}<{STRENGTH["minimum_weight"]},"no score",SUMPRODUCT({p1}$5:{p2}$5,{p1}{row}:{p2}{row})/E{row})',
                         k.score_year_ago, f'=IF(AND(ISNUMBER(B{row}),ISNUMBER(C{row})),ROUND(B{row},0)-ROUND(C{row},0),"")',
                         f"=SUMPRODUCT({p1}$5:{p2}$5,--ISNUMBER({p1}{row}:{p2}{row}))"]
               + [measure[a["code"]] for a in AREAS] + points + [k.strong_text, text],
               [None, "0", "0", "+0;[Red]-0;0", "0"] + [PCT if a["unit"] == "pct" else "0.0" for a in AREAS] + ["0"] * n)
        ws.cell(row, 2).font = Font(bold=True)
        longest = max(len(text), len(k.strong_text or ""))
        ws.row_dimensions[row].height = 16 * max(1, -(-longest // 42))       # about 42 letters fit on a line
        cells[r.ticker] = f"'Financial strength'!B{row}"
    note = head + len(companies) + 2
    ws.cell(note, 1, f"No score below {STRENGTH['minimum_weight']} of 100 weight with data. A missing area is left out of the average, never filled with a guess. "
                     "An empty year-ago score means too little data in that quarter. Finance leases are not counted as debt when a company shows them separately.").font = Font(italic=True, color="5B6B75")
    _page(ws, f"B{head + 1}")
    return cells


def build_workbook(path, month, run_id, companies, inputs, ratios, risk, portfolio, history, alerts, checks, positions, strength):
    """All tables are for one report month. `companies` sets the row order used on every sheet."""
    wb = Workbook()
    label = f"{month:%B %Y}"
    names = list(companies.name)
    row_of = {t: FIRST + i for i, t in enumerate(companies.ticker)}
    last = FIRST + len(companies) - 1

    # 1 Summary
    ws = wb.active
    ws.title = "Summary"
    _title(ws, f"Company Performance and Risk Report: {label}",
           "20 US-listed companies. Accounts: SEC filings. Prices: Yahoo Finance. Educational project, not investment advice.",
           [24, 20, 13, 13, 13, 62])
    row = 4
    for line in headline(companies, portfolio, checks):
        ws.cell(row, 1, "•  " + line).alignment = Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
        ws.row_dimensions[row].height = 2 + 15 * _lines(line, 125)
        row += 1
    row += 1
    _header(ws, row, ["Company", "Sector", "Revenue growth", "Profit margin", "Alerts", "Why it is on the review list"])
    listed = companies[companies.high_alerts + companies.medium_alerts > 0].sort_values(
        ["high_alerts", "medium_alerts", "name"], ascending=[False, False, True])
    for r in listed.itertuples():
        row += 1
        link = row_of[r.ticker]
        _write(ws, row, [r.name, r.sector, f"=Performance!E{link}", f"=Performance!I{link}",
                         r.high_alerts + r.medium_alerts, r.alert_text + "."], [None, None, PCT, PCT, "0"])
        ws.cell(row, 1).fill = PatternFill("solid", fgColor=RED if r.high_alerts else AMBER)
    row += 2
    _header(ws, row, ["Portfolio (equal weight)", "Return, month", "Return, 12m", "Volatility", "VaR 95% 1-day", "VaR test over the last 250 days"])
    for r in portfolio.itertuples():
        row += 1
        verdict = "an acceptable number" if r.kupiec_p >= 0.05 else "not an acceptable number"
        _write(ws, row, [f"In {r.currency}", r.return_1m, r.return_12m, r.volatility_1y, r.var_95_1d,
                         f"{r.var_breaches} breaches, {0.05 * r.var_days:.1f} expected. Kupiec p-value {r.kupiec_p:.3f}: {verdict}."],
               [None, PCT, PCT, PCT, "0.00%"])
    rejected = history[history.kupiec_p < 0.05]
    months = "; ".join(f"{c}: {len(g)} of {(history.currency == c).sum()} months "
                       f"({(g.var_breaches > 0.05 * g.var_days).sum()} with too many breaches, {(g.var_breaches < 0.05 * g.var_days).sum()} with too few)"
                       for c, g in sorted(((c, rejected[rejected.currency == c]) for c in portfolio.currency), reverse=True))
    row += 1
    text = (f"Months in which the test did not accept the number. {months}. The 250-day periods overlap, so these are not separate tests. "
            "Weights are set back to equal every day, without costs. Returns include dividends.")
    ws.cell(row, 1, text).alignment = Alignment(wrap_text=True, vertical="top")
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    ws.row_dimensions[row].height = 2 + 15 * _lines(text, 125)
    ws.cell(row + 2, 1, f"Run {run_id}. This file is only final if the run is marked approved. The decision, the name and a note are kept in the run log, not here.").font = Font(italic=True, color="5B6B75")
    _page(ws)

    # 2 Performance: this year against last year
    ws = wb.create_sheet("Performance")
    _title(ws, f"Latest quarter against the same quarter last year: {label}",
           "US dollars, millions. Growth effect + margin effect = change in profit. Formulas read the Data sheet.",
           [24, 13, 12, 12, 10, 17, 12, 12, 10, 11, 12, 12, 12, 70])
    _header(ws, 4, ["Company", "Quarter end", "Revenue", "Last year", "Growth", "Profit line", "Profit", "Last year",
                    "Margin", "Change", "Profit change", "Growth effect", "Margin effect", "What happened"])
    for r in companies.itertuples():
        n = row_of[r.ticker]
        now, old = (("Operating income", "Operating income last year") if r.profit_line == "Operating income"
                    else ("Pre-tax income", "Pre-tax income last year"))
        rev, rev_old = f"Data!{COL['Revenue']}{n}", f"Data!{COL['Revenue last year']}{n}"
        ok = f'IF(OR(C{n}="",D{n}="",G{n}="",H{n}=""),"",'
        comment = company_comment(r)
        _write(ws, n, [r.name, r.period_end, f'=IF({rev}="","",{rev})', f'=IF({rev_old}="","",{rev_old})',
                       f'=IF(OR(C{n}="",D{n}=""),"",C{n}/D{n}-1)', r.profit_line,
                       f'=IF(Data!{COL[now]}{n}="","",Data!{COL[now]}{n})', f'=IF(Data!{COL[old]}{n}="","",Data!{COL[old]}{n})',
                       f'=IF(OR(C{n}="",G{n}=""),"",G{n}/C{n})', f"={ok}(G{n}/C{n}-H{n}/D{n})*100)",
                       f"={ok}G{n}-H{n})", f"={ok}(C{n}-D{n})*H{n}/D{n})", f"={ok}G{n}-H{n}*C{n}/D{n})", comment],
               [None, "dd mmm yyyy", USD_M, USD_M, PCT, None, USD_M, USD_M, PCT, PTS, USD_M, USD_M, USD_M])
        ws.row_dimensions[n].height = 2 + 15 * max(2, _lines(comment, 66))
    _page(ws, "C5")

    # 3 Ratios
    order = [k for k in RATIOS if k != "operating_cash_flow_ttm"]
    ws = wb.create_sheet("Ratios")
    _title(ws, f"Ratios: {label}", "Live formulas on the Data sheet. Empty = not available or not comparable, see the list below.",
           [24, 20] + [13] * len(order))
    _header(ws, 4, ["Company", "Sector"] + [RATIOS[k][0] for k in order])
    ws.row_dimensions[4].height = 48
    skipped = ratios[ratios.value.isna() & ratios.ratio.isin(order)]
    not_comparable = {(r.ticker, r.ratio) for r in skipped.itertuples()}
    for r in companies.itertuples():
        n, formulas = row_of[r.ticker], _ratio_formulas(row_of[r.ticker])
        _write(ws, n, [r.name, r.sector] + ["" if (r.ticker, k) in not_comparable else formulas[k] for k in order],
               [None, None] + [PCT if RATIOS[k][1] == "pct" else X for k in order])
    row = last + 1
    _write(ws, row, ["Median", ""] + [f"=MEDIAN({L(i)}{FIRST}:{L(i)}{last})" for i in range(3, 3 + len(order))],
           [None, None] + [PCT if RATIOS[k][1] == "pct" else X for k in order])
    for i in range(1, 3 + len(order)):
        ws.cell(row, i).font, ws.cell(row, i).fill = Font(bold=True), PatternFill("solid", fgColor=PALE)
    row += 2
    ws.cell(row, 1, "Why some cells are empty").font = Font(bold=True, color=NAVY)
    name_of = dict(zip(companies.ticker, companies.name))
    for (ticker, reason), group in skipped.groupby(["ticker", "reason"], sort=True):
        row += 1
        ws.cell(row, 1, name_of[ticker])
        ws.cell(row, 2, f"{', '.join(RATIOS[k][0] for k in group.ratio)}: {reason}")
    _page(ws, "C5")

    # 4 Sector: median and rank
    ws = wb.create_sheet("Sector position")
    show = ["revenue_growth_yoy", "net_margin", "return_on_equity_ttm", "liabilities_to_equity"]
    _title(ws, f"Position in the sector: {label}", "Rank 1 is the best of the companies in this project (4 per sector), not of the whole industry.",
           [24, 20] + [13, 13, 9] * len(show))
    _header(ws, 4, ["Company", "Sector"] + [h for k in show for h in (RATIOS[k][0], "Sector median", "Rank")])
    ws.row_dimensions[4].height = 48
    lookup = positions.set_index(["ticker", "ratio"])
    for r in companies.itertuples():
        values, formats = [r.name, r.sector], [None, None]
        for k in show:
            hit = lookup.loc[(r.ticker, k)] if (r.ticker, k) in lookup.index else None
            values += [hit.value, hit.sector_median, f"{int(hit.sector_rank)} of {int(hit.companies)}"] if hit is not None else ["", "", ""]
            formats += [PCT if RATIOS[k][1] == "pct" else X] * 2 + [None]
        _write(ws, row_of[r.ticker], values, formats)
    _page(ws, "C5")

    # Financial strength
    score_cell = _strength_sheet(wb, label, companies, strength)

    # 5 Risk
    ws = wb.create_sheet("Market risk")
    _title(ws, f"Market risk: {label}", "From daily prices to the month end. VaR: a loss passed on about 1 trading day in 20, from the last 500 days. Returns include dividends.",
           [24] + [13] * 10)
    _header(ws, 4, ["Company", "Return, month", "Return, 12m", "Volatility, 1 year", "Volatility against 3 years", "Beta to S&P 500",
                    "VaR 95% 1-day", "Change in VaR", "Average loss beyond VaR", "Largest fall in 12m", "Below 12m high now"])
    ws.row_dimensions[4].height = 48
    by_ticker = risk.set_index("ticker")
    for r in companies.itertuples():
        k = by_ticker.loc[r.ticker]
        _write(ws, row_of[r.ticker], [r.name, k.return_1m, k.return_12m, k.volatility_1y, k.volatility_ratio, k.beta_1y, k.var_95_1d,
                                      k.var_change, k.shortfall_95_1d, k.max_drawdown_1y, k.drawdown_now],
               [None, PCT, PCT, "0.0%", X, X, "0.00%", "+0.00%;-0.00%", "0.00%", PCT, PCT])
    ws.conditional_formatting.add(f"K{FIRST}:K{last}", CellIsRule(operator="lessThan", formula=["-0.25"], fill=PatternFill(bgColor=AMBER)))
    ws.conditional_formatting.add(f"E{FIRST}:E{last}", CellIsRule(operator="greaterThan", formula=["1.5"], fill=PatternFill(bgColor=AMBER)))
    _page(ws, "B5")

    # 6 Review list
    ws = wb.create_sheet("Review list")
    _title(ws, f"Review list: {label}", "Rules are in config/alerts.yaml. An alert means look closer, not that something is wrong. The approver's note is kept in the run log.",
           [24, 11, 90])
    _header(ws, 4, ["Company", "Severity", "Alert"])
    ordered = alerts.assign(name=alerts.ticker.map(name_of)).sort_values(["severity", "name", "code"])
    for i, r in enumerate(ordered.itertuples(), start=FIRST):
        _write(ws, i, [r.name, r.severity, r.message])
        ws.cell(i, 2).fill = PatternFill("solid", fgColor=RED if r.severity == "high" else AMBER)
    _page(ws, "A5")

    # 7 Reconciliation: Excel against Python
    ws = wb.create_sheet("Reconciliation")
    _title(ws, "Excel formulas against Python", "Both use the same Data sheet inputs: this finds formula mistakes, not wrong inputs. An error is a difference above 0.000001.", [24, 40, 16, 16, 16, 10])
    pairs = [(t, k) for t in companies.ticker for k in order if (t, k) not in not_comparable]
    scores = strength[strength.score.notna()].set_index("ticker").score
    scored = [t for t in companies.ticker if t in scores.index]
    end = FIRST + len(pairs) + len(scored)
    ws["A3"], ws["B3"] = "Differences found:", f'=COUNTIF(F{FIRST + 1}:F{end},"CHECK")'
    ws["A3"].font = ws["B3"].font = Font(bold=True)
    ws["B3"].alignment = Alignment(horizontal="left")
    _header(ws, FIRST, ["Company", "Ratio", "Excel", "Python", "Difference", "Result"])
    python = ratios.set_index(["ticker", "ratio"]).value
    for i, (t, k) in enumerate(pairs, start=FIRST + 1):
        _write(ws, i, [name_of[t], RATIOS[k][0], f"=Ratios!{L(3 + order.index(k))}{row_of[t]}", float(python[(t, k)]),
                       f'=IF(ISNUMBER(C{i}),C{i}-D{i},"missing")', f'=IF(ISNUMBER(E{i}),IF(ABS(E{i})<0.000001,"OK","CHECK"),"CHECK")'],
               [None, None, "0.000000", "0.000000", "0.000000"])
    for i, t in enumerate(scored, start=FIRST + 1 + len(pairs)):
        _write(ws, i, [name_of[t], "Financial Strength Score", f"={score_cell[t]}", float(scores[t]),
                       f'=IF(ISNUMBER(C{i}),C{i}-D{i},"missing")', f'=IF(ISNUMBER(E{i}),IF(ABS(E{i})<0.000001,"OK","CHECK"),"CHECK")'],
               [None, None, "0.000000", "0.000000", "0.000000"])
    ws.conditional_formatting.add(f"F{FIRST + 1}:F{end}", FormulaRule(formula=[f'F{FIRST + 1}="CHECK"'], fill=PatternFill(bgColor=RED)))
    ws.conditional_formatting.add(f"F{FIRST + 1}:F{end}", FormulaRule(formula=[f'F{FIRST + 1}="OK"'], fill=PatternFill(bgColor=GREEN)))
    _page(ws, f"A{FIRST + 1}", landscape=False)
    # Fixed page breaks: with "fit to width" Excel miscounts this long sheet and leaves the Notes sheet out of a PDF
    ws.sheet_properties.pageSetUpPr.fitToPage = False
    ws.page_setup.scale = 62
    ws.print_title_rows = f"{FIRST}:{FIRST}"
    for row in range(FIRST + 50, end, 50):
        ws.row_breaks.append(Break(id=row))

    # 8 Data checks
    ws = wb.create_sheet("Data checks")
    _title(ws, "Data checks for this run", "A failed critical check stops the report. A warning needs a person to look at it.", [52, 11, 11, 11, 95])
    _header(ws, 4, ["Check", "Critical", "Result", "Problems", "Detail"])
    for i, r in enumerate(checks.itertuples(), start=FIRST):
        _write(ws, i, [r.check_name, "yes" if r.critical else "no", r.status, r.problems, r.detail])
        ws.cell(i, 3).fill = PatternFill("solid", fgColor={"pass": GREEN, "warning": AMBER, "fail": RED}[r.status])
    _page(ws, "A5")

    # 9 Data: inputs in blue
    ws = wb.create_sheet("Data")
    _title(ws, "Inputs from SEC filings", "US dollars, millions. Blue = input. The last column is the newest filing. 12-month and quarter 4 figures also use earlier filings.",
           [24, 13, 13] + [13] * len(INPUTS) + [24])
    _header(ws, 4, ["Company", "Quarter end", "Filed"] + [h for h, _, _ in INPUTS] + ["Filing number"])
    ws.row_dimensions[4].height = 48
    for r in companies.itertuples():
        n = row_of[r.ticker]
        values = [inputs.get((r.ticker, source, metric), float("nan")) / 1e6 for _, source, metric in INPUTS]
        _write(ws, n, [r.name, r.period_end, r.filed] + values + [r.accession], [None, "dd mmm yyyy", "dd mmm yyyy"] + [USD_M] * len(INPUTS))
        for i in range(4, 4 + len(INPUTS)):
            ws.cell(n, i).font = Font(color=INPUT)
    _page(ws, "B5")
    ws.page_setup.fitToWidth = 2         # 26 columns on one page are too small to read
    ws.print_title_cols = "A:A"

    # 10 Notes
    ws = wb.create_sheet("Notes")
    _title(ws, "Definitions and limits", "", [120])
    notes = ["Financial Strength Score: my own rules, not a credit rating. The weights and limits were set before any published credit rating was looked up. "
             "The interest figures of Walmart, Linde and Eaton were corrected afterwards.",
             "Total debt = short-term and long-term borrowings on the balance sheet. Caterpillar's total is not in the filing data, so it has no score.",
             "12 months (12m) = last full year + this year to date - last year to date.",
             "Growth compares with last year's figure as printed in the same filing, so sold businesses do not distort it.",
             "Quarter 4 = full year less the first nine months. It is left empty if the 10-K restated the year.",
             "Gross margin = gross profit / revenue, or (revenue - cost of sales) / revenue if gross profit is not reported.",
             "Return on equity = profit including minority interests / average total equity now and a year ago.",
             "Liabilities to equity = (total assets - total equity) / total equity. It includes all liabilities, not only debt.",
             "Interest cover = (pre-tax income + interest expense) / interest expense. Interest is on debt and finance leases, before interest income. "
             "Linde and Eaton publish it only after taking off interest income, so they have no interest cover.",
             "Profit in the strength score = pre-tax income + interest expense (net interest for Linde and Eaton). If one is not in the data, operating income is used and named.",
             "Revenue is the total line. For ConocoPhillips and Chevron it includes other income and their share of joint ventures.",
             "Profit margin uses operating income, or pre-tax income for the companies that do not report operating income. The Performance sheet names the profit line.",
             "Returns include dividends. The distance below the 12-month high uses the same dividend-adjusted prices.",
             "Beta uses one year of daily returns against SPY, a fund that follows the S&P 500. A value near or below zero means the share did not move with the market in that year.",
             "VaR and average loss beyond VaR use the last 500 daily returns. Past losses do not limit future losses.",
             "The portfolio holds equal weights, set back to equal every day, without costs. Buying once and holding gives a different return.",
             "The euro view converts the dollar portfolio at the ECB reference rate, without hedging or costs.",
             "The companies were chosen by hand and are large and successful today, so portfolio returns are flattering.",
             "Company definitions differ. For example, cost of sales includes depreciation at some companies and not at others."]
    for i, note in enumerate(notes, start=3):
        ws.cell(i, 1, "•  " + note).alignment = Alignment(wrap_text=True)
    _page(ws, landscape=False)

    for sheet in wb:
        sheet.sheet_properties.tabColor = TEAL if sheet.title in ("Summary", "Performance", "Ratios", "Sector position", "Market risk", "Review list") else "9AA9B2"
    wb.properties.title, wb.properties.creator = f"Company Performance and Risk Report: {label}", "Company Performance and Risk Reporting"
    path.parent.mkdir(parents=True, exist_ok=True)
    return save_with_values(wb, path)
