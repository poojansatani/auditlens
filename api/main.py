"""REST API for the audit dashboard. Also serves the built React app."""
import csv
import io
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field

from auditlens.schema import SCHEMA

DATABASE_URL = os.environ["DATABASE_URL"]
WEB = Path(__file__).resolve().parent.parent / "web" / "dist"


@asynccontextmanager
async def lifespan(app):
    with ConnectionPool(DATABASE_URL, min_size=1, max_size=8, kwargs={"row_factory": dict_row}) as pool:
        with pool.connection() as conn:
            conn.execute(SCHEMA)
        app.state.pool = pool
        yield


app = FastAPI(title="AuditLens API", lifespan=lifespan)


def db(request: Request):
    with request.app.state.pool.connection() as conn:
        yield conn


Db = Annotated[object, Depends(db)]


class Filters(BaseModel):
    level: Literal["high", "medium", "low"] | None = None
    duplicates: bool = False
    status: Literal["open", "confirmed", "cleared"] | None = None
    q: str = Field("", max_length=100)

    def where(self):
        """SQL built only from fixed text; every user value is a parameter."""
        parts, params = ["TRUE"], []
        if self.level:
            parts.append("t.risk_level = %s")
            params.append(self.level)
        if self.duplicates:
            parts.append("t.duplicate_kind IS NOT NULL")
        if self.status:
            parts.append("coalesce(r.status, 'open') = %s")
            params.append(self.status)
        if q := self.q.strip():
            parts.append("(strpos(lower(t.vendor_name), lower(%s)) > 0 OR t.vendor_id = upper(%s)"
                         " OR t.txn_id = upper(%s) OR t.invoice_no = upper(%s))")
            params += [q] * 4
        return " AND ".join(parts), params


FROM = "FROM transactions t LEFT JOIN reviews r USING (txn_id)"
FIELDS = """t.*, t.amount::float8 AS amount, coalesce(r.status, 'open') AS status,
            coalesce(r.note, '') AS note, r.reviewed_at"""


@app.get("/api/summary")
def summary(conn: Db):
    levels = conn.execute(f"""
        SELECT risk_level AS level, count(*) AS payments, sum(amount)::float8 AS amount,
               count(r.txn_id) AS reviewed
        {FROM} GROUP BY 1""").fetchall()
    duplicates = conn.execute("""
        SELECT count(*) AS payments, coalesce(sum(amount), 0)::float8 AS amount
        FROM transactions WHERE duplicate_kind IS NOT NULL""").fetchone()
    months = conn.execute("""
        SELECT to_char(paid_at, 'YYYY-MM') AS month, count(*) FILTER (WHERE risk_level = 'high') AS high,
               count(*) AS payments
        FROM transactions GROUP BY 1 ORDER BY 1""").fetchall()
    report = conn.execute("SELECT created_at, report FROM quality_reports ORDER BY id DESC LIMIT 1").fetchone()
    return {"levels": {r.pop("level"): r for r in levels}, "duplicates": duplicates,
            "months": months, "quality": report}


@app.get("/api/transactions")
def transactions(conn: Db, f: Annotated[Filters, Depends()],
                 page: Annotated[int, Query(ge=1, le=100_000)] = 1,
                 size: Annotated[int, Query(ge=1, le=100)] = 25):
    where, params = f.where()
    total = conn.execute(f"SELECT count(*) AS n {FROM} WHERE {where}", params).fetchone()["n"]
    rows = conn.execute(
        f"SELECT {FIELDS} {FROM} WHERE {where} ORDER BY t.risk_score DESC, t.txn_id LIMIT %s OFFSET %s",
        [*params, size, (page - 1) * size]).fetchall()
    return {"total": total, "page": page, "size": size, "rows": rows}


@app.get("/api/transactions/{txn_id}")
def transaction(conn: Db, txn_id: str):
    one = f"SELECT {FIELDS} {FROM} WHERE t.txn_id = %s"
    row = conn.execute(one, [txn_id]).fetchone()
    if not row:
        raise HTTPException(404, "No such transaction")
    row["original"] = conn.execute(one, [row["duplicate_of"]]).fetchone() if row["duplicate_of"] else None
    row["vendor"] = conn.execute("""
        SELECT count(*) AS payments, sum(amount)::float8 AS total,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY amount)::float8 AS median
        FROM transactions WHERE vendor_id = %s""", [row["vendor_id"]]).fetchone()
    return row


class Review(BaseModel):
    status: Literal["open", "confirmed", "cleared"]
    note: str = Field("", max_length=1000)


@app.put("/api/transactions/{txn_id}/review")
def review(conn: Db, txn_id: str, body: Review):
    if not conn.execute("SELECT 1 FROM transactions WHERE txn_id = %s", [txn_id]).fetchone():
        raise HTTPException(404, "No such transaction")
    if body.status == "open":
        conn.execute("DELETE FROM reviews WHERE txn_id = %s", [txn_id])
    else:
        conn.execute("""
            INSERT INTO reviews (txn_id, status, note) VALUES (%s, %s, %s)
            ON CONFLICT (txn_id) DO UPDATE
            SET status = excluded.status, note = excluded.note, reviewed_at = now()""",
                     [txn_id, body.status, body.note.strip()])
    return transaction(conn, txn_id)


REPORT = ["txn_id", "vendor_id", "vendor_name", "invoice_no", "amount", "invoice_date", "paid_at",
          "department", "payment_method", "approver_id", "risk_score", "risk_level",
          "duplicate_of", "reasons", "status", "note"]


def safe_cell(value):
    """Text starting with these characters would run as a formula in Excel."""
    if isinstance(value, list):
        value = "; ".join(value)
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


@app.get("/api/report.csv")
def report(request: Request, f: Annotated[Filters, Depends()]):
    where, params = f.where()

    def lines():
        # The download outlives the request's own connection, so it takes one itself.
        # A server-side cursor keeps 200,000 rows out of memory.
        with request.app.state.pool.connection() as conn, conn.cursor(name="report") as cur:
            cur.itersize = 5000
            cur.execute(f"SELECT {FIELDS} {FROM} WHERE {where} ORDER BY t.risk_score DESC, t.txn_id", params)
            buf = io.StringIO()
            out = csv.writer(buf)
            out.writerow(REPORT)
            for i, row in enumerate(cur, 1):
                out.writerow([safe_cell(row[c]) for c in REPORT])
                if i % 1000 == 0:
                    yield buf.getvalue()
                    buf.seek(0)
                    buf.truncate()
            yield buf.getvalue()

    return StreamingResponse(lines(), media_type="text/csv",
                             headers={"Content-Disposition": 'attachment; filename="auditlens-report.csv"'})


class Web(StaticFiles):
    """Browsers must recheck the page itself, or they keep showing an old version after an update."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


if WEB.exists():
    app.mount("/", Web(directory=WEB, html=True))
