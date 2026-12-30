"""The full process through the web service: run, refuse, approve, block. Uses its own database, reporting_test."""
import io
import os

import openpyxl
import psycopg
import pytest

from reporting.config import RAW

ADMIN = "postgresql://reporting:reporting@127.0.0.1:5433/reporting"
KEY = {"X-API-Key": "test-key"}


def database_is_up():
    try:
        psycopg.connect(ADMIN, connect_timeout=3).close()
        return True
    except psycopg.OperationalError:
        return False


pytestmark = [pytest.mark.database,
              pytest.mark.skipif(not (RAW / "prices.csv").exists(), reason="Run a download first"),
              pytest.mark.skipif(not database_is_up(), reason="Start the development database first")]


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    from fastapi.testclient import TestClient

    from reporting import api, db, pipeline, sources
    with psycopg.connect(ADMIN, autocommit=True) as c:
        c.execute("DROP DATABASE IF EXISTS reporting_test")
        c.execute("CREATE DATABASE reporting_test")
    folder = tmp_path_factory.mktemp("reports")
    patch = pytest.MonkeyPatch()
    patch.setattr(db, "URL", ADMIN + "_test")
    patch.setattr(pipeline, "OUTPUT", folder)
    patch.setattr(pipeline, "EXPORT", folder / "powerbi")
    patch.setenv("REPORT_API_KEY", KEY["X-API-Key"])
    facts = sources.read_facts()       # read the large files once, the tests do not change them
    patch.setattr(sources, "read_facts", lambda: facts.copy())
    db.prepare()
    yield TestClient(api.app)
    patch.undo()


@pytest.fixture(scope="module")
def run(client):
    return client.post("/runs", json={"month": "2026-11", "download": False}, headers=KEY).json()


def test_key_is_needed(client):
    assert client.post("/runs", json={}).status_code == 401
    assert client.get("/runs/1", headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.get("/health").status_code == 200


def test_wrong_input_is_refused(client):
    assert client.post("/runs", json={"month": "2026-13"}, headers=KEY).status_code == 422
    assert client.post("/runs", json={"month": "2099-01"}, headers=KEY).status_code == 422
    assert client.get("/runs/999", headers=KEY).status_code == 404


def test_run_waits_for_a_person(client, run):
    from reporting import db
    assert run["status"] == "waiting" and len(run["summary"]) == 4
    report = client.get(f"/runs/{run['run_id']}/report", headers=KEY).content
    live, shown = (openpyxl.load_workbook(io.BytesIO(report), data_only=values) for values in (False, True))
    results = [shown["Reconciliation"][f"F{r}"].value for r in range(6, live["Reconciliation"].max_row + 1)]
    assert live["Reconciliation"]["F6"].value.startswith("=") and set(results) == {"OK"}     # shown without opening Excel
    assert isinstance(shown["Summary"]["C10"].value, float)
    counts = db.query("SELECT (SELECT count(*) FROM company) c, (SELECT count(*) FROM risk_monthly) r, "
                      "(SELECT count(*) FROM report_quarter) q").iloc[0]
    assert (counts.c, counts.r, counts.q) == (20, 480, 480)


def test_workbook_reads_like_a_finished_report(client, run):
    """No columns to fill in (a changed file is refused), no comment cut off, and the change is the difference of the scores shown."""
    book = openpyxl.load_workbook(io.BytesIO(client.get(f"/runs/{run['run_id']}/report", headers=KEY).content), data_only=True)
    assert [c.value for c in book["Review list"][4]] == ["Company", "Severity", "Alert"]
    assert (book["Reconciliation"]["A3"].value, book["Reconciliation"]["B3"].value) == ("Differences found:", 0)
    for row in range(5, 25):
        comment = book["Performance"].cell(row, 14).value
        assert book["Performance"].row_dimensions[row].height >= 15 * len(comment) / 70, comment
    for row in range(10, 30):
        score, before, change = (book["Financial strength"].cell(row, i).value for i in (2, 3, 4))
        if isinstance(score, float) and before is not None:
            assert change == int(score + 0.5) - int(before + 0.5)


def test_bridge_adds_up_for_every_quarter(run):
    from reporting import db
    gap = db.query("SELECT max(abs(growth_effect + margin_effect - profit_change)) AS gap FROM v_profit_bridge").gap[0]
    assert gap < 0.01      # one cent


def test_sql_calculates_the_same_strength_score(run):
    from reporting import db
    both = db.query("SELECT s.score, c.average_points, s.weight_used, c.weight_used AS sql_weight FROM strength_score s "
                    "JOIN v_strength_check c USING (ticker, period_end)")
    assert (both.weight_used == both.sql_weight).all() and both.score.notna().sum() > 300
    assert (both.score - both.average_points).abs().max() < 1e-6
    # Caterpillar's total debt is not in the data, so it must have no score in any quarter
    assert db.query("SELECT count(score) AS n FROM strength_score WHERE ticker = 'CAT'").n[0] == 0


def test_second_run_changes_nothing(client, run):
    from reporting import db
    sql = "SELECT * FROM v_company_month ORDER BY report_month, ticker"
    before = db.query(sql)
    again = client.post("/runs", json={"month": "2026-11", "download": False}, headers=KEY).json()
    assert again["status"] == "waiting" and db.query(sql).equals(before)
    # the older run can no longer be approved
    old = client.post(f"/runs/{run['run_id']}/decision", json={"approve": True, "person": "Tester"}, headers=KEY)
    assert old.status_code == 409


def test_changed_workbook_cannot_be_approved_then_good_one_can(client, run):
    from reporting import db, pipeline
    newest = int(db.query("SELECT max(run_id) AS n FROM report_run").n[0])
    path = pipeline.workbook_path(newest)
    original = path.read_bytes()
    path.write_bytes(original + b"x")
    decision = {"approve": True, "person": "Tester"}
    assert client.post(f"/runs/{newest}/decision", json=decision, headers=KEY).status_code == 409
    path.write_bytes(original)
    done = client.post(f"/runs/{newest}/decision", json=decision, headers=KEY).json()
    assert (done["status"], done["decided_by"]) == ("approved", "Tester")
    assert client.post(f"/runs/{newest}/decision", json=decision, headers=KEY).status_code == 409   # only once
    assert len(list(pipeline.EXPORT.glob("*.csv"))) == 11


def test_bad_data_blocks_the_report(client, run, monkeypatch):
    from reporting import db, sources
    good = sources.read_prices()
    monkeypatch.setattr(sources, "read_prices", lambda: good[~((good.ticker == "KO") & (good.date > "2026-11-10"))])
    before = db.query("SELECT count(*) AS n FROM price_daily").n[0]
    result = client.post("/runs", json={"month": "2026-11", "download": False}, headers=KEY).json()
    assert result["status"] == "blocked" and "KO" in result["message"] and result["workbook"] is None
    assert db.query("SELECT count(*) AS n FROM price_daily").n[0] == before        # nothing was overwritten
    assert client.post(f"/runs/{result['run_id']}/decision", json={"approve": True, "person": "T"}, headers=KEY).status_code == 409


def test_download_error_is_logged_as_failed(client, run, monkeypatch):
    from reporting import sources

    def broken():
        raise sources.SourceError("SEC did not answer")
    monkeypatch.setattr(sources, "download_all", broken)
    result = client.post("/runs", json={"month": "2026-11"}, headers=KEY).json()
    assert result["status"] == "failed" and "SEC did not answer" in result["message"]


def test_two_runs_at_once_are_refused(client, run):
    from reporting import db
    with psycopg.connect(db.URL, autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(20261225)")
        assert client.post("/runs", json={"month": "2026-11", "download": False}, headers=KEY).status_code == 409


def start(client):
    return client.post("/runs", json={"month": "2026-11", "download": False}, headers=KEY).json()


def decide(client, run_id, approve=True):
    return client.post(f"/runs/{run_id}/decision", json={"approve": approve, "person": "Tester"}, headers=KEY)


def test_disagreement_between_sql_and_python_undoes_everything(client, run, monkeypatch):
    from reporting import db, pipeline
    real, sql = pipeline.build_ratios, "SELECT * FROM quarter_ratio ORDER BY ticker, period_end, ratio"
    before = db.query(sql)

    def wrong(quarters):
        table = real(quarters)
        table.loc[(table.ticker == "KO") & (table.ratio == "revenue_growth_yoy"), "value"] += 0.01
        return table
    monkeypatch.setattr(pipeline, "build_ratios", wrong)
    result = start(client)
    assert result["status"] == "blocked" and "SQL and Python" in result["message"] and "KO" in result["message"]
    assert db.query(sql).equals(before)                                       # the tables still hold the last good run
    assert not list(pipeline.OUTPUT.rglob(f"*run{result['run_id']}.*"))       # and there is no file to send by mistake


def test_approval_releases_the_files_of_that_run_only(client, run, monkeypatch):
    """Run A waits. Run B has other prices and is rejected. Approving A must release A's figures, not B's."""
    import zipfile

    from reporting import db, pipeline, sources
    a = start(client)
    good = sources.read_prices()
    changed = good.copy()
    changed.loc[(changed.ticker == "KO") & (changed.date == "2026-11-30"), "adj_close"] *= 1.10
    monkeypatch.setattr(sources, "read_prices", lambda: changed)
    b = start(client)
    assert b["status"] == "waiting" and b["summary"] != a["summary"]
    assert client.get(f"/runs/{a['run_id']}", headers=KEY).json()["summary"] == a["summary"]
    assert decide(client, a["run_id"]).status_code == 409                     # B is newer and still open
    assert decide(client, b["run_id"], approve=False).json()["status"] == "rejected"

    files = {r: pipeline.OUTPUT / "2026-11" / f"Power_BI_files_2026-11_run{r}.zip" for r in (a["run_id"], b["run_id"])}
    original = files[a["run_id"]].read_bytes()
    files[a["run_id"]].write_bytes(files[b["run_id"]].read_bytes())
    assert decide(client, a["run_id"]).status_code == 409                     # swapped files are refused
    assert client.get(f"/runs/{a['run_id']}", headers=KEY).json()["status"] == "waiting"      # and the approval is undone
    files[a["run_id"]].write_bytes(original)

    assert decide(client, a["run_id"]).json()["status"] == "approved"
    with zipfile.ZipFile(files[a["run_id"]]) as own, zipfile.ZipFile(files[b["run_id"]]) as other:
        assert own.read("risk_month.csv") != other.read("risk_month.csv")
        assert all((pipeline.EXPORT / n).read_bytes() == own.read(n) for n in own.namelist())
    assert len(db.query("SELECT 1 AS x FROM report_run WHERE status='approved'")) >= 1


def test_margin_chart_uses_one_profit_line_per_company(client, run):
    import pandas as pd

    from reporting import pipeline
    table = pd.read_csv(pipeline.EXPORT / "quarter.csv")
    assert (table.groupby("ticker").profit_line.nunique() == 1).all()
    sherwin = table[(table.ticker == "SHW") & table.period_end.between("2024-06-30", "2025-03-31")]
    assert set(sherwin.profit_line) == {"Pre-tax income"}
