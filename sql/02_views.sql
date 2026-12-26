-- Views. The analysis that the Excel pack and Power BI read.

DROP VIEW IF EXISTS v_strength_month, v_strength_check, v_company_month, v_risk_change, v_sector_position, v_profit_bridge, v_quarter CASCADE;

-- One row per company and quarter. MAX ... FILTER turns rows into columns.
CREATE VIEW v_quarter AS
SELECT
    q.ticker, c.name, c.sector, q.period_end,
    MAX(q.filed) AS filed,
    MAX(q.quarter_days) AS quarter_days,
    MAX(q.prior_quarter_days) AS prior_quarter_days,
    MAX(q.value)      FILTER (WHERE metric = 'operating_income')    AS operating_income,
    MAX(q.value)      FILTER (WHERE metric = 'pretax_income')       AS pretax_income,
    MAX(q.value)      FILTER (WHERE metric = 'revenue')             AS revenue,
    MAX(q.prior_year) FILTER (WHERE metric = 'revenue')             AS revenue_last_year,
    MAX(q.value)      FILTER (WHERE metric = 'net_income')          AS net_income,
    MAX(q.value)      FILTER (WHERE metric = 'operating_cash_flow') AS operating_cash_flow,
    -- Some companies do not report operating income. Pre-tax income is used for them, and named.
    CASE WHEN COUNT(q.value) FILTER (WHERE metric = 'operating_income') = 1
         THEN 'Operating income' ELSE 'Pre-tax income' END AS profit_line,
    COALESCE(MAX(q.value) FILTER (WHERE metric = 'operating_income'),
             MAX(q.value) FILTER (WHERE metric = 'pretax_income'))  AS profit,
    CASE WHEN COUNT(q.value) FILTER (WHERE metric = 'operating_income') = 1
         THEN MAX(q.prior_year) FILTER (WHERE metric = 'operating_income')
         ELSE MAX(q.prior_year) FILTER (WHERE metric = 'pretax_income') END AS profit_last_year
FROM quarter_figure q
JOIN company c USING (ticker)
GROUP BY q.ticker, c.name, c.sector, q.period_end;

-- Why did profit change? Split into sales growth and margin.
--   growth effect = change in revenue x last year's margin
--   margin effect = change in margin  x this year's revenue
-- The two add up exactly to the change in profit.
CREATE VIEW v_profit_bridge AS
SELECT
    v.*,
    revenue / NULLIF(revenue_last_year, 0) - 1                                  AS revenue_growth,
    revenue / NULLIF(LAG(revenue) OVER by_company, 0) - 1                       AS revenue_growth_on_quarter,
    profit / NULLIF(revenue, 0)                                                 AS margin,
    profit_last_year / NULLIF(revenue_last_year, 0)                             AS margin_last_year,
    profit - profit_last_year                                                   AS profit_change,
    (revenue - revenue_last_year) * profit_last_year / NULLIF(revenue_last_year, 0) AS growth_effect,
    profit - profit_last_year * revenue / NULLIF(revenue_last_year, 0)          AS margin_effect
FROM v_quarter v
WINDOW by_company AS (PARTITION BY ticker ORDER BY period_end);

-- Position inside the sector for the quarter used in each monthly report. Rank 1 is the best.
CREATE VIEW v_sector_position AS
WITH reported AS (
    SELECT m.report_month, c.sector, r.ticker, r.ratio, r.value,
           CASE WHEN r.ratio = 'liabilities_to_equity' THEN -r.value ELSE r.value END AS score
    FROM report_quarter m
    JOIN quarter_ratio r USING (ticker, period_end)
    JOIN company c USING (ticker)
    WHERE r.value IS NOT NULL AND r.ratio <> 'operating_cash_flow_ttm'
),
middle AS (
    SELECT report_month, sector, ratio,
           PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY value) AS sector_median,
           COUNT(*) AS companies
    FROM reported
    GROUP BY report_month, sector, ratio
)
SELECT r.report_month, r.sector, r.ticker, r.ratio, r.value, m.sector_median, m.companies,
       RANK() OVER (PARTITION BY r.report_month, r.sector, r.ratio ORDER BY r.score DESC) AS sector_rank
FROM reported r
JOIN middle m USING (report_month, sector, ratio);

-- Risk this month against last month.
CREATE VIEW v_risk_change AS
SELECT r.*,
       var_95_1d     - LAG(var_95_1d)     OVER by_company AS var_change,
       volatility_1y - LAG(volatility_1y) OVER by_company AS volatility_change
FROM risk_monthly r
WINDOW by_company AS (PARTITION BY ticker ORDER BY report_month);

-- The Financial Strength Score, calculated a second time from the same clean quarters. Every run compares it with Python.
-- This finds mistakes in the formulas, not in the quarters themselves.
CREATE VIEW v_strength_check AS
WITH figures AS (
    SELECT ticker, period_end,
        MAX(value) FILTER (WHERE metric = 'assets')              AS assets,
        MAX(value) FILTER (WHERE metric = 'total_equity')        AS equity,
        MAX(value) FILTER (WHERE metric = 'current_assets')      AS current_assets,
        MAX(value) FILTER (WHERE metric = 'current_liabilities') AS current_liabilities,
        MAX(value) FILTER (WHERE metric = 'debt_long')
          + COALESCE(MAX(value) FILTER (WHERE metric = 'debt_current'),
                     SUM(value) FILTER (WHERE metric IN ('debt_short', 'debt_long_current'))) AS debt,
        MAX(ttm) FILTER (WHERE metric = 'operating_cash_flow')   AS cash_flow,
        MAX(ttm) FILTER (WHERE metric = 'interest_expense')      AS interest,
        COALESCE(MAX(ttm) FILTER (WHERE metric = 'pretax_income')
                   + COALESCE(MAX(ttm) FILTER (WHERE metric = 'interest_expense'), MAX(ttm) FILTER (WHERE metric = 'net_interest')),
                 MAX(ttm) FILTER (WHERE metric = 'operating_income')) AS profit
    FROM quarter_figure
    GROUP BY ticker, period_end
),
measures AS (
    SELECT f.ticker, f.period_end, m.area, m.measure::double precision AS measure, m.fixed_points
    FROM figures f
    CROSS JOIN LATERAL (VALUES
        ('leverage',       CASE WHEN equity > 0 THEN debt / (debt + equity) END, CASE WHEN equity <= 0 AND debt > 0 THEN 0 END),
        ('cash_flow',      cash_flow / NULLIF(debt, 0),                          CASE WHEN debt = 0 THEN CASE WHEN cash_flow > 0 THEN 100 ELSE 0 END END),
        ('profitability',  profit / NULLIF(assets, 0),                           NULL),
        ('interest_cover', CASE WHEN interest > 0 THEN profit / interest END,    NULL),
        ('liquidity',      current_assets / NULLIF(current_liabilities, 0),      NULL)
    ) AS m (area, measure, fixed_points)
),
points AS (
    SELECT m.ticker, m.period_end, m.area, r.weight,
           -- GREATEST and LEAST skip NULL, so without this CASE a missing figure would get 0 points
           COALESCE(m.fixed_points, CASE WHEN m.measure IS NOT NULL THEN
               100 * LEAST(1, GREATEST(0, (m.measure - r.weak) / (r.strong - r.weak))) END) AS points
    FROM measures m
    JOIN strength_rule r USING (area)
)
SELECT ticker, period_end,
       COALESCE(SUM(weight) FILTER (WHERE points IS NOT NULL), 0) AS weight_used,
       SUM(points * weight) / NULLIF(SUM(weight) FILTER (WHERE points IS NOT NULL), 0) AS average_points
FROM points
GROUP BY ticker, period_end;

-- The score used in each monthly report, with the score of about one year earlier.
CREATE VIEW v_strength_month AS
SELECT m.report_month, s.*, old.score AS score_year_ago
FROM report_quarter m
JOIN strength_score s USING (ticker, period_end)
LEFT JOIN strength_score old
       ON old.ticker = s.ticker AND old.period_end BETWEEN s.period_end - 374 AND s.period_end - 354;

-- One row per report month and company: the main table of the report.
CREATE VIEW v_company_month AS
WITH review AS (
    SELECT report_month, ticker,
           COUNT(*) FILTER (WHERE severity = 'high')   AS high_alerts,
           COUNT(*) FILTER (WHERE severity = 'medium') AS medium_alerts,
           STRING_AGG(message, '. ' ORDER BY severity, code) AS alert_text
    FROM alert
    GROUP BY report_month, ticker
)
SELECT m.report_month, b.*, m.form, m.accession,
       COALESCE(a.high_alerts, 0)   AS high_alerts,
       COALESCE(a.medium_alerts, 0) AS medium_alerts,
       a.alert_text,
       LAG(COALESCE(a.high_alerts, 0) + COALESCE(a.medium_alerts, 0))
           OVER (PARTITION BY m.ticker ORDER BY m.report_month) AS alerts_last_month,
       -- true in the first month that uses a new quarter
       m.period_end IS DISTINCT FROM LAG(m.period_end) OVER (PARTITION BY m.ticker ORDER BY m.report_month) AS new_results
FROM report_quarter m
JOIN v_profit_bridge b USING (ticker, period_end)
LEFT JOIN review a USING (report_month, ticker);
