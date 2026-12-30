"""Write the Power BI project (PBIP) as text files. Open powerbi/CompanyReport.pbip in Power BI Desktop and press Refresh.

Keeping the report as code makes every measure and visual reviewable in git.
"""
import json
import shutil
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "powerbi"
NAME = "CompanyReport"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"
NAVY, TEAL, ORANGE, GREY, RED, AMBER = "#17324D", "#1F7A8C", "#E07A3F", "#7A8B99", "#C0392B", "#D9942B"


def tag(*parts):
    """The same id every time, so git shows only real changes."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "/".join((NAME,) + parts)))


# ---------------------------------------------------------------- data model
PCT, NUM, X, USD = "0.0%;-0.0%;0.0%", "#,0", "0.00", "#,0.0"
S, D, I, T, B = "string", "double", "int64", "dateTime", "boolean"
M_TYPE = {S: "type text", D: "type number", I: "Int64.Type", T: "type date", B: "type logical"}

# table: (csv file, {column: (type, shown name or None when hidden)}, extra steps)
TABLES = {
    "Company": ("company", {"ticker": (S, "Ticker"), "name": (S, "Company"), "sector": (S, "Sector"),
                            "irish_domiciled": (S, None)}),
    "Results": ("company_month", {
        "report_month": (T, None), "ticker": (S, None), "period_end": (T, "Quarter end"), "filed": (T, "Filed"),
        "revenue": (D, None), "revenue_last_year": (D, None), "revenue_growth": (D, None), "profit_line": (S, "Profit line"),
        "profit": (D, None), "profit_last_year": (D, None), "margin": (D, None), "margin_last_year": (D, None),
        "profit_change": (D, None), "growth_effect": (D, None), "margin_effect": (D, None), "high_alerts": (I, None),
        "medium_alerts": (I, None), "accession": (S, "Filing number")}),
    "Quarters": ("quarter", {"ticker": (S, None), "period_end": (T, "Quarter"), "revenue": (D, None), "revenue_growth": (D, None),
                             "profit_line": (S, None), "profit": (D, None), "margin": (D, None), "net_income": (D, None), "operating_cash_flow": (D, None)}),
    "Ratios": ("ratio_month", {"report_month": (T, None), "ticker": (S, None), "ratio": (S, None), "value": (D, None),
                               "year_ago": (D, None), "sector_median": (D, None), "sector_rank": (I, None), "reason": (S, None)}),
    "Risk": ("risk_month", {"report_month": (T, None), "ticker": (S, None), "return_1m": (D, None), "return_12m": (D, None),
                            "volatility_1y": (D, None), "volatility_ratio": (D, None), "beta_1y": (D, None), "var_95_1d": (D, None),
                            "shortfall_95_1d": (D, None), "max_drawdown_1y": (D, None), "drawdown_now": (D, None)}),
    "Strength": ("strength", {"report_month": (T, None), "ticker": (S, None), "score": (D, None), "score_year_ago": (D, None),
                              "weak_text": (S, "Weak points"), "missing_text": (S, "No data for")}),
    "Strength areas": ("strength_area", {"report_month": (T, None), "ticker": (S, None), "area": (S, None), "points": (D, None)}),
    "Portfolio": ("portfolio_month", {"report_month": (T, "Month end"), "currency": (S, "Currency"), "return_1m": (D, None), "return_12m": (D, None),
                                      "volatility_1y": (D, None), "var_95_1d": (D, None), "shortfall_95_1d": (D, None),
                                      "max_drawdown_1y": (D, None), "var_breaches": (I, None), "var_days": (I, None), "kupiec_p": (D, None)}),
    # Not linked to Month on purpose, so the trend shows every month whatever month is selected
    "Risk trend": ("portfolio_month", {"report_month": (T, "Month end"), "currency": (S, "Currency"), "var_95_1d": (D, None), "kupiec_p": (D, None)}),
    "Alerts": ("alert", {"report_month": (T, None), "ticker": (S, None), "severity": (S, "Severity"), "code": (S, None), "message": (S, "Alert")}),
    "Checks": ("data_check", {"check_name": (S, "Check"), "critical": (S, "Critical"), "status": (S, "Result"), "problems": (I, None), "detail": (S, "Detail")}),
    "Comments": ("comment", {"ticker": (S, None), "comment": (S, "What happened")}),
}

LATEST = "CALCULATE({0}, 'Month'[Month] = MAX('Month'[Month]))"


def now(table, column, one=True):
    """Value in the last selected month. Empty when several companies are selected, because margins cannot be added."""
    value = f"SUM({table}[{column}])"
    body = LATEST.format(value)
    return f"IF(HASONEVALUE(Company[Company]), {body})" if one else body


def ratio_text(name, form):
    pick = f"CALCULATE(SUM(Ratios[value]), Ratios[ratio] = \"{name}\", 'Month'[Month] = MAX('Month'[Month]))"
    return f"IF(HASONEVALUE(Company[Company]), {pick})", form


def area_points(area):
    pick = f"CALCULATE(SUM('Strength areas'[points]), 'Strength areas'[area] = \"{area}\", 'Month'[Month] = MAX('Month'[Month]))"
    return f"IF(HASONEVALUE(Company[Company]), {pick})", "0", "0 to 100. Empty when there is not enough data"


# table: {measure: (DAX, format, description)}
MEASURES = {
    "Results": {
        "Revenue ($bn)": (f"DIVIDE({now('Results', 'revenue')}, 1000000000)", USD, "Latest quarter, US dollars"),
        "Revenue growth": (now("Results", "revenue_growth"), PCT, "Against the same quarter last year, from the same filing"),
        "Profit margin": (now("Results", "margin"), PCT, "Operating income / revenue. Pre-tax income for companies that do not report operating income"),
        "Margin change (points)": (f"({now('Results', 'margin')} - {now('Results', 'margin_last_year')}) * 100", "+0.0;-0.0;0.0", "Against the same quarter last year"),
        "Profit change ($m)": (f"DIVIDE({now('Results', 'profit_change')}, 1000000)", "#,0;-#,0;0", "Growth effect + margin effect"),
        "From sales growth ($m)": (f"DIVIDE({now('Results', 'growth_effect')}, 1000000)", "#,0;-#,0;0", "Change in revenue x last year's margin"),
        "From margin ($m)": (f"DIVIDE({now('Results', 'margin_effect')}, 1000000)", "#,0;-#,0;0", "Change in margin x this year's revenue"),
        "Companies growing": (LATEST.format("COUNTROWS(FILTER(Results, Results[revenue_growth] > 0))") +
                              " & \" of \" & " + LATEST.format("COUNT(Results[revenue_growth])"), None, "Revenue above the same quarter last year"),
        "Companies to review": (LATEST.format("COUNTROWS(FILTER(Results, Results[high_alerts] + Results[medium_alerts] > 0))") + " + 0", "0", "Companies with one alert or more"),
        "High alerts": (now("Results", "high_alerts", one=False) + " + 0", "0", "Alerts marked high"),
        "Alerts": (LATEST.format("SUM(Results[high_alerts]) + SUM(Results[medium_alerts])") + " + 0", "0", "All alerts"),
        "Report month": ("FORMAT(MAX('Month'[Month]), \"MMMM yyyy\")", None, "Last selected month"),
    },
    "Quarters": {
        "Quarter revenue ($bn)": ("DIVIDE(IF(HASONEVALUE(Company[Company]), SUM(Quarters[revenue])), 1000000000)", USD, "Revenue of the quarter"),
        "Quarter margin": ("IF(HASONEVALUE(Company[Company]), SUM(Quarters[margin]))", PCT, "Profit / revenue. The profit line of the latest quarter is used for every quarter; a quarter without it is empty"),
    },
    "Ratios": {
        "Gross margin": (*ratio_text("gross_margin", PCT), "Empty when not comparable"),
        "Net margin": (*ratio_text("net_margin", PCT), "Net income / revenue"),
        "Return on equity": (*ratio_text("return_on_equity_ttm", PCT), "Last 12 months"),
        "Current ratio": (*ratio_text("current_ratio", X), "Current assets / current liabilities"),
        "Liabilities to equity": (*ratio_text("liabilities_to_equity", X), "All liabilities / equity"),
        "Interest cover": (*ratio_text("interest_cover_ttm", "0.0"), "Last 12 months"),
        "Ratio value": ("IF(HASONEVALUE(Company[Company]) && HASONEVALUE('Ratio name'[Ratio]), VAR v = " + LATEST.format("SUM(Ratios[value])") +
                        " RETURN IF(ISBLANK(v), \"n/a\", FORMAT(v, SELECTEDVALUE('Ratio name'[form]))))", None, "Company"),
        "Ratio last year": ("IF(HASONEVALUE(Company[Company]) && HASONEVALUE('Ratio name'[Ratio]), VAR v = " + LATEST.format("SUM(Ratios[year_ago])") +
                            " RETURN IF(ISBLANK(v), \"n/a\", FORMAT(v, SELECTEDVALUE('Ratio name'[form]))))", None, "Company, a year ago"),
        "Sector median": ("IF(HASONEVALUE(Company[Company]) && HASONEVALUE('Ratio name'[Ratio]), VAR v = " + LATEST.format("SUM(Ratios[sector_median])") +
                          " RETURN IF(ISBLANK(v), \"n/a\", FORMAT(v, SELECTEDVALUE('Ratio name'[form]))))", None, "Middle of the companies in the sector"),
        "Sector rank": ("IF(HASONEVALUE(Company[Company]) && HASONEVALUE('Ratio name'[Ratio]), VAR v = " + LATEST.format("SUM(Ratios[sector_rank])") +
                        " RETURN IF(ISBLANK(v), \"n/a\", FORMAT(v, \"0\")))", None, "1 is the best"),
    },
    "Risk": {
        "Month return": (now("Risk", "return_1m"), PCT, "Including dividends"),
        "12-month return": (now("Risk", "return_12m"), PCT, "Including dividends"),
        "Volatility": (now("Risk", "volatility_1y"), PCT, "Yearly, from the last 252 daily returns"),
        "Beta": (now("Risk", "beta_1y"), X, "Against the S&P 500 fund SPY, one year"),
        "VaR 95% 1-day": (now("Risk", "var_95_1d"), "0.00%", "Loss passed on about 1 day in 20"),
        "Average loss beyond VaR": (now("Risk", "shortfall_95_1d"), "0.00%", "Expected shortfall"),
        "Below 12-month high": (now("Risk", "drawdown_now"), PCT, "Price against its 12-month high"),
    },
    "Strength": {
        "Strength score": (now("Strength", "score"), "0", "My own rules, 0 to 100. Not a credit rating. Empty when there is not enough data"),
        "Strength a year ago": (now("Strength", "score_year_ago"), "0", "Same rules, same quarter last year"),
    },
    "Strength areas": {f"{a} points": area_points(a) for a in ("Leverage", "Cash flow", "Profitability", "Interest cover", "Liquidity")},
    "Portfolio": {
        "Portfolio return, month": (LATEST.format("CALCULATE(SUM(Portfolio[return_1m]), Portfolio[Currency] = \"USD\")"), PCT, "Equal weight, US dollars"),
        "Portfolio VaR": (LATEST.format("CALCULATE(SUM(Portfolio[var_95_1d]), Portfolio[Currency] = \"USD\")"), "0.00%", "95%, one day, US dollars"),
        "VaR breaches": (LATEST.format("CALCULATE(SUM(Portfolio[var_breaches]), Portfolio[Currency] = \"USD\")") + " & \" of 250 days\"", None, "About 12 or 13 expected"),
        "Return in 12 months": (f"IF(HASONEVALUE(Portfolio[Currency]), {LATEST.format('SUM(Portfolio[return_12m])')})", PCT, "Equal weight"),
        "Yearly volatility": (f"IF(HASONEVALUE(Portfolio[Currency]), {LATEST.format('SUM(Portfolio[volatility_1y])')})", PCT, "Last 252 days"),
        "Largest fall": (f"IF(HASONEVALUE(Portfolio[Currency]), {LATEST.format('SUM(Portfolio[max_drawdown_1y])')})", PCT, "Last 12 months"),
        "Breaches": (f"IF(HASONEVALUE(Portfolio[Currency]), {LATEST.format('SUM(Portfolio[var_breaches])')})", "0", "Of 250 days, 12.5 expected"),
        "Kupiec p-value": (f"IF(HASONEVALUE(Portfolio[Currency]), {LATEST.format('SUM(Portfolio[kupiec_p])')})", "0.000", "Below 0.05: the number of breaches is not acceptable"),
    },
    "Risk trend": {
        "Months rejected": ("COUNTROWS(FILTER('Risk trend', 'Risk trend'[kupiec_p] < 0.05 && 'Risk trend'[Currency] IN VALUES('Portfolio'[Currency]))) + 0", "0", "Months of the last 24 with a p-value below 0.05. The periods overlap"),
        "VaR in the month": ("IF(HASONEVALUE('Risk trend'[Currency]), SUM('Risk trend'[var_95_1d]))", "0.00%", "95%, one day")},
    "Checks": {
        "Checks passed": ("COUNTROWS(FILTER(Checks, Checks[Result] = \"pass\")) & \" of \" & COUNTROWS(Checks)", None, "Latest approved run"),
        "Warnings": ("COUNTROWS(FILTER(Checks, Checks[Result] = \"warning\")) + 0", "0", "A person must read these"),
        "Failed": ("COUNTROWS(FILTER(Checks, Checks[Result] = \"fail\")) + 0", "0", "A failed critical check stops the report"),
        "Problems found": ("SUM(Checks[problems])", "0", "Items found by the check"),
    },
}

RATIO_NAMES = [("revenue_growth_yoy", "Revenue growth"), ("gross_margin", "Gross margin"), ("operating_margin", "Operating margin"),
               ("pretax_margin", "Pre-tax margin"), ("net_margin", "Net margin"), ("return_on_equity_ttm", "Return on equity, 12m"),
               ("cash_flow_margin_ttm", "Cash flow / revenue, 12m"), ("current_ratio", "Current ratio"),
               ("liabilities_to_equity", "Liabilities to equity"), ("interest_cover_ttm", "Interest cover, 12m")]


def quote(name):
    return name if name.replace("_", "").isalnum() else f"'{name}'"


def table_tmdl(name, columns, measures, source, sort=None, calculated=False):
    lines = [f"table {quote(name)}", f"\tlineageTag: {tag(name)}", ""]
    for measure, (dax, form, text) in measures.items():
        lines += [f"\t/// {text}", f"\tmeasure '{measure}' = {dax}"]
        if form:
            lines.append(f"\t\tformatString: {form}")
        lines += [f"\t\tlineageTag: {tag(name, measure)}", ""]
    for column, (kind, shown) in columns.items():
        label = shown or column
        lines += [f"\tcolumn {quote(label)}", f"\t\tdataType: {kind}"]
        if kind == T:
            lines.append("\t\tformatString: " + ("mmm yyyy" if name == "Month" or label == "report_month" else "dd mmm yyyy"))
        if shown is None:
            lines.append("\t\tisHidden")
        lines += [f"\t\tlineageTag: {tag(name, 'column', column)}", "\t\tsummarizeBy: none", f"\t\tsourceColumn: {label}"]
        if sort and sort[0] == label:
            lines.append(f"\t\tsortByColumn: {quote(sort[1])}")
        lines.append("")
    lines += [f"\tpartition {quote(name)} = m", "\t\tmode: import", "\t\tsource ="] + ["\t\t\t\t" + s for s in source] + [""]
    return "\n".join(lines)


def csv_source(file, columns):
    names = ", ".join(f'"{c}"' for c in columns)
    types = ", ".join(f'{{"{c}", {M_TYPE[k]}}}' for c, (k, _) in columns.items())
    renames = ", ".join(f'{{"{c}", "{s}"}}' for c, (_, s) in columns.items() if s)
    return ["let", f'    Source = Csv.Document(File.Contents(DataFolder & "{file}.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
            "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),", f"    Kept = Table.SelectColumns(Headers, {{{names}}}),",
            "    Blanks = Table.ReplaceValue(Kept, \"\", null, Replacer.ReplaceValue, Table.ColumnNames(Kept)),",
            f'    Typed = Table.TransformColumnTypes(Blanks, {{{types}}}, "en-US"),', f"    Renamed = Table.RenameColumns(Typed, {{{renames}}})", "in", "    Renamed"]


def write_model():
    base = OUT / f"{NAME}.SemanticModel"
    folder = base / "definition"
    (folder / "tables").mkdir(parents=True)
    write_json(base / ".platform", platform("SemanticModel"))
    write_json(base / "definition.pbism", {"$schema": f"{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json", "version": "4.2", "settings": {}})
    (folder / "database.tmdl").write_text("database\n\tcompatibilityLevel: 1600\n", encoding="utf-8")
    names = ["Month", "Ratio name"] + list(TABLES)
    (folder / "model.tmdl").write_text("model Model\n\tculture: en-IE\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n\tsourceQueryCulture: en-IE\n\n"
                                       "\tannotation __PBI_TimeIntelligenceEnabled = 0\n\n" + "".join(f"ref table {quote(n)}\n" for n in names), encoding="utf-8")
    (folder / "expressions.tmdl").write_text(
        "/// Folder with the CSV files. Change it if the project is somewhere else. It must end with a backslash.\n"
        f'expression DataFolder = "{OUT / "data"}\\" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]\n'
        f"\tlineageTag: {tag('DataFolder')}\n", encoding="utf-8")
    for name, (file, columns) in TABLES.items():
        (folder / "tables" / f"{name}.tmdl").write_text(table_tmdl(name, columns, MEASURES.get(name, {}), csv_source(file, columns)), encoding="utf-8")

    month = ["let", '    Source = Csv.Document(File.Contents(DataFolder & "portfolio_month.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),',
             "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),", '    Kept = Table.Distinct(Table.SelectColumns(Headers, {"report_month"})),',
             '    Typed = Table.TransformColumnTypes(Kept, {{"report_month", type date}}, "en-US"),',
             '    Named = Table.RenameColumns(Typed, {{"report_month", "Month"}}),',
             '    WithLabel = Table.AddColumn(Named, "Report", each Date.ToText([Month], [Format = "yyyy-MM"]), type text)', "in", "    WithLabel"]
    (folder / "tables" / "Month.tmdl").write_text(table_tmdl("Month", {"Month": (T, "Month"), "Report": (S, "Report")}, {}, month), encoding="utf-8")
    rows = ", ".join(f'{{"{key}", "{label}", {i}, "{"0.00" if key in ("current_ratio", "liabilities_to_equity") else "0.0" if key == "interest_cover_ttm" else "0.0%"}"}}'
                     for i, (key, label) in enumerate(RATIO_NAMES, start=1))
    ratio = ["let", f"    Source = #table(type table [ratio = text, Ratio = text, order = Int64.Type, form = text], {{{rows}}})", "in", "    Source"]
    text = table_tmdl("Ratio name", {"key": (S, None), "Ratio": (S, "Ratio"), "order": (I, None), "form": (S, None)}, {},
                      [s.replace("[ratio = text", "[key = text") for s in ratio], sort=("Ratio", "order"))
    (folder / "tables" / "Ratio name.tmdl").write_text(text, encoding="utf-8")

    links = [(t, "ticker", "Company", "Ticker") for t in ("Results", "Quarters", "Ratios", "Risk", "Alerts", "Comments", "Strength", "Strength areas")]
    links += [(t, "report_month", "Month", "Month") for t in ("Results", "Ratios", "Risk", "Alerts", "Strength", "Strength areas")] + [("Portfolio", "Month end", "Month", "Month")]
    links += [("Ratios", "ratio", "Ratio name", "key")]
    (folder / "relationships.tmdl").write_text("\n".join(
        f"relationship {tag('link', a, b, c)}\n\tfromColumn: {quote(a)}.{quote(b)}\n\ttoColumn: {quote(c)}.{d}\n" for a, b, c, d in links), encoding="utf-8")


# ---------------------------------------------------------------- report pages
def lit(value):
    text = str(value).lower() if isinstance(value, bool) else f"{value}D" if isinstance(value, (int, float)) else "'" + value.replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": text}}}


def fill(color):
    return {"solid": {"color": lit(color)}}


def props(**values):
    return [{"properties": values}]


def is_measure(table, name):
    return name in MEASURES.get(table, {})


def field(ref):
    table, name = ref.split(".", 1)
    return {"Measure" if is_measure(table, name) else "Column": {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def project(ref, label=None, active=False):
    out = {"field": field(ref), "queryRef": ref, "nativeQueryRef": ref.split(".", 1)[1]}
    if label:
        out["displayName"] = label
    if active:
        out["active"] = True
    return out


class Page:
    def __init__(self, name, title, subtitle):
        self.name, self.title, self.visuals = name, title, []
        self.text([(title, "20pt", "bold", NAVY), (subtitle, "11pt", "normal", "#444444")], 24, 10, 900, 74)

    def add(self, kind, x, y, w, h, body, container=None):
        n = len(self.visuals)
        name = f"{self.name}_{n:02d}_{kind}"
        self.visuals.append((name, {"$schema": f"{SCHEMA}/item/report/definition/visualContainer/2.0.0/schema.json", "name": name,
                                    "position": {"x": x, "y": y, "z": n * 1000, "height": h, "width": w, "tabOrder": n * 1000},
                                    "visual": {"visualType": kind, **body, "visualContainerObjects": container or {}, "drillFilterOtherVisuals": True}}))

    def box(self, title, alt=None):
        out = {"background": props(show=lit(True), color=fill("#FFFFFF"), transparency=lit(0)),
               "title": props(show=lit(True), text=lit(title), fontColor=fill(NAVY), fontSize=lit(12), bold=lit(True))}
        if alt:
            out["general"] = props(altText=lit(alt))
        return out

    def text(self, lines, x, y, w, h):
        paragraphs = [{"textRuns": [{"value": v, "textStyle": {"fontSize": s, "fontWeight": b, "color": c}}]} for v, s, b, c in lines]
        self.add("textbox", x, y, w, h, {"objects": {"general": [{"properties": {"paragraphs": paragraphs}}]}},
                 {"background": props(show=lit(False))})

    def card(self, ref, title, x, y, w=232, h=92):
        self.add("card", x, y, w, h, {"query": {"queryState": {"Values": {"projections": [project(ref)]}}},
                                      "objects": {"categoryLabels": props(show=lit(False)), "labels": props(labelDisplayUnits=lit(1), fontSize=lit(22))}},
                 self.box(title))

    def slicer(self, ref, title, x, y, w, value=None, h=72):
        table, column = ref.split(".")
        objects = {"data": props(mode=lit("Dropdown")), "header": props(show=lit(False)),
                   "selection": props(singleSelect=lit(True), strictSingleSelect=lit(value is not None))}
        if value:
            objects["general"] = props(filter={"filter": {"Version": 2, "From": [{"Name": "s", "Entity": table, "Type": 0}], "Where": [{"Condition": {"In": {
                "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "s"}}, "Property": column}}], "Values": [[lit(value)["expr"]]]}}}]}})
        self.add("slicer", x, y, w, h, {"query": {"queryState": {"Values": {"projections": [project(ref, active=True)]}}}, "objects": objects}, self.box(title))

    def chart(self, kind, title, category, values, x, y, w, h, series=None, sort=None, colors=(TEAL,), labels=False, alt=None, legend=None):
        state = {"Category": {"projections": [project(category, active=True)]}, "Y": {"projections": [project(v, l) for v, l in values]}}
        if series:
            state["Series"] = {"projections": [project(series)]}
        query = {"queryState": state}
        if sort:
            query["sortDefinition"] = {"sort": [{"field": field(sort[0]), "direction": sort[1]}], "isDefaultSort": False}
        points = [{"properties": {"fill": fill(c)}, "selector": {"metadata": v}} for (v, _), c in zip(values, colors)] if not series else []
        objects = {"categoryAxis": props(showAxisTitle=lit(False), fontSize=lit(10)), "valueAxis": props(showAxisTitle=lit(False), labelDisplayUnits=lit(1)),
                   "legend": props(show=lit(bool(series) or len(values) > 1 if legend is None else legend), position=lit("Top"), showTitle=lit(False)),
                   "labels": props(show=lit(labels), fontSize=lit(9), labelDisplayUnits=lit(1))}
        if kind == "lineChart":          # a line runs across an empty month or quarter, the markers show which points are real
            objects["lineStyles"] = props(showMarker=lit(True), markerSize=lit(4))
        if points:
            objects["dataPoint"] = points
        self.add(kind, x, y, w, h, {"query": query, "objects": objects}, self.box(title, alt or title))

    def table(self, title, columns, x, y, w, h, sort=None, colored=()):
        query = {"queryState": {"Values": {"projections": [project(ref, label) for ref, label, _ in columns]}}}
        if sort:
            query["sortDefinition"] = {"sort": [{"field": field(s), "direction": d} for s, d in sort], "isDefaultSort": False}
        values = [{"properties": {"fontSize": lit(10), "wordWrap": lit(True)}}]
        for ref, rules in colored:       # text colour by rule: [(operator, value, colour)], 1 = above, 3 = below
            cases = [{"Condition": {"Comparison": {"ComparisonKind": k, "Left": field(ref), "Right": {"Literal": {"Value": f"{v}D"}}}},
                      "Value": {"Literal": {"Value": f"'{c}'"}}} for k, v, c in rules]
            values.append({"properties": {"fontColor": {"solid": {"color": {"expr": {"Conditional": {"Cases": cases}}}}}},
                           "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": ref}})
        objects = {"values": values, "columnHeaders": props(fontSize=lit(10), bold=lit(True), wordWrap=lit(True)), "total": props(totals=lit(False)), "grid": props(rowPadding=lit(1)),
                   "columnWidth": [{"properties": {"value": lit(n)}, "selector": {"metadata": ref}} for ref, _, n in columns]}
        self.add("tableEx", x, y, w, h, {"query": query, "objects": objects}, self.box(title))


def pages(month):
    red_below_zero = [(3, 0, RED)]
    overview = Page("overview", "Company performance and risk", "20 US-listed companies. Latest published quarter against the same quarter last year. Returns include dividends. Not investment advice.")
    overview.slicer("Month.Report", "Report month", 1000, 12, 256, month)
    for i, (ref, title) in enumerate([("Results.Companies growing", "Higher revenue"), ("Results.Companies to review", "Companies to review"),
                                      ("Results.High alerts", "High alerts"), ("Portfolio.Portfolio return, month", "Portfolio return, month"),
                                      ("Portfolio.Portfolio VaR", "Portfolio 1-day VaR, 95%")]):
        overview.card(ref, title, 24 + i * 248, 96, 240, 80)
    overview.table("Every company", [("Company.Company", "Company", 134), ("Company.Sector", "Sector", 138), ("Results.Revenue ($bn)", "Revenue $bn", 70),
                                     ("Results.Revenue growth", "Growth", 62), ("Results.Profit margin", "Margin", 60),
                                     ("Results.Margin change (points)", "Margin change, pts", 84), ("Risk.12-month return", "12m return", 66), ("Results.Alerts", "Alerts", 52)],
                   24, 184, 700, 528, sort=[("Results.Revenue growth", "Descending")],
                   colored=[("Results.Revenue growth", red_below_zero), ("Results.Margin change (points)", red_below_zero), ("Risk.12-month return", red_below_zero),
                            ("Results.Alerts", [(1, 0, ORANGE)])])
    overview.table("Review list", [("Company.Company", "Company", 124), ("Alerts.Severity", "Severity", 62), ("Alerts.Alert", "Why", 300)],
                   736, 184, 520, 528, sort=[("Alerts.Severity", "Ascending"), ("Company.Company", "Ascending")])

    detail = Page("company", "Company detail", "What changed, why, and compared with the sector. An empty quarter could not be worked out reliably.")
    detail.slicer("Company.Company", "Company", 736, 12, 256, "Johnson & Johnson")
    detail.slicer("Month.Report", "Report month", 1000, 12, 256, month)
    for i, (ref, title) in enumerate([("Results.Revenue ($bn)", "Revenue, $bn"), ("Results.Revenue growth", "Revenue growth"), ("Results.Profit margin", "Profit margin"),
                                      ("Results.Profit change ($m)", "Profit change, $m"), ("Risk.12-month return", "Share return, 12 months")]):
        detail.card(ref, title, 24 + i * 248, 96, 240, 88)
    detail.chart("columnChart", "Revenue by quarter, $bn", "Quarters.Quarter", [("Quarters.Quarter revenue ($bn)", "Revenue, $bn")], 24, 196, 612, 236)
    detail.chart("lineChart", "Profit margin by quarter", "Quarters.Quarter", [("Quarters.Quarter margin", "Profit margin")], 24, 444, 612, 260, colors=(ORANGE,))
    detail.table("Ratios against last year and the sector", [("Ratio name.Ratio", "Ratio", 170), ("Ratios.Ratio value", "Company", 84), ("Ratios.Ratio last year", "Last year", 84),
                                                             ("Ratios.Sector median", "Sector median", 120), ("Ratios.Sector rank", "Rank of 4", 74)],
                 648, 196, 608, 290, sort=[("Ratio name.Ratio", "Ascending")])
    detail.table("What happened in the latest report", [("Comments.What happened", "Written by fixed rules from the figures", 580)], 648, 494, 608, 112)
    detail.table("Why the company is on the review list", [("Alerts.Severity", "Severity", 80), ("Alerts.Alert", "Alert", 480)], 648, 614, 608, 90)

    risk = Page("risk", "Market risk", "From daily share prices to the month end. VaR is a loss passed on about 1 trading day in 20. Returns include dividends.")
    risk.slicer("Month.Report", "Report month", 1000, 12, 256, month)
    risk.table("Risk by company", [("Company.Company", "Company", 130), ("Risk.Month return", "Month", 60), ("Risk.Volatility", "Volatility", 70), ("Risk.Beta", "Beta", 52),
                                   ("Risk.VaR 95% 1-day", "VaR 95%", 66), ("Risk.Average loss beyond VaR", "Average loss beyond VaR", 88), ("Risk.Below 12-month high", "Below 12m high", 76)],
               24, 96, 560, 608, sort=[("Risk.VaR 95% 1-day", "Descending")],
               colored=[("Risk.Month return", red_below_zero), ("Risk.Below 12-month high", [(3, -0.25, RED)])])
    risk.chart("lineChart", "Portfolio 1-day VaR over 24 months, dollar and euro investor", "Risk trend.Month end", [("Risk trend.VaR in the month", None)], 596, 96, 660, 270,
               series="Risk trend.Currency")
    risk.chart("barChart", "Volatility, one year", "Company.Company", [("Risk.Volatility", "Volatility")], 596, 378, 250, 326, sort=("Risk.Volatility", "Descending"))
    risk.table("Equal-weight portfolio", [("Portfolio.Currency", "Currency", 66), ("Portfolio.Return in 12 months", "12m return", 52), ("Portfolio.Yearly volatility", "Volatility", 74),
                                          ("Portfolio.Breaches", "VaR breaches", 66), ("Portfolio.Kupiec p-value", "p-value", 56), ("Risk trend.Months rejected", "Months failed", 62)], 858, 378, 398, 136)
    risk.text([("Reading the VaR test", "12pt", "bold", NAVY),
               ("A breach is a loss larger than the VaR of the evening before. 12 or 13 are expected in 250 days. A p-value below 0.05 means the number is not acceptable. Months failed: how many of the last 24 month-ends had that result. The periods overlap.", "9pt", "normal", "#444444"),
               ("Weights are set back to equal every day, without costs. The companies were chosen by hand and are large today, so the return is flattering.", "9pt", "normal", "#444444")], 858, 522, 398, 182)

    strength = Page("strength", "Financial strength", "0 = weak, 100 = strong. My own rules: not a credit rating, not a default probability, not investment advice.")
    strength.slicer("Month.Report", "Report month", 1000, 12, 256, month)
    weak = [(3, 40, RED)]
    areas = [("Leverage", 72), ("Cash flow", 50), ("Profitability", 94), ("Interest cover", 60), ("Liquidity", 72)]
    strength.table("Score and points by area", [("Company.Company", "Company", 130), ("Strength.Strength score", "Score", 48), ("Strength.Strength a year ago", "Year ago", 46)]
                   + [(f"Strength areas.{a} points", a, w) for a, w in areas], 24, 96, 600, 616, sort=[("Strength.Strength score", "Descending")],
                   colored=[("Strength.Strength score", weak)] + [(f"Strength areas.{a} points", weak) for a, _ in areas])
    strength.table("Weak points and missing data", [("Company.Company", "Company", 116), ("Strength.Weak points", "Weak points", 230), ("Strength.No data for", "No data for", 230)],
                   636, 96, 620, 516, sort=[("Company.Company", "Ascending")])
    strength.text([("Weights: leverage 25, cash flow 25, profitability 20, interest cover 20, liquidity 10.", "10pt", "normal", "#444444"),
                   ("Red = below 40. No score is given when less than 80 of the 100 weight has data. Missing figures are never filled with a guess.", "10pt", "normal", "#444444")],
                  636, 620, 620, 92)

    quality = Page("quality", "Data quality", "Checks of the approved run. If a critical check fails, nothing from that run is saved and no report is made.")
    for i, (ref, title) in enumerate([("Checks.Checks passed", "Checks passed"), ("Checks.Warnings", "Warnings to read"), ("Checks.Failed", "Failed")]):
        quality.card(ref, title, 24 + i * 248, 96, 240, 88)
    quality.table("All checks", [("Checks.Check", "Check", 330), ("Checks.Critical", "Critical", 64), ("Checks.Result", "Result", 70), ("Checks.Problems found", "Problems", 70), ("Checks.Detail", "Detail", 640)],
                  24, 196, 1232, 412, sort=[("Checks.Result", "Descending"), ("Checks.Check", "Ascending")])
    quality.text([("Sources and limits", "12pt", "bold", NAVY),
                  ("Accounts: SEC EDGAR company facts, with the number of the newest filing for each company. Prices: Yahoo Finance, one source only. Exchange rate: European Central Bank.", "10pt", "normal", "#444444"),
                  ("Empty values are left empty with a reason, for example when a company restated its accounts. They are never filled with a guess.", "10pt", "normal", "#444444"),
                  ("Growth uses last year's figure from the same filing. Profit is operating income, or pre-tax income for the six companies that do not report operating income.", "10pt", "normal", "#444444")],
                 24, 614, 1232, 100)
    return [overview, detail, strength, risk, quality]


def platform(kind):
    return {"$schema": f"{SCHEMA}/gitIntegration/platformProperties/2.0.0/schema.json", "metadata": {"type": kind, "displayName": NAME},
            "config": {"version": "2.0", "logicalId": tag(kind)}}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def write_report(month):
    base = OUT / f"{NAME}.Report"
    write_json(base / ".platform", platform("Report"))
    write_json(base / "definition.pbir", {"$schema": f"{SCHEMA}/item/report/definitionProperties/2.0.0/schema.json", "version": "4.0",
                                          "datasetReference": {"byPath": {"path": f"../{NAME}.SemanticModel"}}})
    write_json(base / "definition" / "version.json", {"$schema": f"{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json", "version": "2.0.0"})
    theme = "ReportTheme.json"
    write_json(base / "definition" / "report.json", {
        "$schema": f"{SCHEMA}/item/report/definition/report/3.0.0/schema.json",
        "themeCollection": {"customTheme": {"name": theme, "reportVersionAtImport": {"visual": "2.0.0", "report": "3.0.0", "page": "2.0.0"}, "type": "RegisteredResources"}},
        "resourcePackages": [{"name": "RegisteredResources", "type": "RegisteredResources", "items": [{"name": theme, "path": theme, "type": "CustomTheme"}]}],
        "settings": {"useStylableVisualContainerHeader": True, "defaultDrillFilterOtherVisuals": True}})
    write_json(base / "StaticResources" / "RegisteredResources" / theme, {
        "name": "ReportTheme", "dataColors": [TEAL, ORANGE, GREY, NAVY, "#8FC1CB", "#B3541E"], "background": "#FFFFFF", "foreground": NAVY, "tableAccent": TEAL,
        "textClasses": {"title": {"fontFace": "Segoe UI Semibold", "fontSize": 12, "color": NAVY}, "label": {"fontFace": "Segoe UI", "fontSize": 10, "color": "#444444"},
                        "callout": {"fontFace": "Segoe UI Semibold", "fontSize": 24, "color": NAVY}}})
    all_pages = pages(month)
    write_json(base / "definition" / "pages" / "pages.json", {"$schema": f"{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json",
                                                              "pageOrder": [p.name for p in all_pages], "activePageName": "overview"})
    for p in all_pages:
        folder = base / "definition" / "pages" / p.name
        write_json(folder / "page.json", {"$schema": f"{SCHEMA}/item/report/definition/page/2.0.0/schema.json", "name": p.name, "displayName": p.title,
                                          "displayOption": "FitToPage", "height": 720, "width": 1280,
                                          "objects": {"background": props(color=fill("#F4F7F8"), transparency=lit(0))}})
        for name, visual in p.visuals:
            write_json(folder / "visuals" / name / "visual.json", visual)


def check_names():
    """Power BI ignores upper and lower case, and refuses the file without a clear message when two names are the same."""
    seen = set()
    for table, measures in MEASURES.items():
        columns = {(shown or name).lower() for name, (_, shown) in TABLES[table][1].items()}
        for name in measures:
            if name.lower() in columns or name.lower() in seen:
                raise SystemExit(f"The name {table}.{name} is used twice")
            seen.add(name.lower())
    for page in pages("2026-01"):
        for name, visual in page.visuals:
            for well in visual["visual"].get("query", {}).get("queryState", {}).values():
                for p in well["projections"]:
                    table, field_name = p["queryRef"].split(".", 1)
                    columns = {"Month": ["Month", "Report"], "Ratio name": ["Ratio"]}.get(table) or [s or c for c, (_, s) in TABLES[table][1].items()]
                    if field_name not in columns and field_name not in MEASURES.get(table, {}):
                        raise SystemExit(f"{name}: {table}.{field_name} does not exist")


def main():
    check_names()
    last = (OUT / "data" / "portfolio_month.csv").read_text(encoding="utf-8").strip().splitlines()[-1].split(",")[0][:7]
    for part in ("SemanticModel", "Report"):       # only the folders this script writes
        shutil.rmtree(OUT / f"{NAME}.{part}", ignore_errors=True)
    write_model()
    write_report(last)
    write_json(OUT / f"{NAME}.pbip", {"$schema": f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json", "version": "1.0",
                                      "artifacts": [{"report": {"path": f"{NAME}.Report"}}], "settings": {"enableAutoRecovery": True}})
    print(f"Power BI project written for {last}")


if __name__ == "__main__":
    main()
