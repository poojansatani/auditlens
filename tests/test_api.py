"""Runs against a throwaway database: docker compose run --rm test-api"""
import csv
import io
import os

import psycopg
import pytest

URL = os.environ.get("TEST_DATABASE_URL")
if not URL:
    pytest.skip("TEST_DATABASE_URL is not set", allow_module_level=True)
os.environ["DATABASE_URL"] = URL

from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402

ROWS = [  # id, vendor, amount, score, level, duplicate_of, reasons
    ("T1", "Apex Steel", 100, 0, "low", None, []),
    ("T2", "Apex Steel", 100, 90, "high", "T1", ["possible exact duplicate of T1"]),
    ("T3", "=HYPERLINK(1)", 900, 75, "high", None, ["paid on a weekend"]),
    ("T4", "Metro 100% Foods", 50, 45, "medium", None, ["large round amount"]),
]


@pytest.fixture
def client():
    with TestClient(app) as c:
        with psycopg.connect(URL) as conn:
            conn.execute("TRUNCATE transactions, quarantine, quality_reports, reviews")
            for t, vendor, amount, score, level, dup, reasons in ROWS:
                conn.execute("""INSERT INTO transactions VALUES
                    (%s, 'V1', %s, 'INV-1', %s, '2025-05-01', '2025-05-20 11:00', 'IT', 'NEFT', 'E1',
                     %s, %s, %s, %s, %s)""",
                             [t, vendor, amount, score, level, "exact" if dup else None, dup, reasons])
        yield c


def ids(client, **params):
    r = client.get("/api/transactions", params=params)
    assert r.status_code == 200
    return [x["txn_id"] for x in r.json()["rows"]]


def test_list_is_sorted_by_risk_and_paged(client):
    assert ids(client) == ["T2", "T3", "T4", "T1"]
    assert ids(client, size=2, page=2) == ["T4", "T1"]
    assert client.get("/api/transactions", params={"size": 2}).json()["total"] == 4


def test_filters(client):
    assert ids(client, level="high") == ["T2", "T3"]
    assert ids(client, duplicates=True) == ["T2"]
    assert ids(client, q="apex") == ["T2", "T1"]
    assert ids(client, q="t4") == ["T4"]
    assert ids(client, q="%") == ["T4"]  # a plain character, not a wildcard
    assert ids(client, q="' OR 1=1 --") == []


@pytest.mark.parametrize("bad", [{"level": "x"}, {"page": 0}, {"size": 1000}, {"q": "a" * 101}])
def test_bad_filters_are_rejected(client, bad):
    assert client.get("/api/transactions", params=bad).status_code == 422


def test_detail_shows_the_original_payment(client):
    d = client.get("/api/transactions/T2").json()
    assert d["original"]["txn_id"] == "T1"
    assert d["vendor"]["payments"] == 4
    assert client.get("/api/transactions/T1").json()["original"] is None
    assert client.get("/api/transactions/nope").status_code == 404


def test_review_is_saved_changed_and_reopened(client):
    url = "/api/transactions/T2/review"
    assert client.put(url, json={"status": "confirmed", "note": " paid twice "}).json()["note"] == "paid twice"
    assert ids(client, status="confirmed") == ["T2"]
    assert client.get("/api/summary").json()["levels"]["high"]["reviewed"] == 1
    assert client.put(url, json={"status": "cleared"}).json()["status"] == "cleared"
    client.put(url, json={"status": "open"})
    assert ids(client, status="open") == ["T2", "T3", "T4", "T1"]
    assert client.put(url, json={"status": "maybe"}).status_code == 422
    assert client.put("/api/transactions/nope/review", json={"status": "cleared"}).status_code == 404


def test_report_uses_filters_and_blocks_formulas(client):
    r = client.get("/api/report.csv", params={"level": "high"})
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert [x["txn_id"] for x in rows] == ["T2", "T3"]
    assert rows[1]["vendor_name"] == "'=HYPERLINK(1)"
    assert rows[0]["reasons"] == "possible exact duplicate of T1"


def test_summary_works_before_any_data(client):
    with psycopg.connect(URL) as conn:
        conn.execute("TRUNCATE transactions")
    s = client.get("/api/summary").json()
    assert s["levels"] == {} and s["quality"] is None and s["duplicates"]["payments"] == 0


def test_page_is_rechecked_after_an_update(client):
    r = client.get("/")
    assert r.status_code == 200 and "<title>AuditLens</title>" in r.text
    assert r.headers["cache-control"] == "no-cache"
