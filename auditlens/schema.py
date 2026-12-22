"""Database tables, shared by the pipeline and the API."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    txn_id text PRIMARY KEY,
    vendor_id text NOT NULL,
    vendor_name text NOT NULL,
    invoice_no text NOT NULL,
    amount numeric(18,2) NOT NULL,
    invoice_date date NOT NULL,
    paid_at timestamp NOT NULL,
    department text,
    payment_method text,
    approver_id text,
    risk_score real NOT NULL,
    risk_level text NOT NULL,
    duplicate_kind text,
    duplicate_of text,
    reasons text[] NOT NULL
);
CREATE INDEX IF NOT EXISTS transactions_risk ON transactions (risk_score DESC, txn_id);
CREATE INDEX IF NOT EXISTS transactions_vendor ON transactions (vendor_id);
CREATE TABLE IF NOT EXISTS quarantine (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    txn_id text,
    vendor_id text,
    invoice_no text,
    amount_raw text,
    failed_rules text[] NOT NULL
);
CREATE TABLE IF NOT EXISTS quality_reports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    report jsonb NOT NULL
);
-- An auditor's decisions. Never cleared by a reload.
CREATE TABLE IF NOT EXISTS reviews (
    txn_id text PRIMARY KEY,
    status text NOT NULL CHECK (status IN ('confirmed', 'cleared')),
    note text NOT NULL DEFAULT '',
    reviewed_at timestamptz NOT NULL DEFAULT now()
);
"""
