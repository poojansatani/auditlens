# AuditLens

Checks vendor payments for bad records, invoices paid twice and unusual transactions, and gives each payment a 0–100 risk score with reasons.

Vendor payments (CSV) → PySpark checks → risk scores → PostgreSQL → FastAPI → React dashboard.

## How it works

1. **ETL (PySpark):** reads the CSV as text, cleans it and applies 9 data-quality rules. Bad rows go to a quarantine table with the rule they broke.
2. **Duplicate payments (PySpark):** finds the same invoice paid again, including vendor-name typos and swapped invoice digits.
3. **Risk score:** Spark builds 5 features, a scikit-learn Isolation Forest scores them, and each flagged payment gets its main reasons.
4. **Load:** results replace the old ones in PostgreSQL in one transaction. Reviews are kept.
5. **Dashboard:** search and filter payments, compare a duplicate with the earlier payment, confirm or clear it with a note, and export the filtered list as CSV.

## Run

Needs Docker only.

```bash
docker compose build app pipeline
docker compose run --rm pipeline python -m auditlens.generate   # synthetic data
docker compose run --rm pipeline                                # check, score, load
docker compose up -d app                                        # http://127.0.0.1:8090
```

Other commands:

```bash
docker compose run --rm pipeline python -m auditlens.evaluate   # compare with the planted answers
docker compose run --rm --no-deps pipeline python -m pytest     # pipeline tests
docker compose run --rm test-api                                # API tests, on a throwaway database
docker compose --profile test down                              # stop everything; data is kept
```

The API is described at http://127.0.0.1:8090/docs.

## Results

200,000 valid payments, Spark in local mode on a laptop. The rules were adjusted while looking at seed 7; seed 99 was only used to check them.

| Measure | Seed 7 | Seed 99 |
|---|---|---|
| Planted bad rows quarantined | 1200/1200 | 1200/1200 |
| Duplicate precision | 1.000 | 0.999 |
| Duplicate recall | 0.841 | 0.857 |
| Anomaly precision in the top 800 | 0.669 | 0.698 |
| Same, picking the largest amounts | 0.231 | 0.234 |
| Same, picking at random | 0.004 | 0.004 |

## Limits

- The data is synthetic and the problems were planted by the same author who wrote the rules. Real ledgers will give different, probably lower, numbers.
- An invoice retyped with one wrong digit is not caught, because it looks the same as a real second invoice.
- Only 36–45% of planted night payments reach the top 800.
- Spark has only been run on one machine, not on a cluster.
- There is no login. The app listens on this computer only and must not be put on the internet as it is.
