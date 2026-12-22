"""Load the pipeline results into PostgreSQL in one transaction."""
import json

import pandas as pd
import psycopg

from .schema import SCHEMA

TXN_COLUMNS = ["txn_id", "vendor_id", "vendor_name", "invoice_no", "amount", "invoice_date", "paid_at",
               "department", "payment_method", "approver_id", "risk_score", "risk_level",
               "duplicate_kind", "duplicate_of", "reasons"]
BAD_COLUMNS = ["txn_id", "vendor_id", "invoice_no", "amount_raw", "failed_rules"]


def copy(cur, table, df: pd.DataFrame, columns):
    df = df[columns].astype(object)
    lists = {"reasons", "failed_rules"}
    with cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as out:
        for row in df.itertuples(index=False):
            out.write_row([list(v) if c in lists else (None if pd.isna(v) else v)
                           for c, v in zip(columns, row)])


def load(url: str, scored: pd.DataFrame, quarantine: pd.DataFrame, report: dict):
    # One transaction: the dashboard sees the old results or the new ones, never half.
    with psycopg.connect(url) as conn, conn.cursor() as cur:
        cur.execute(SCHEMA)
        cur.execute("TRUNCATE transactions, quarantine")
        copy(cur, "transactions", scored, TXN_COLUMNS)
        copy(cur, "quarantine", quarantine, BAD_COLUMNS)
        cur.execute("INSERT INTO quality_reports (report) VALUES (%s)", [json.dumps(report)])
        conn.commit()
        cur.execute("ANALYZE transactions")
