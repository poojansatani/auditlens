"""Extract, clean, validate. Bad rows are quarantined with a reason, never dropped."""
import json

from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

from .config import CURATED, MAX_AMOUNT, QUALITY_REPORT, QUARANTINE, RAW

COLUMNS = ["txn_id", "vendor_id", "vendor_name", "invoice_no", "amount", "invoice_date",
           "paid_at", "department", "payment_method", "approver_id"]
# Read everything as text, so a bad value reaches the rules instead of silently becoming null.
RAW_SCHEMA = StructType([StructField(c, StringType()) for c in COLUMNS])


def extract(spark, path) -> DataFrame:
    # With enforceSchema off, a file whose header does not match fails loudly.
    return spark.read.csv(str(path), header=True, schema=RAW_SCHEMA,
                          enforceSchema=False, mode="FAILFAST")


def clean(df: DataFrame) -> DataFrame:
    for c in COLUMNS:
        df = df.withColumn(c, F.nullif(F.trim(c), F.lit("")))
    return (
        df.withColumnRenamed("amount", "amount_raw")
        .withColumn("amount", F.expr("try_cast(amount_raw AS decimal(18,2))"))
        .withColumn("invoice_date", F.expr("try_cast(invoice_date AS date)"))
        .withColumn("paid_at", F.expr("try_cast(paid_at AS timestamp)"))
        # Comparison keys; the original text stays for the auditor to read.
        .withColumn("vendor_key", F.regexp_replace(F.lower("vendor_name"), "[^a-z0-9]", ""))
        .withColumn("invoice_key", F.regexp_replace(F.upper("invoice_no"), "[^A-Z0-9]", ""))
    )


def rules():
    """Rule name -> condition that is true when the row is BAD."""
    return {
        "missing_txn_id": F.col("txn_id").isNull(),
        "missing_vendor": F.col("vendor_id").isNull() | F.col("vendor_name").isNull(),
        "missing_invoice_no": F.col("invoice_no").isNull(),
        "missing_amount": F.col("amount_raw").isNull(),
        "invalid_amount": F.col("amount_raw").isNotNull() & F.col("amount").isNull(),
        "amount_out_of_range": (F.col("amount") <= 0) | (F.col("amount") > MAX_AMOUNT),
        "invalid_date": F.col("invoice_date").isNull() | F.col("paid_at").isNull(),
        "paid_before_invoice": F.to_date("paid_at") < F.col("invoice_date"),
        "repeated_txn_id": F.col("txn_id").isNotNull() & (F.col("_copy") > 1),
    }


def validate(df: DataFrame) -> DataFrame:
    """Add `failed_rules`, the names of the rules each row breaks."""
    w = Window.partitionBy("txn_id").orderBy("paid_at", "invoice_no", "amount_raw")
    df = df.withColumn("_copy", F.row_number().over(w))
    failed = F.array_compact(F.array(*[F.when(bad, F.lit(name)) for name, bad in rules().items()]))
    return df.withColumn("failed_rules", failed).drop("_copy")


def quality_report(checked: DataFrame) -> dict:
    ok = F.size("failed_rules") == 0
    row = checked.agg(
        F.count("*").alias("rows"),
        F.count_if(ok).alias("passed"),
        *[F.count_if(F.array_contains("failed_rules", r)).alias(r) for r in rules()],
    ).first().asDict()
    total, passed = row.pop("rows"), row.pop("passed")
    return {"rows": total, "passed": passed, "quarantined": total - passed,
            "pass_rate": round(passed / total, 4) if total else None, "failures_by_rule": row}


def run(spark, raw=RAW, curated=CURATED, quarantine=QUARANTINE, report_path=QUALITY_REPORT) -> dict:
    checked = validate(clean(extract(spark, raw))).cache()
    ok = F.size("failed_rules") == 0
    checked.where(ok).drop("failed_rules", "amount_raw").write.mode("overwrite").parquet(str(curated))
    checked.where(~ok).write.mode("overwrite").parquet(str(quarantine))
    report = quality_report(checked)
    checked.unpersist()
    report_path.write_text(json.dumps(report, indent=2))
    return report
