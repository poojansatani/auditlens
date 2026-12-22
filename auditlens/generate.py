"""Make synthetic vendor payments with known problems planted in them.

Real ledgers are confidential, so the data is synthetic. Every planted problem
is written to labels.csv, which the pipeline never reads; only evaluate.py does.
"""
import argparse

import numpy as np
import pandas as pd

from .config import APPROVAL_LIMITS, LABELS, RAW

FIRST = ["Shree", "Global", "National", "Prime", "Metro", "Sunrise", "Apex", "Vertex",
         "Orbit", "Zenith", "Pioneer", "Silver", "Royal", "United", "Crystal", "Delta"]
SECOND = ["Steel", "Logistics", "Packaging", "Chemicals", "Textiles", "Electricals",
          "Software", "Foods", "Printers", "Motors", "Ceramics", "Traders"]
LAST = ["Pvt Ltd", "Industries", "Enterprises", "LLP", "Corporation"]


def typo(rng, s):
    """Swap two neighbouring letters or drop one."""
    i = int(rng.integers(1, len(s) - 2))
    if rng.random() < 0.5:
        return s[:i] + s[i + 1] + s[i] + s[i + 2:]
    return s[:i] + s[i + 1:]


def rekey_invoice(rng, inv):
    """The ways one invoice number gets typed differently the second time."""
    kind = rng.integers(0, 4)
    if kind == 0:
        return inv.replace("-", "/")
    if kind == 1:
        return inv.replace("-", "").lower()
    if kind == 2:  # neighbouring digits swapped
        return inv[:-2] + inv[-1] + inv[-2]
    # One wrong digit: looks just like a different invoice.
    return inv[:-1] + str((int(inv[-1]) + int(rng.integers(1, 10))) % 10)


def generate(n=200_000, seed=7):
    rng = np.random.default_rng(seed)
    n_vendors = 800
    names = [f"{a} {b} {c}" for a in FIRST for b in SECOND for c in LAST]
    names = rng.permutation(names)[:n_vendors]
    typical = rng.lognormal(9.6, 1.1, n_vendors)
    weight = rng.pareto(1.3, n_vendors) + 0.05

    v = rng.choice(n_vendors, n, p=weight / weight.sum())
    amount = np.round(typical[v] * rng.lognormal(0, 0.45, n), 2)
    # Fixed-price vendors (rent, subscriptions) bill the same amount every time.
    # These are honest repeats that a careless duplicate check would flag.
    fixed = rng.random(n_vendors) < 0.08
    amount = np.where(fixed[v], np.round(typical[v], 2), amount)

    paid = pd.Timestamp("2025-04-01") + pd.to_timedelta(rng.integers(0, 365, n), unit="D")
    # Most weekend payments move to Monday; a few genuinely stay.
    dow = paid.dayofweek.to_numpy()
    shift = np.where((dow >= 5) & (rng.random(n) < 0.95), 7 - dow, 0)
    paid = paid + pd.to_timedelta(shift, unit="D")
    hour = np.clip(np.round(rng.normal(13.5, 2.3, n)), 7, 21).astype(int)
    paid = paid + pd.to_timedelta(hour * 60 + rng.integers(0, 60, n), unit="min")
    invoiced = paid.normalize() - pd.to_timedelta(rng.integers(5, 46, n), unit="D")

    df = pd.DataFrame({
        "vendor_id": [f"V{i:04d}" for i in v],
        "vendor_name": names[v],
        "invoice_no": [f"INV-{i}" for i in rng.permutation(np.arange(100_000, 100_000 + n))],
        "amount": amount,
        "invoice_date": invoiced,
        "paid_at": paid,
        "department": rng.choice(["Operations", "IT", "HR", "Marketing", "Finance"], n),
        "payment_method": rng.choice(["NEFT", "RTGS", "UPI", "CHEQUE"], n, p=[.55, .2, .15, .1]),
        "approver_id": [f"E{i:03d}" for i in rng.integers(1, 60, n)],
        "issue": "",
    })

    # Planted anomalies, on separate rows.
    k = n // 1000
    pick = rng.choice(n, 4 * k, replace=False).reshape(4, k)
    col = df.columns.get_loc
    df.iloc[pick[0], col("amount")] = np.round(df["amount"].iloc[pick[0]] * rng.uniform(6, 25, k), 2)
    df.iloc[pick[0], col("issue")] = "amount_spike"
    night = df["paid_at"].iloc[pick[1]].dt.normalize() + pd.to_timedelta(rng.integers(0, 300, k), unit="min")
    df.iloc[pick[1], col("paid_at")] = night.to_numpy()
    df.iloc[pick[1], col("issue")] = "night_payment"
    limits = rng.choice(APPROVAL_LIMITS[:2], k)
    df.iloc[pick[2], col("amount")] = np.round(limits * rng.uniform(0.97, 0.9999, k), 2)
    df.iloc[pick[2], col("issue")] = "below_approval_limit"
    p = df["paid_at"].iloc[pick[3]]
    df.iloc[pick[3], col("paid_at")] = (p + pd.to_timedelta(6 - p.dt.dayofweek, unit="D")).to_numpy()
    df.iloc[pick[3], col("amount")] = (rng.integers(5, 60, k) * 10_000).astype(float)
    df.iloc[pick[3], col("issue")] = "round_sunday_payment"

    # Planted duplicate payments: copies of clean rows.
    clean = np.flatnonzero((df["issue"] == "").to_numpy())
    src = rng.choice(clean, 6 * k, replace=False)
    dup = df.iloc[src].copy()
    dup["paid_at"] = dup["paid_at"] + pd.to_timedelta(rng.integers(1, 40, 6 * k), unit="D")
    dup["issue"] = ["duplicate_exact"] * (3 * k) + ["duplicate_fuzzy"] * (3 * k)
    for j in range(3 * k, 6 * k):
        dup.iloc[j, col("invoice_no")] = rekey_invoice(rng, dup.iloc[j, col("invoice_no")])
        if rng.random() < 0.5:  # same vendor registered a second time
            dup.iloc[j, col("vendor_name")] = typo(rng, dup.iloc[j, col("vendor_name")])
            dup.iloc[j, col("vendor_id")] = f"V9{int(rng.integers(0, 1000)):03d}"
    df = pd.concat([df, dup], ignore_index=True).sample(frac=1, random_state=seed).reset_index(drop=True)
    df.insert(0, "txn_id", [f"T{i:07d}" for i in range(len(df))])

    # Dirty records, as text, the way a bad export arrives.
    out = df.astype({"amount": str}).copy()
    out["invoice_date"] = df["invoice_date"].dt.strftime("%Y-%m-%d")
    out["paid_at"] = df["paid_at"].dt.strftime("%Y-%m-%d %H:%M:%S")
    clean = np.flatnonzero((out["issue"] == "").to_numpy())
    bad = rng.choice(clean, 6 * k, replace=False).reshape(6, k)
    edits = [("amount", "", "bad_missing_amount"), ("amount", "N/A", "bad_text_amount"),
             ("amount", None, "bad_negative_amount"), ("vendor_id", "", "bad_missing_vendor"),
             ("invoice_date", "31-31-2025", "bad_invalid_date"), ("invoice_date", None, "bad_future_invoice")]
    for rows, (c, value, issue) in zip(bad, edits):
        if issue == "bad_negative_amount":
            value = ("-" + out[c].iloc[rows]).to_numpy()
        elif issue == "bad_future_invoice":
            value = (df["paid_at"].iloc[rows] + pd.Timedelta(days=20)).dt.strftime("%Y-%m-%d").to_numpy()
        out.iloc[rows, col(c) + 1] = value
        out.iloc[rows, col("issue") + 1] = issue
    messy = rng.random(len(out)) < 0.05  # harmless mess that cleaning should fix
    out.loc[messy, "vendor_name"] = "  " + out.loc[messy, "vendor_name"].str.upper() + " "

    # The same export row delivered twice.
    clean = np.flatnonzero((out["issue"] == "").to_numpy())
    out = pd.concat([out, out.iloc[rng.choice(clean, k, replace=False)]], ignore_index=True)
    return out.drop(columns="issue"), out.loc[out["issue"] != "", ["txn_id", "issue"]]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", type=int, default=200_000)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    txns, labels = generate(args.rows, args.seed)
    RAW.parent.mkdir(parents=True, exist_ok=True)
    txns.to_csv(RAW, index=False)
    labels.to_csv(LABELS, index=False)
    print(f"{len(txns):,} rows -> {RAW}")
    print(labels["issue"].value_counts().to_string())
