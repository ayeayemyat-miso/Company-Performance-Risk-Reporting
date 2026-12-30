# Company Performance and Risk Reporting

A reporting process, designed to run monthly, for 20 US-listed companies. It collects their published accounts and share prices, checks the data, calculates ratios and market risk, and produces an Excel pack and a Power BI report. The Power BI files are released only when a person approves the run, and they are the exact files that were made with that run.

**Python, PostgreSQL (SQL), Excel, Power BI, Docker, n8n**

> Educational project with public data. Not investment advice.

![Power BI overview](docs/images/overview.jpg)

## What it answers

- Which companies' revenue and profit changed, and was it sales growth or margin?
- Which companies need a closer look this month, and why?
- How much could an equal-weight portfolio lose on a bad day, and does that estimate hold up against what happened?
- How strong are each company's finances, from 0 to 100, and what pulls the score down?
- Can the figures be trusted? Each company row shows its newest filing number. Quarter 4 and 12-month figures also use earlier filings.

## Result for November 2026

| | |
|---|---|
| Companies with higher revenue than a year ago | 19 of 20 |
| On the review list | 9, of which 4 have a high alert |
| Portfolio return in the month | -1.7% (US dollars), +0.8% (euro), equal weights set back every day, no costs |
| One-day 95% VaR | 1.12%. In the last 250 days, 14 losses were larger than the VaR of the evening before (12.5 expected) |
| Financial Strength Score | 18 of 20 scored. Highest NVIDIA 99, lowest Pfizer 35 |
| Data checks | 12 passed, 5 warnings, 0 failed |

Example of the written comment, made by fixed rules from the figures: *"Revenue rose 9.2% to $9.4bn. Operating income fell $217m: sales growth added $217m and a lower margin took away $434m."* (Linde)

## How it works

```mermaid
flowchart LR
    A[SEC filings<br>Yahoo prices<br>ECB exchange rate] --> B[Python<br>clean quarters]
    B --> C{Data checks}
    C -- critical check fails --> X[Blocked<br>only the reason is logged]
    C -- pass --> D[(PostgreSQL<br>SQL views)]
    D --> E[Excel pack]
    E --> F{Person approves}
    F -- yes --> G[Power BI files<br>of that run]
    F -- no --> R[Rejected<br>nothing is released]
```

n8n starts the run on day 5 of each month and asks for approval in Telegram. The same steps work from the command line without n8n.

## The hard part: clean quarters from real filings

US companies do not publish a simple table of quarters.

| Problem | What the project does |
|---|---|
| The annual report has no fourth quarter | Quarter 4 = full year less nine months |
| Cash flow is published for the year to date | Subtracts the previous year to date |
| Companies restate past years | Compares with last year's figure in the *same* filing |
| A restatement in the middle of a year makes subtraction wrong | Leaves the value empty with a reason, never a guess |
| Reports published later must not change an old report | Uses only filings and prices up to the month end |
| "Interest expense" means different things | One rule: interest on debt and finance leases, before interest income. Walmart's two lines are added. Linde and Eaton publish it only net, so they get no interest cover |

## Financial Strength Score

One score per company and quarter from five areas: leverage, cash flow, profitability, interest cover and liquidity. The rules are my own and are written with reasons in [config/strength.yaml](config/strength.yaml). It is not a credit rating. When too much data is missing there is no score, only the reason.

I fixed the rules first and then compared the order of 18 companies with their published S&P ratings. The orders are partly similar (Spearman 0.56, and 0.37 for the 12 companies with a rating from the last year). With so few companies, all investment grade, this proves little. Method, differences and limits: [docs/strength_score.md](docs/strength_score.md).

![Financial strength page](docs/images/financial_strength.jpg)

## Power BI report

| Company detail | Market risk |
|---|---|
| ![Company detail](docs/images/company_detail.jpg) | ![Market risk](docs/images/market_risk.jpg) |

The model, measures and pages are written as code in `tools/build_powerbi.py`. Two more pages show the Financial Strength Score and every [data check](docs/images/data_quality.jpg).

## Controls

- **Critical checks** block the run: missing company, missing key figure, duplicates, a balance sheet that does not balance, old, empty or missing prices and exchange rates, and SQL and Python disagreeing. The tables are saved in one transaction, so a blocked run changes nothing.
- **Warnings** go to the approver: restated accounts, a longer quarter than last year, unusual net income, large price moves.
- **What the checks cannot see.** Python, SQL and Excel start from the same clean quarters. They find formula mistakes, not a wrong item picked from a filing. For that there is a comparison with fourth quarters that some companies print, and with [published results of five companies](docs/figure_check.md).
- **Formulas calculated more than once.** Ratios and scores are live Excel formulas and are compared with Python inside the workbook (200 of 200 agree after Excel calculates; the program itself cannot see this result). Growth, margin and the strength score are also calculated in SQL and must match Python for every quarter, or the run is blocked.
- **Approval.** Each run is logged with the name given, the time and a note. The workbook itself has no field to sign. A run can be decided once, an old run cannot be approved while a newer one is open or approved, and a workbook or Power BI file that was changed after the run is refused. The name is typed in, not proved: anyone in the Telegram chat could press the button, so it must be a private chat.
- **Tests:** 100 automated tests, including the full process with deliberately damaged data.

The Docker service and the n8n workflow were tested together on one computer with n8n 3.7.6 and a stand-in for Telegram:

| Case | Result |
|---|---|
| The schedule starts the run, the approver presses Approve | Approved, Power BI files written |
| Reject | Rejected, nothing released |
| Approval link changed by hand, or pressed twice | Refused, the first decision stays |
| No answer before the time limit | Still waiting, nothing released |
| One price damaged on purpose | Blocked, the message names the company and date |
| Two runs at once, or the service is down | A message says what went wrong |

This test was done before the corrections of 26 and 30 December 2026. After them only the automated tests were repeated. It has not yet run on a server or with a real Telegram bot.

I also compared the latest figures of five companies with results published elsewhere. See [docs/figure_check.md](docs/figure_check.md).

## Run it

Needs Python 3.12 and Docker.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
docker run -d --name cprr-dev-db -e POSTGRES_USER=reporting -e POSTGRES_PASSWORD=reporting -e POSTGRES_DB=reporting -p 127.0.0.1:5433:5432 postgres:17-alpine

.venv\Scripts\python -m reporting run --month 2026-11
.venv\Scripts\python -m reporting approve 1 --by "Your name"
.venv\Scripts\python -m pytest
```

The run writes the workbook to `output/2026-11/`. Approval writes the Power BI files to `powerbi/data/`. Then run `python tools/build_powerbi.py`, open `powerbi/CompanyReport.pbip` and press Refresh.

With n8n on a server: copy `.env.example` to `.env`, fill it in, run `docker compose up -d --build`, and import `n8n/monthly_report.json`. Add two credentials in n8n: a header credential (`X-API-Key`) and a Telegram bot.

## Where things are

| | |
|---|---|
| `config/` | Companies, SEC item names and exceptions, alert rules |
| `reporting/quarters.py` | Filings to clean quarters |
| `reporting/ratios.py`, `risk.py`, `review.py` | Ratios, market risk, alerts and data checks |
| `reporting/strength.py`, `config/strength.yaml` | Financial Strength Score and its rules |
| `sql/` | Tables and views: profit bridge, sector rank, month-on-month change |
| `reporting/pipeline.py`, `api.py` | One run from start to approval, and the web service for n8n |
| `reporting/workbook.py` | Excel pack |
| `reporting/formula_values.py` | Saves the result beside each formula, so a preview or Protected View shows the numbers too |
| `tools/build_powerbi.py` | Power BI model, measures and pages as code |
| `n8n/` | Workflow |

## Limits

- 20 companies chosen by hand, all large and successful today. The portfolio return is therefore flattering, and sector ranks compare only 4 companies.
- Prices come from one free source (Yahoo Finance) meant for personal use. The prices are not in this repository. Returns, volatility and VaR calculated from them are.
- Six companies do not report operating income. Pre-tax income is used for them and labelled.
- Some ratios are empty because the item is not in the SEC data under a known name, or because the accounts were restated. This is on the careful side: some of Honeywell's 12-month figures could probably be worked out by hand.
- Revenue is the total line. For ConocoPhillips and Chevron it includes other income and shares of joint ventures.
- NVIDIA filed its October quarter in December, so the November report still shows its July quarter (growth 105.9%).
- Medtronic's quarter has 97 days against 90 a year ago. Its growth of 13.7% includes the extra week, and the report says so.
- Historical VaR assumes the next day resembles the last 500 days, so it reacts slowly. The breach count was not acceptable (p-value below 0.05) in 4 of the last 24 months in dollars and in 16 of 24 in euro: 7 with too many breaches, up to 21, and 9 with too few, down to 4. The 250-day periods overlap, so these are not separate tests.
- The project was built in December 2026. Earlier months are calculated afterwards from filings of that time, not reports that were really sent.
- Alert limits and strength score rules are my own choices, not a market standard.
- Four companies (Accenture, Medtronic, Eaton, Trane) are legally based in Ireland but listed in the US and report in dollars. This is not Irish market data.
