"""Settings shared by every stage."""
import os
from pathlib import Path

DATA = Path(os.environ.get("AUDITLENS_DATA", Path(__file__).resolve().parent.parent / "data"))
RAW = DATA / "raw" / "transactions.csv"
LABELS = DATA / "raw" / "labels.csv"  # answer key: read by evaluate.py only
CURATED = DATA / "curated"
QUARANTINE = DATA / "quarantine"
SCORED = DATA / "scored"
QUALITY_REPORT = DATA / "quality_report.json"
METRICS = DATA / "metrics.json"

# Payments at or above a limit need a more senior approver.
APPROVAL_LIMITS = [50_000, 200_000, 1_000_000]
MAX_AMOUNT = 100_000_000
DUPLICATE_WINDOW_DAYS = 60
# A vendor paid the same amount more often than this is on a fixed price.
ROUTINE_REPEATS = 12
HIGH_RISK = 70
MEDIUM_RISK = 40
