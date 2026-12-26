-- Tables. Safe to run many times.

CREATE TABLE IF NOT EXISTS company (
    ticker          text PRIMARY KEY,
    cik             integer NOT NULL UNIQUE,
    name            text NOT NULL,
    sector          text NOT NULL,
    irish_domiciled boolean NOT NULL DEFAULT false
);

-- Figures exactly as filed with the SEC (only the items this project uses).
CREATE TABLE IF NOT EXISTS filing_fact (
    ticker     text NOT NULL REFERENCES company,
    metric     text NOT NULL,
    tag        text NOT NULL,
    start_date date,                       -- empty for balance sheet items
    end_date   date NOT NULL,
    value      numeric NOT NULL,
    accession  text NOT NULL,              -- SEC filing number, to trace a figure to its source
    form       text NOT NULL CHECK (form IN ('10-K', '10-Q')),
    filed      date NOT NULL
);
CREATE INDEX IF NOT EXISTS filing_fact_lookup ON filing_fact (ticker, metric, end_date);

CREATE TABLE IF NOT EXISTS price_daily (
    ticker    text NOT NULL,
    date      date NOT NULL,
    close     numeric NOT NULL,
    adj_close numeric NOT NULL CHECK (adj_close > 0),
    PRIMARY KEY (ticker, date)
);

CREATE TABLE IF NOT EXISTS fx_daily (
    date        date PRIMARY KEY,
    usd_per_eur numeric NOT NULL CHECK (usd_per_eur > 0)
);

-- One clean figure per company, quarter and metric.
CREATE TABLE IF NOT EXISTS quarter_figure (
    ticker             text NOT NULL REFERENCES company,
    period_end         date NOT NULL,
    metric             text NOT NULL,
    value              numeric,
    prior_year         numeric,            -- same quarter last year, from the same filing
    ttm                numeric,            -- last 12 months
    method             text NOT NULL,
    note               text,
    tag                text,
    accession          text NOT NULL,
    form               text NOT NULL,
    filed              date NOT NULL,
    quarter_days       integer,
    prior_quarter_days integer,
    PRIMARY KEY (ticker, period_end, metric)
);

CREATE TABLE IF NOT EXISTS quarter_ratio (
    ticker     text NOT NULL REFERENCES company,
    period_end date NOT NULL,
    ratio      text NOT NULL,
    value      double precision,
    year_ago   double precision,
    change     double precision,
    reason     text,                       -- why a value is empty
    PRIMARY KEY (ticker, period_end, ratio)
);

-- Rules of the Financial Strength Score, copied from config/strength.yaml at each run.
CREATE TABLE IF NOT EXISTS strength_rule (
    area    text PRIMARY KEY,
    label   text NOT NULL,
    measure text NOT NULL,
    unit    text NOT NULL,
    weight  double precision NOT NULL,
    weak    double precision NOT NULL,
    strong  double precision NOT NULL
);

CREATE TABLE IF NOT EXISTS strength_area (
    ticker     text NOT NULL REFERENCES company,
    period_end date NOT NULL,
    area       text NOT NULL,
    measure    double precision,
    points     double precision,           -- 0 to 100, empty = not enough data
    reason     text,
    PRIMARY KEY (ticker, period_end, area)
);

CREATE TABLE IF NOT EXISTS strength_score (
    ticker      text NOT NULL REFERENCES company,
    period_end  date NOT NULL,
    score       double precision,          -- empty = not enough data
    weight_used double precision NOT NULL, -- how much of the 100 weight had data
    strong_text text,
    weak_text   text,
    missing_text text,
    PRIMARY KEY (ticker, period_end)
);

-- Which quarter was the newest one published at each month end.
CREATE TABLE IF NOT EXISTS report_quarter (
    report_month date NOT NULL,
    ticker       text NOT NULL REFERENCES company,
    period_end   date NOT NULL,
    filed        date NOT NULL,
    form         text NOT NULL,
    accession    text NOT NULL,
    PRIMARY KEY (report_month, ticker)
);

CREATE TABLE IF NOT EXISTS risk_monthly (
    report_month     date NOT NULL,
    ticker           text NOT NULL REFERENCES company,
    price_date       date NOT NULL,
    return_1m        double precision,
    return_12m       double precision,
    volatility_1y    double precision,
    volatility_ratio double precision,
    beta_1y          double precision,
    var_95_1d        double precision,
    shortfall_95_1d  double precision,
    max_drawdown_1y  double precision,
    drawdown_now     double precision,
    PRIMARY KEY (report_month, ticker)
);

CREATE TABLE IF NOT EXISTS portfolio_risk_monthly (
    report_month    date NOT NULL,
    currency        text NOT NULL,
    return_1m       double precision,
    return_12m      double precision,
    volatility_1y   double precision,
    var_95_1d       double precision,
    shortfall_95_1d double precision,
    max_drawdown_1y double precision,
    var_breaches    integer,
    var_days        integer,
    kupiec_p        double precision,
    PRIMARY KEY (report_month, currency)
);

CREATE TABLE IF NOT EXISTS alert (
    report_month date NOT NULL,
    ticker       text NOT NULL REFERENCES company,
    code         text NOT NULL,
    severity     text NOT NULL CHECK (severity IN ('high', 'medium')),
    value        double precision,
    message      text NOT NULL,
    PRIMARY KEY (report_month, ticker, code)
);

-- Log of every run. Rows are never deleted.
CREATE TABLE IF NOT EXISTS report_run (
    run_id        integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    report_month  date NOT NULL,
    status        text NOT NULL CHECK (status IN ('running', 'failed', 'blocked', 'waiting', 'approved', 'rejected')),
    started_at    timestamptz NOT NULL DEFAULT now(),
    finished_at   timestamptz,
    message       text,
    workbook      text,
    workbook_hash text,                    -- SHA-256, shows that the approved file is the released file
    decided_by    text,
    decided_at    timestamptz,
    decision_note text
);
-- The Power BI files made with the run. Approval copies exactly these files, so later runs cannot change them.
ALTER TABLE report_run ADD COLUMN IF NOT EXISTS release_file text;
ALTER TABLE report_run ADD COLUMN IF NOT EXISTS release_hash text;
ALTER TABLE report_run ADD COLUMN IF NOT EXISTS summary text[];

CREATE TABLE IF NOT EXISTS data_check (
    run_id     integer NOT NULL REFERENCES report_run,
    check_name text NOT NULL,
    critical   boolean NOT NULL,
    status     text NOT NULL CHECK (status IN ('pass', 'warning', 'fail')),
    problems   integer NOT NULL,
    detail     text NOT NULL,
    PRIMARY KEY (run_id, check_name)
);
