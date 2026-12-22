"""Find invoices that look like they were paid twice."""
from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from .config import DUPLICATE_WINDOW_DAYS, ROUTINE_REPEATS


def neighbours_swapped(a, b):
    """True when the texts differ only by two neighbouring characters trading places."""
    differ = F.filter(F.sequence(F.lit(1), F.length(a)),
                      lambda i: F.substring(a, i, F.lit(1)) != F.substring(b, i, F.lit(1)))
    same_letters = F.array_sort(F.split(a, "")) == F.array_sort(F.split(b, ""))
    return ((F.length(a) == F.length(b)) & same_letters & (F.size(differ) == 2)
            & (F.array_max(differ) - F.array_min(differ) == 1))


def find_duplicates(df: DataFrame, window_days=DUPLICATE_WINDOW_DAYS) -> DataFrame:
    """Return one row per suspicious later payment, pointing at an earlier one.

    Two joins, because one join on amount is badly skewed: a fixed-price vendor
    with 8,000 equal amounts alone would make about 31 million pairs.
    """
    same_price = Window.partitionBy("vendor_id", "amount")
    cols = ["txn_id", "vendor_id", "vendor_key", "invoice_key", "paid_at", "repeats"]
    df = df.withColumn("repeats", F.count("*").over(same_price)).select("amount", *cols)
    a = df.select("amount", *[F.col(c).alias(f"a_{c}") for c in cols])
    b = df.select("amount", *[F.col(c).alias(f"b_{c}") for c in cols])

    # 1. Same amount and same invoice number: a match for any vendor.
    same_invoice = a.join(b.withColumn("a_invoice_key", F.col("b_invoice_key")), ["amount", "a_invoice_key"])

    # 2. Same amount and a typing slip in the invoice number. Fixed-price vendors
    # are left out: among that many real invoices some pair always looks swapped.
    slip = (a.where(F.col("a_repeats") <= ROUTINE_REPEATS)
            .join(b.where(F.col("b_repeats") <= ROUTINE_REPEATS), "amount")
            .where(neighbours_swapped("a_invoice_key", "b_invoice_key")))

    later = (F.col("a_paid_at") < F.col("b_paid_at")) | (
        (F.col("a_paid_at") == F.col("b_paid_at")) & (F.col("a_txn_id") < F.col("b_txn_id")))
    same_vendor = F.col("a_vendor_id") == F.col("b_vendor_id")
    vendor_close = F.levenshtein("a_vendor_key", "b_vendor_key") <= 2
    kind = F.when(same_vendor & (F.col("a_invoice_key") == F.col("b_invoice_key")), "exact").otherwise("fuzzy")
    return (
        same_invoice.unionByName(slip)
        .where(later & (F.datediff("b_paid_at", "a_paid_at") <= window_days))
        .where(same_vendor | vendor_close)
        .withColumn("duplicate_kind", kind)
        .groupBy(F.col("b_txn_id").alias("txn_id"))
        # 'exact' sorts before 'fuzzy', so min prefers it, then the earliest payment.
        .agg(F.min(F.struct("duplicate_kind", "a_paid_at", "a_txn_id")).alias("m"))
        .select("txn_id", "m.duplicate_kind", F.col("m.a_txn_id").alias("duplicate_of"))
    )
