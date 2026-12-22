"""Compare the results with the planted answer key."""
import json

import pandas as pd

from .config import LABELS, METRICS, QUARANTINE, SCORED


def evaluate(scored: pd.DataFrame, quarantined_ids: set, labels: pd.DataFrame) -> dict:
    issue = scored["txn_id"].map(labels.set_index("txn_id")["issue"]).fillna("")
    flagged = scored["duplicate_kind"].notna()
    is_dup = issue.str.startswith("duplicate")
    is_anomaly = (issue != "") & ~is_dup
    k = int(is_anomaly.sum())

    def top_k_precision(column):
        # Duplicates are judged separately, so leave them out here.
        rest = scored[column][~is_dup]
        return round(float(is_anomaly[rest.nlargest(k).index].mean()), 3)

    top = scored["anomaly_score"][~is_dup].nlargest(k).index
    planted_bad = set(labels.loc[labels["issue"].str.startswith("bad_"), "txn_id"])
    return {
        "bad_rows_quarantined": f"{len(planted_bad & quarantined_ids)}/{len(planted_bad)}",
        "duplicate_precision": round(float(is_dup[flagged].mean()), 3),
        "duplicate_recall": round(float(flagged[is_dup].mean()), 3),
        "duplicate_recall_by_type": flagged[is_dup].groupby(issue[is_dup]).mean().round(3).to_dict(),
        "anomalies_planted": k,
        "anomaly_precision_at_k": top_k_precision("anomaly_score"),
        "baseline_largest_amount_at_k": top_k_precision("amount"),
        "baseline_random_at_k": round(k / int((~is_dup).sum()), 4),
        "anomaly_recall_by_type": {t: round(float(issue[top].eq(t).sum() / issue.eq(t).sum()), 3)
                                   for t in sorted(issue[is_anomaly].unique())},
        "risk_levels": scored["risk_level"].value_counts().to_dict(),
    }


if __name__ == "__main__":
    scored = pd.read_parquet(SCORED)
    result = evaluate(scored, set(pd.read_parquet(QUARANTINE)["txn_id"]), pd.read_csv(LABELS))
    METRICS.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2))
