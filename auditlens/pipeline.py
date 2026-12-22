"""Run it all: raw CSV -> curated + quarantine -> duplicates + risk scores -> PostgreSQL."""
import json
import os
import time

from . import etl
from .config import CURATED, QUARANTINE, SCORED
from .duplicates import find_duplicates
from .load import load
from .risk import add_features, score
from .spark import get_spark


def main():
    spark = get_spark()
    spark.sparkContext.setLogLevel("ERROR")
    t = time.time()
    report = etl.run(spark)
    print(json.dumps(report, indent=2))
    print(f"ETL: {time.time() - t:.1f}s")

    t = time.time()
    curated = spark.read.parquet(str(CURATED))
    joined = add_features(curated).join(find_duplicates(curated), "txn_id", "left").orderBy("txn_id")
    pdf = joined.toPandas()
    pdf["amount"] = pdf["amount"].astype(float)
    print(f"Features + duplicates: {time.time() - t:.1f}s")

    t = time.time()
    scored = score(pdf)
    SCORED.mkdir(parents=True, exist_ok=True)
    scored.drop(columns=["vendor_key", "invoice_key"]).to_parquet(SCORED / "part-0.parquet", index=False)
    print(f"Risk scoring: {time.time() - t:.1f}s, {len(scored):,} transactions")
    quarantine = spark.read.parquet(str(QUARANTINE)).toPandas()
    spark.stop()

    if url := os.environ.get("DATABASE_URL"):
        t = time.time()
        load(url, scored, quarantine, report)
        print(f"PostgreSQL load: {time.time() - t:.1f}s")


if __name__ == "__main__":
    main()
