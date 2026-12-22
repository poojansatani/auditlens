import { useEffect, useState } from "react";
import { count, day, dayTime, money, moneyShort, useApi } from "./api.js";
import Detail from "./Detail.jsx";
import Months from "./Months.jsx";

export const LEVELS = { high: ["▲", "High"], medium: ["◆", "Medium"], low: ["●", "Low"] };
export const STATUS = { open: "Not reviewed", confirmed: "Problem confirmed", cleared: "Cleared" };
const RULES = {
  missing_txn_id: "No transaction ID",
  missing_vendor: "No vendor",
  missing_invoice_no: "No invoice number",
  missing_amount: "No amount",
  invalid_amount: "Amount is not a number",
  amount_out_of_range: "Amount is zero, negative or too large",
  invalid_date: "Date cannot be read",
  paid_before_invoice: "Paid before the invoice date",
  repeated_txn_id: "Same record received twice",
};
const START = { level: "high", duplicates: false, status: "", q: "" };

export function Level({ level }) {
  const [icon, name] = LEVELS[level];
  return <span className={`level ${level}`}><i aria-hidden="true">{icon}</i>{name}</span>;
}

function Tile({ label, value, note }) {
  return (
    <div className="tile">
      <dt>{label}</dt>
      <dd>{value}</dd>
      <p>{note}</p>
    </div>
  );
}

function Summary({ data }) {
  const none = { payments: 0, amount: 0, reviewed: 0 };
  const high = data.levels.high ?? none;
  const report = data.quality.report;
  const failures = Object.entries(report.failures_by_rule).filter(([, n]) => n > 0);
  return (
    <>
      <dl className="tiles">
        <Tile label="High-risk payments" value={count(high.payments)} note={`${moneyShort(high.amount)} in total`} />
        <Tile label="Possible duplicate payments" value={count(data.duplicates.payments)}
          note={`${moneyShort(data.duplicates.amount)} may have been paid twice`} />
        <Tile label="High-risk reviewed" value={count(high.reviewed)}
          note={`${count(high.payments - high.reviewed)} still to review`} />
        <Tile label="Bad records set aside" value={count(report.quarantined)}
          note={`out of ${count(report.rows)} received`} />
      </dl>
      <div className="panels">
        <Months months={data.months} />
        <section className="panel">
          <h2>Why records were set aside</h2>
          {failures.length ? (
            <table className="plain">
              <tbody>
                {failures.map(([rule, n]) => (
                  <tr key={rule}><td>{RULES[rule] ?? rule}</td><td className="num">{count(n)}</td></tr>
                ))}
              </tbody>
            </table>
          ) : <p className="muted">Every record passed the checks.</p>}
        </section>
      </div>
    </>
  );
}

export default function App() {
  const [filters, setFilters] = useState(START);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState(null);

  const change = (part) => {
    setFilters((f) => ({ ...f, ...part }));
    setPage(1);
  };
  useEffect(() => {
    if (search === filters.q) return;
    const timer = setTimeout(() => change({ q: search }), 300);
    return () => clearTimeout(timer);
  }, [search, filters.q]);

  const query = new URLSearchParams(Object.entries(filters).filter(([, v]) => v)).toString();
  const summary = useApi("/api/summary");
  const list = useApi(`/api/transactions?${query}&page=${page}`);
  const { data } = list;
  const pages = data ? Math.max(1, Math.ceil(data.total / data.size)) : 1;

  return (
    <>
      <header>
        <h1>AuditLens</h1>
        {summary.data?.quality && <p>Data checked on {day(summary.data.quality.created_at)}</p>}
      </header>
      <main>
        {summary.error && <Problem error={summary.error} retry={summary.reload} />}
        {summary.data && (summary.data.quality ? <Summary data={summary.data} /> : (
          <p className="panel">No data has been loaded yet. Run <code>docker compose run --rm pipeline</code>, then reload this page.</p>
        ))}

        <section className="panel list" aria-label="Payments">
          <form className="filters" onSubmit={(e) => e.preventDefault()}>
            <label>Search
              <input type="search" value={search} maxLength={100} onChange={(e) => setSearch(e.target.value)}
                placeholder="Vendor, invoice or transaction ID" />
            </label>
            <label>Risk
              <select value={filters.level} onChange={(e) => change({ level: e.target.value })}>
                <option value="">All</option>
                {Object.entries(LEVELS).map(([k, [, name]]) => <option key={k} value={k}>{name}</option>)}
              </select>
            </label>
            <label>Review
              <select value={filters.status} onChange={(e) => change({ status: e.target.value })}>
                <option value="">All</option>
                {Object.entries(STATUS).map(([k, name]) => <option key={k} value={k}>{name}</option>)}
              </select>
            </label>
            <label className="check">
              <input type="checkbox" checked={filters.duplicates}
                onChange={(e) => change({ duplicates: e.target.checked })} />
              Duplicates only
            </label>
            <a className="button" href={`/api/report.csv?${query}`} download>Export CSV</a>
          </form>

          {list.error && <Problem error={list.error} retry={list.reload} />}
          {data && data.rows.length === 0 && (
            <p className="empty">No payments match these filters.{" "}
              <button className="link" onClick={() => { setSearch(""); change({ ...START, level: "" }); }}>
                Clear filters
              </button>
            </p>
          )}
          {data && data.rows.length > 0 && (
            <>
              <div className="scroll" aria-busy={list.loading}>
                <table className="payments">
                  <thead>
                    <tr>
                      <th className="num">Score</th><th>Risk</th><th>Vendor</th><th>Invoice</th>
                      <th className="num">Amount</th><th>Paid</th><th>Why it was flagged</th><th>Review</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.rows.map((t) => (
                      <tr key={t.txn_id} className={open === t.txn_id ? "selected" : ""} onClick={() => setOpen(t.txn_id)}>
                        <td className="num score">{Math.round(t.risk_score)}</td>
                        <td><Level level={t.risk_level} /></td>
                        <td className="wrap"><button className="link" onClick={() => setOpen(t.txn_id)}>{t.vendor_name}</button></td>
                        <td>{t.invoice_no}</td>
                        <td className="num">{money(t.amount)}</td>
                        <td title={dayTime(t.paid_at)}>{day(t.paid_at)}</td>
                        <td className="why">{t.reasons.join("; ") || "–"}</td>
                        <td className="wrap">{STATUS[t.status]}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <nav className="pager" aria-label="Pages">
                <span>{count(data.total)} payments</span>
                <button disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</button>
                <span>Page {count(page)} of {count(pages)}</span>
                <button disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</button>
              </nav>
            </>
          )}
        </section>
      </main>
      {open && (
        <Detail id={open} onOpen={setOpen} onClose={() => setOpen(null)}
          onSaved={() => { summary.reload(); list.reload(); }} />
      )}
    </>
  );
}

export function Problem({ error, retry }) {
  return (
    <p className="problem" role="alert">
      Could not load this. {error.message}. <button className="link" onClick={retry}>Try again</button>
    </p>
  );
}
