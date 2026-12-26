"""One monthly run from download to a report that waits for approval."""
import hashlib
import os
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from . import db, sources
from .config import COMPANIES, OUTPUT, ROOT
from .quarters import build_quarters
from .ratios import build_ratios
from .review import build_alerts, latest_periods, run_checks
from .risk import company_risk, portfolio_risk
from .strength import build_strength, rule_table
from .workbook import build_workbook

HISTORY = 24          # months of risk and alerts kept for trends
FIRST_QUARTER = "2020-06-01"
EXPORT = Path(os.getenv("EXPORT_DIR", ROOT / "powerbi" / "data"))


class Busy(RuntimeError):
    """Another run is in progress."""


class Disagree(RuntimeError):
    """SQL and Python gave different results. Carries the table of checks."""


def last_month(today=None):
    return (pd.Timestamp(today or pd.Timestamp.now()).normalize() - pd.offsets.MonthEnd(1))


def parse_month(text=None, today=None):
    """'2026-11' -> 30 November 2026. Only finished months are allowed."""
    if not text:
        return last_month(today)
    month = pd.Timestamp(f"{text}-01") + pd.offsets.MonthEnd(0)
    if month > last_month(today):
        raise ValueError(f"{text} is not finished yet")
    if month < pd.Timestamp("2024-01-31"):
        raise ValueError("The first possible report month is 2024-01")
    return month


def _finish(run_id, status, message=None, workbook=None, release=None, summary=None):
    with db.connect() as c:
        c.execute("UPDATE report_run SET status=%s, message=%s, workbook=%s, workbook_hash=%s, release_file=%s, release_hash=%s, "
                  "summary=%s, finished_at=now() WHERE run_id=%s",
                  (status, message, workbook and workbook.name, workbook and _hash(workbook), release and release.name,
                   release and _hash(release), summary, run_id))


def _block(run_id, checks):
    """Log the checks and the reason. The tables of the last good run stay as they were."""
    with db.connect() as c:
        db.load(c, "data_check", checks.assign(run_id=run_id), clear=None)
    failed = checks[checks.status == "fail"]
    _finish(run_id, "blocked", "; ".join(f"{r.check_name}: {r.detail}" for r in failed.itertuples())[:500])


def run(month=None, download=True):
    """Returns the run as a dictionary. Errors are saved in the log and end with the status 'failed'."""
    month = parse_month(month)
    db.prepare()
    with db.psycopg.connect(db.URL, autocommit=True) as lock:
        if not lock.execute("SELECT pg_try_advisory_lock(20261225)").fetchone()[0]:
            raise Busy("Another run is in progress")
        lock.execute("UPDATE report_run SET status='failed', message='Stopped before it finished', finished_at=now() WHERE status='running'")
        run_id = lock.execute("INSERT INTO report_run (report_month, status) VALUES (%s, 'running') RETURNING run_id",
                              (month.date(),)).fetchone()[0]
        try:
            _run(run_id, month, download)
        except Exception as error:
            _finish(run_id, "failed", f"{type(error).__name__}: {error}"[:500])
    return describe(run_id)


def _run(run_id, month, download):
    if download:
        sources.download_all()
    facts, prices, fx = sources.read_facts(), sources.read_prices(), sources.read_fx()

    quarters = build_quarters(facts)
    quarters = quarters[quarters.period_end >= FIRST_QUARTER]
    months = [m for m in pd.date_range(end=month, periods=HISTORY, freq="ME")]
    latest = latest_periods(quarters, months)
    checks = run_checks(quarters, prices, fx, latest, month)
    if (checks.status == "fail").any():          # stop before any calculation
        return _block(run_id, checks)

    ratios = build_ratios(quarters)
    strength_areas, strength = build_strength(quarters)
    risk = company_risk(prices, months)
    portfolio = portfolio_risk(prices, fx, months)
    alerts = build_alerts(ratios, risk, latest)
    span = f"report_month BETWEEN '{months[0].date()}' AND '{months[-1].date()}'"
    folder = OUTPUT / f"{month:%Y-%m}"
    workbook = folder / f"Company_Report_{month:%Y-%m}_run{run_id}.xlsx"
    release = folder / f"Power_BI_files_{month:%Y-%m}_run{run_id}.zip"
    try:
        summary, warnings = _save(run_id, month, span, workbook, release, checks, facts=facts, prices=prices, fx=fx, quarters=quarters,
                                  ratios=ratios, strength_areas=strength_areas, strength=strength, latest=latest, risk=risk,
                                  portfolio=portfolio, alerts=alerts)
    except Disagree as error:
        return _block(run_id, error.args[0])
    except Exception:
        for path in (workbook, release):         # files of a run that was not saved
            path.unlink(missing_ok=True)
        raise
    _finish(run_id, "waiting", f"{warnings} data warnings to read before approval", workbook, release, summary)


def _save(run_id, month, span, workbook, release, checks, *, facts, prices, fx, quarters, ratios, strength_areas, strength, latest,
          risk, portfolio, alerts):
    """One transaction: load the tables, compare SQL with Python, write the files. Any problem undoes all of it."""
    with db.connect() as c:
        for company in COMPANIES:
            c.execute("INSERT INTO company VALUES (%s,%s,%s,%s,%s) ON CONFLICT (ticker) DO UPDATE SET cik=EXCLUDED.cik, "
                      "name=EXCLUDED.name, sector=EXCLUDED.sector, irish_domiciled=EXCLUDED.irish_domiciled",
                      (company["ticker"], company["cik"], company["name"], company["sector"], company.get("irish_domiciled", False)))
        db.load(c, "filing_fact", facts.drop(columns="tag_rank"))
        db.load(c, "price_daily", prices)
        db.load(c, "fx_daily", fx)
        db.load(c, "quarter_figure", quarters.astype({"quarter_days": "Int64", "prior_quarter_days": "Int64"}))
        db.load(c, "quarter_ratio", ratios)
        db.load(c, "strength_rule", rule_table())
        db.load(c, "strength_area", strength_areas)
        db.load(c, "strength_score", strength)
        db.load(c, "report_quarter", latest, span)
        db.load(c, "risk_monthly", risk, span)
        db.load(c, "portfolio_risk_monthly", portfolio, span)
        db.load(c, "alert", alerts, span)

        checks = pd.concat([checks, _sql_check(ratios, c), _strength_check(strength, c)], ignore_index=True)
        if (checks.status == "fail").any():
            raise Disagree(checks)               # undoes everything loaded above
        db.load(c, "data_check", checks.assign(run_id=run_id), clear=None)
        tables = report_tables(month, c)
        build_workbook(workbook, month, run_id, inputs=_inputs(tables.pop("figures")), checks=checks, **tables)
        write_release(release, month, checks, c)
        from .commentary import headline
        return headline(tables["companies"], tables["portfolio"], checks), int((checks.status == "warning").sum())


def _sql_check(ratios, connection=None):
    """Growth and margin are calculated in SQL as well. They must match Python. A row that only one side has is a difference."""
    sql = db.query("SELECT ticker, period_end, revenue_growth, margin, profit_line FROM v_profit_bridge", connection=connection)
    sql["period_end"] = pd.to_datetime(sql.period_end)
    wide = ratios.pivot(index=["ticker", "period_end"], columns="ratio", values="value").reset_index()
    both = sql.merge(wide, on=["ticker", "period_end"], how="outer")
    margin = np.where(both.profit_line == "Operating income", both.operating_margin, both.pretax_margin)
    wrong = []
    for name, a, b in (("growth", both.revenue_growth, both.revenue_growth_yoy), ("margin", both.margin, pd.Series(margin))):
        bad = (a.isna() != b.isna()) | ((a - b).abs() > 1e-9)
        wrong += [f"{r.ticker} {r.period_end:%Y-%m-%d} {name}" for r in both[bad.to_numpy()].itertuples()]
    return pd.DataFrame([dict(check_name="SQL and Python give the same growth and margin", critical=True,
                              status="fail" if wrong else "pass", problems=len(wrong),
                              detail="; ".join(wrong[:12]) if wrong else f"{len(both)} quarters")])


def _strength_check(strength, connection=None):
    """The Financial Strength Score is calculated in SQL as well, from the same clean quarters."""
    sql = db.query("SELECT * FROM v_strength_check", connection=connection)
    sql["period_end"] = pd.to_datetime(sql.period_end)
    both = strength.merge(sql, on=["ticker", "period_end"], how="outer", suffixes=("", "_sql"))
    scored = both.score.notna()
    bad = (~np.isclose(both.weight_used, both.weight_used_sql)) | (scored & ~np.isclose(both.score, both.average_points, atol=1e-6))
    wrong = [f"{r.ticker} {r.period_end:%Y-%m-%d}" for r in both[bad].itertuples()]
    return pd.DataFrame([dict(check_name="SQL and Python give the same strength score", critical=True,
                              status="fail" if wrong else "pass", problems=len(wrong),
                              detail="; ".join(wrong[:12]) if wrong else f"{int(scored.sum())} scores")])


def report_tables(month, connection=None):
    """Everything the workbook needs for one month, read back from the database."""
    m = (month.date(),)

    def query(sql, params):
        return db.query(sql, params, connection)
    return dict(
        companies=query("SELECT * FROM v_company_month WHERE report_month=%s ORDER BY sector, name", m),
        ratios=query("SELECT r.* FROM quarter_ratio r JOIN report_quarter q USING (ticker, period_end) WHERE q.report_month=%s", m),
        risk=query("SELECT * FROM v_risk_change WHERE report_month=%s", m),
        portfolio=query("SELECT * FROM portfolio_risk_monthly WHERE report_month=%s ORDER BY currency DESC", m),
        history=query("SELECT * FROM portfolio_risk_monthly WHERE report_month BETWEEN %s - 731 AND %s", m * 2),
        alerts=query("SELECT * FROM alert WHERE report_month=%s", m),
        positions=query("SELECT * FROM v_sector_position WHERE report_month=%s", m),
        strength=query("SELECT * FROM v_strength_month WHERE report_month=%s", m),
        figures=query("""
            SELECT f.ticker, f.metric, f.value, f.prior_year, f.ttm, old.value AS equity_year_ago
            FROM quarter_figure f
            JOIN report_quarter q USING (ticker, period_end)
            LEFT JOIN quarter_figure old
                   ON old.ticker = f.ticker AND old.metric = f.metric AND f.metric = 'total_equity'
                  AND old.period_end BETWEEN f.period_end - 374 AND f.period_end - 354
            WHERE q.report_month=%s""", m))


def _inputs(figures):
    return {(r.ticker, source, r.metric): getattr(r, source) for r in figures.itertuples()
            for source in ("value", "prior_year", "ttm", "equity_year_ago") if pd.notna(getattr(r, source))}


def _hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def workbook_path(run_id):
    row = db.query("SELECT report_month, workbook FROM report_run WHERE run_id=%s", (run_id,))
    if row.empty or not row.workbook[0]:
        return None
    return OUTPUT / f"{row.report_month[0]:%Y-%m}" / row.workbook[0]


def describe(run_id):
    """Status, summary and checks of a run, ready for JSON. The summary was saved with the run, so later runs cannot change it."""
    runs = db.query("SELECT * FROM report_run WHERE run_id=%s", (run_id,))
    if runs.empty:
        return None
    row = runs.iloc[0]
    checks = db.query("SELECT check_name, critical, status, problems, detail FROM data_check WHERE run_id=%s ORDER BY critical DESC, check_name", (run_id,))
    result = {"run_id": int(run_id), "month": f"{row.report_month:%Y-%m}", "status": row.status, "message": row.message,
              "workbook": row.workbook, "decided_by": row.decided_by,
              "checks": checks[checks.status != "pass"].to_dict("records"), "summary": row.summary or []}
    return result


def decide(run_id, approve, person, note=None):
    """A named person approves or rejects. Only a waiting run can be decided, and only once.

    Approval releases the Power BI files that were made and hashed with this run, not whatever is in the database now.
    If the files cannot be written, the approval is undone and can be tried again.
    """
    if not person or not person.strip():
        raise ValueError("A name is needed")
    path = workbook_path(run_id)
    with db.connect() as c:
        row = c.execute("SELECT status, workbook_hash, release_file FROM report_run WHERE run_id=%s FOR UPDATE", (run_id,)).fetchone()
        if row is None:
            raise LookupError(f"Run {run_id} does not exist")
        if row[0] != "waiting":
            raise ValueError(f"Run {run_id} is {row[0]}, not waiting for a decision")
        newest = c.execute("SELECT max(run_id) FROM report_run WHERE status IN ('waiting', 'approved')").fetchone()[0]
        if approve and newest != run_id:
            raise ValueError(f"Run {newest} is newer. Approve that one instead")
        if approve and (path is None or not path.exists() or _hash(path) != row[1]):
            raise ValueError("The workbook was changed or deleted after the run")
        if approve and row[2] is None:
            raise ValueError("This run was made by an older version without its own Power BI files. Make a new run")
        c.execute("UPDATE report_run SET status=%s, decided_by=%s, decided_at=now(), decision_note=%s WHERE run_id=%s",
                  ("approved" if approve else "rejected", person.strip(), note, run_id))
        if approve:
            publish(c)
    return describe(run_id)


def publish(connection=None):
    """Copy the files of the newest approved month to the Power BI folder. Returns the folder."""
    row = db.query("SELECT run_id, report_month, release_file, release_hash FROM report_run WHERE status='approved' "
                   "ORDER BY report_month DESC, run_id DESC LIMIT 1", connection=connection)
    if row.empty:
        raise ValueError("No run has been approved yet")
    r = row.iloc[0]
    source = OUTPUT / f"{r.report_month:%Y-%m}" / str(r.release_file)
    if not r.release_file or not source.exists() or _hash(source) != r.release_hash:
        raise ValueError(f"The Power BI files of run {r.run_id} are missing or were changed after the run")
    EXPORT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=EXPORT.parent) as unpacked, zipfile.ZipFile(source) as pack:
        pack.extractall(unpacked)                # everything is unpacked before the first old file is replaced
        for name in pack.namelist():
            os.replace(Path(unpacked) / name, EXPORT / name)
    return EXPORT


def write_release(path, month, checks, connection):
    """The CSV files for Power BI, in one zip. Share prices themselves are not included, only figures calculated from them."""
    newest = f"DATE '{month.date()}'"
    recent = f"BETWEEN {newest} - 731 AND {newest}"
    queries = {
        "company": "SELECT ticker, name, sector, irish_domiciled FROM company ORDER BY sector, name",
        "company_month": f"SELECT report_month, ticker, period_end, filed, revenue, revenue_last_year, revenue_growth, profit_line, profit, "
                         f"profit_last_year, margin, margin_last_year, profit_change, growth_effect, margin_effect, high_alerts, medium_alerts, "
                         f"accession FROM v_company_month WHERE report_month {recent} ORDER BY 1, 2",
        # One profit line per company for the whole chart: the line of its latest quarter. A quarter without it stays empty.
        "quarter": f"SELECT b.ticker, b.period_end, b.revenue, b.revenue_growth, b.revenue_growth_on_quarter, now.profit_line, "
                   f"p.profit, p.profit / NULLIF(b.revenue, 0) AS margin, b.net_income, b.operating_cash_flow "
                   f"FROM v_profit_bridge b "
                   f"JOIN v_company_month now ON now.ticker = b.ticker AND now.report_month = {newest} "
                   f"CROSS JOIN LATERAL (SELECT CASE WHEN now.profit_line = 'Operating income' THEN b.operating_income ELSE b.pretax_income END AS profit) p "
                   f"WHERE b.filed <= {newest} AND b.period_end >= '2021-06-01' ORDER BY 1, 2",
        "ratio_month": f"SELECT q.report_month, r.ticker, r.ratio, r.value, r.year_ago, p.sector_median, p.sector_rank, r.reason "
                       f"FROM quarter_ratio r JOIN report_quarter q USING (ticker, period_end) "
                       f"LEFT JOIN v_sector_position p USING (report_month, ticker, ratio) "
                       f"WHERE q.report_month {recent} AND r.ratio <> 'operating_cash_flow_ttm' ORDER BY 1, 2, 3",
        "risk_month": f"SELECT * FROM v_risk_change WHERE report_month {recent} ORDER BY report_month, ticker",
        "portfolio_month": f"SELECT * FROM portfolio_risk_monthly WHERE report_month {recent} ORDER BY report_month, currency",
        "strength": f"SELECT report_month, ticker, score, score_year_ago, weight_used, strong_text, weak_text, missing_text "
                    f"FROM v_strength_month WHERE report_month {recent} ORDER BY 1, 2",
        "strength_area": f"SELECT q.report_month, a.ticker, r.label AS area, r.weight, a.measure, a.points, a.reason FROM strength_area a "
                         f"JOIN strength_rule r USING (area) JOIN report_quarter q USING (ticker, period_end) "
                         f"WHERE q.report_month {recent} ORDER BY 1, 2, 4 DESC, 3",
        "alert": f"SELECT report_month, ticker, severity, code, message FROM alert WHERE report_month {recent} ORDER BY 1, 3, 2, 4",
    }
    tables = {name: db.query(sql, connection=connection) for name, sql in queries.items()}
    tables["data_check"] = checks.assign(critical=np.where(checks.critical, "yes", "no")).sort_values(
        ["critical", "check_name"], ascending=[False, True])[["check_name", "critical", "status", "problems", "detail"]]
    from .commentary import company_comment
    latest = db.query(f"SELECT * FROM v_company_month WHERE report_month = {newest} ORDER BY sector, name", connection=connection)
    tables["comment"] = pd.DataFrame({"ticker": latest.ticker, "comment": [company_comment(r) for r in latest.itertuples()]})
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as pack:
        for name, table in tables.items():
            pack.writestr(f"{name}.csv", table.to_csv(index=False, lineterminator="\n"))
    return path
