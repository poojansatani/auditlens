import json

import numpy as np
import pandas as pd
import pytest

from auditlens import etl
from auditlens.duplicates import find_duplicates
from auditlens.risk import FEATURES, add_features, score
from auditlens.spark import get_spark

GOOD = dict(txn_id="T1", vendor_id="V1", vendor_name="Apex Steel LLP", invoice_no="INV-1023",
            amount="5000.50", invoice_date="2025-05-01", paid_at="2025-05-20 11:00:00",
            department="IT", payment_method="NEFT", approver_id="E1")


@pytest.fixture(scope="session")
def spark():
    s = get_spark("tests")
    s.sparkContext.setLogLevel("ERROR")
    yield s
    s.stop()


def checked(spark, *changes):
    rows = [tuple({**GOOD, **c}[k] for k in etl.COLUMNS) for c in changes]
    return etl.validate(etl.clean(spark.createDataFrame(rows, etl.RAW_SCHEMA)))


def dup_kinds(spark, *changes):
    return {r.txn_id: (r.duplicate_kind, r.duplicate_of)
            for r in find_duplicates(checked(spark, *changes)).collect()}


def test_good_row_is_cleaned_and_passes(spark):
    r = checked(spark, dict(vendor_name="  APEX Steel LLP ")).first()
    assert r.failed_rules == []
    assert (r.vendor_name, r.vendor_key, r.invoice_key) == ("APEX Steel LLP", "apexsteelllp", "INV1023")
    assert str(r.amount) == "5000.50"


@pytest.mark.parametrize("change, rule", [
    (dict(txn_id=" "), "missing_txn_id"),
    (dict(vendor_id=""), "missing_vendor"),
    (dict(invoice_no=None), "missing_invoice_no"),
    (dict(amount=""), "missing_amount"),
    (dict(amount="N/A"), "invalid_amount"),
    (dict(amount="-5"), "amount_out_of_range"),
    (dict(amount="0"), "amount_out_of_range"),
    (dict(invoice_date="31-31-2025"), "invalid_date"),
    (dict(paid_at="soon"), "invalid_date"),
    (dict(invoice_date="2025-06-01"), "paid_before_invoice"),
])
def test_each_rule_catches_its_problem(spark, change, rule):
    assert checked(spark, change).first().failed_rules == [rule]


def test_repeated_txn_id_keeps_one_copy(spark):
    failed = sorted(r.failed_rules for r in checked(spark, {}, {}).collect())
    assert failed == [[], ["repeated_txn_id"]]


def test_run_splits_rows_and_reports(spark, tmp_path):
    rows = [GOOD, {**GOOD, "txn_id": "T2", "amount": "N/A"}]
    pd.DataFrame(rows).to_csv(tmp_path / "in.csv", index=False)
    report = etl.run(spark, tmp_path / "in.csv", tmp_path / "ok", tmp_path / "bad", tmp_path / "r.json")
    assert (report["rows"], report["passed"], report["quarantined"]) == (2, 1, 1)
    assert report["failures_by_rule"]["invalid_amount"] == 1
    assert json.loads((tmp_path / "r.json").read_text()) == report
    assert spark.read.parquet(str(tmp_path / "ok")).first().txn_id == "T1"
    assert spark.read.parquet(str(tmp_path / "bad")).first().txn_id == "T2"


def test_file_with_wrong_columns_is_rejected(spark, tmp_path):
    pd.DataFrame([GOOD]).rename(columns={"amount": "total"}).to_csv(tmp_path / "in.csv", index=False)
    with pytest.raises(Exception):
        etl.extract(spark, tmp_path / "in.csv").collect()


LATER = dict(txn_id="T2", paid_at="2025-05-25 11:00:00")


@pytest.mark.parametrize("change, kind", [
    ({}, "exact"),
    (dict(invoice_no="inv/1023"), "exact"),
    (dict(invoice_no="INV-1032"), "fuzzy"),
    (dict(vendor_id="V9", vendor_name="Apex Stele LLP"), "fuzzy"),
])
def test_duplicates_found(spark, change, kind):
    assert dup_kinds(spark, {}, {**LATER, **change}) == {"T2": (kind, "T1")}


@pytest.mark.parametrize("change", [
    dict(invoice_no="INV-1024"),                         # next real invoice, same rent
    dict(invoice_no="INV-3021"),                         # same digits, but not a slip
    dict(amount="5000.51"),
    dict(vendor_id="V9", vendor_name="Metro Foods LLP"),
    dict(paid_at="2025-12-20 11:00:00"),                 # outside the window
])
def test_honest_repeats_are_not_flagged(spark, change):
    assert dup_kinds(spark, {}, {**LATER, **change}) == {}


def test_fixed_price_vendor_only_flags_same_invoice(spark):
    rent = [dict(txn_id=f"R{i:02d}", invoice_no=f"RENT-{500 + 7 * i}") for i in range(12)]
    kinds = dup_kinds(spark, {}, *rent, {**LATER, "invoice_no": "INV-1032"}, {**LATER, "txn_id": "T3"})
    assert kinds == {"T3": ("exact", "T1")}


def test_features(spark):
    normal = [dict(txn_id=f"N{i}", amount="1000") for i in range(5)]
    odd = dict(txn_id="X", amount="50000000", paid_at="2025-05-25 01:00:00")  # a Sunday
    near = dict(txn_id="Y", amount="49500")
    f = {r.txn_id: r for r in add_features(checked(spark, *normal, odd, near)).collect()}
    assert f["N0"].amount_vs_vendor == 0 and f["N0"].is_weekend == 0
    assert f["X"].is_weekend == 1 and f["X"].is_round == 1 and f["X"].hours_from_midday == 12
    assert f["X"].amount_vs_vendor > 10
    assert f["Y"].near_limit == 1 and f["Y"].is_round == 0


def test_risk_score_ranks_and_explains():
    rng = np.random.default_rng(0)
    n = 2000
    pdf = pd.DataFrame({
        "amount_vs_vendor": np.abs(rng.normal(0, 0.4, n)), "hours_from_midday": np.abs(rng.normal(0, 2, n)),
        "is_weekend": 0.0, "near_limit": 0.0, "is_round": 0.0,
        "duplicate_kind": None, "duplicate_of": None})
    assert list(pdf.columns[:5]) == list(FEATURES)
    pdf.loc[0, "amount_vs_vendor"] = 5.0
    pdf.loc[1, ["duplicate_kind", "duplicate_of"]] = ["exact", "T9"]
    pdf.loc[1, ["amount_vs_vendor", "hours_from_midday"]] = 0.1
    out = score(pdf)
    assert out.loc[0, "risk_level"] == "high"
    assert out.loc[0, "reasons"][0] == FEATURES["amount_vs_vendor"]
    assert out.loc[1, "risk_level"] == "high"
    assert out.loc[1, "reasons"] == ["possible exact duplicate of T9"]
    assert (out["risk_level"] == "low").mean() > 0.9
