"""Features (Spark) -> Isolation Forest (scikit-learn) -> risk score with reasons."""
import numpy as np
import pandas as pd
from pyspark.sql import DataFrame
from pyspark.sql import functions as F
from sklearn.ensemble import IsolationForest

from .config import APPROVAL_LIMITS, HIGH_RISK, MEDIUM_RISK

FEATURES = {
    "amount_vs_vendor": "amount is unusual for this vendor",
    "hours_from_midday": "paid at an unusual hour",
    "is_weekend": "paid on a weekend",
    "near_limit": "just below an approval limit",
    "is_round": "large round amount",
}


def add_features(df: DataFrame) -> DataFrame:
    log_amount = F.log(F.col("amount").cast("double"))
    med = df.groupBy("vendor_id").agg(F.percentile_approx(log_amount, 0.5).alias("_median"))
    amount = F.col("amount").cast("double")
    near = F.lit(False)
    for limit in APPROVAL_LIMITS:
        near = near | ((amount >= 0.97 * limit) & (amount < limit))
    return (
        df.join(F.broadcast(med), "vendor_id")
        .withColumn("amount_vs_vendor", F.abs(log_amount - F.col("_median")))
        .withColumn("hours_from_midday", F.abs(F.hour("paid_at") + F.minute("paid_at") / 60 - 13))
        .withColumn("is_weekend", (F.dayofweek("paid_at").isin(1, 7)).cast("double"))
        .withColumn("near_limit", near.cast("double"))
        .withColumn("is_round", ((amount >= 10_000) & (amount % 10_000 == 0)).cast("double"))
        .drop("_median")
    )


def anomaly_scores(pdf: pd.DataFrame, seed=0):
    x = pdf[list(FEATURES)].to_numpy()
    model = IsolationForest(n_estimators=200, max_samples=1024, random_state=seed, n_jobs=8).fit(x)
    return model, -model.score_samples(x)  # higher = stranger


def explain(model, x: np.ndarray, typical: np.ndarray, top=2) -> list:
    """Reasons per row: how much does the score fall if one feature becomes typical?"""
    base = -model.score_samples(x)
    drops = np.empty_like(x)
    for j in range(x.shape[1]):
        changed = x.copy()
        changed[:, j] = typical[j]
        drops[:, j] = base + model.score_samples(changed)
    text = list(FEATURES.values())
    return [[text[j] for j in np.argsort(-row)[:top] if row[j] > 0.01] for row in drops]


def score(pdf: pd.DataFrame, seed=0) -> pd.DataFrame:
    """Needs FEATURES plus duplicate_kind / duplicate_of columns."""
    pdf = pdf.reset_index(drop=True)
    model, raw = anomaly_scores(pdf, seed)
    pdf["anomaly_score"] = raw
    # Only the strangest 5% add risk, rising to 0.9 for the very strangest.
    pct = pdf["anomaly_score"].rank(pct=True).to_numpy()
    anomaly = 0.9 * np.clip((pct - 0.95) / 0.05, 0, 1)
    duplicate = pdf["duplicate_kind"].map({"exact": 0.9, "fuzzy": 0.75}).fillna(0).to_numpy(dtype=float)
    # Either signal alone is enough; both together push the score higher.
    pdf["risk_score"] = np.round(100 * (1 - (1 - anomaly) * (1 - duplicate)), 1)
    pdf["risk_level"] = np.select(
        [pdf["risk_score"] >= HIGH_RISK, pdf["risk_score"] >= MEDIUM_RISK], ["high", "medium"], "low")

    reasons = pd.Series([[] for _ in range(len(pdf))], index=pdf.index, dtype=object)
    odd = np.flatnonzero(anomaly > 0)
    if len(odd):
        x = pdf[list(FEATURES)].to_numpy()
        for i, r in zip(odd, explain(model, x[odd], np.median(x, axis=0))):
            reasons[i] = r
    for i in np.flatnonzero(duplicate > 0):
        reasons[i] = [f"possible {pdf.at[i, 'duplicate_kind']} duplicate of {pdf.at[i, 'duplicate_of']}"] + reasons[i]
    pdf["reasons"] = reasons
    return pdf
