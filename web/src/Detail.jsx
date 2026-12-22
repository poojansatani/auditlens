import { useEffect, useRef, useState } from "react";
import { day, dayTime, money, count, request, useApi } from "./api.js";
import { Level, Problem, STATUS } from "./App.jsx";

function Compare({ now, before }) {
  const rows = [
    ["Transaction", (t) => t.txn_id],
    ["Vendor", (t) => `${t.vendor_name} (${t.vendor_id})`],
    ["Invoice", (t) => t.invoice_no],
    ["Amount", (t) => money(t.amount)],
    ["Invoice date", (t) => day(t.invoice_date)],
    ["Paid", (t) => dayTime(t.paid_at)],
    ["Method", (t) => t.payment_method],
    ["Department", (t) => t.department],
    ["Approved by", (t) => t.approver_id],
  ];
  return (
    <table className="plain compare">
      {before && <thead><tr><td /><th>This payment</th><th>Earlier payment</th></tr></thead>}
      <tbody>
        {rows.map(([name, get]) => (
          <tr key={name}>
            <th scope="row">{name}</th><td>{get(now)}</td>{before && <td>{get(before)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function ReviewForm({ payment, onDone }) {
  const [note, setNote] = useState(payment.note);
  const [state, setState] = useState({});
  const save = async (status) => {
    setState({ saving: true });
    try {
      await request(`/api/transactions/${encodeURIComponent(payment.txn_id)}/review`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status, note }),
      });
      setState({});
      onDone();
    } catch (error) {
      setState({ error });
    }
  };
  return (
    <section>
      <h3>Review</h3>
      <p>{STATUS[payment.status]}{payment.reviewed_at && ` on ${day(payment.reviewed_at)}`}</p>
      <label>Note
        <textarea rows={3} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="actions">
        <button className="primary" disabled={state.saving} onClick={() => save("confirmed")}>Confirm problem</button>
        <button disabled={state.saving} onClick={() => save("cleared")}>Clear payment</button>
        {payment.status !== "open" && (
          <button disabled={state.saving} onClick={() => save("open")}>Undo review</button>
        )}
      </div>
      {state.error && <p className="problem" role="alert">The review was not saved. {state.error.message}.</p>}
    </section>
  );
}

export default function Detail({ id, onOpen, onClose, onSaved }) {
  const { data: t, error, reload } = useApi(`/api/transactions/${encodeURIComponent(id)}`);
  const close = useRef(null);
  useEffect(() => {
    const before = document.activeElement;
    close.current.focus();
    const key = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("keydown", key);
      before?.focus?.();
    };
  }, []);
  const current = t?.txn_id === id ? t : null;
  return (
    <aside className="detail" role="dialog" aria-label={`Payment ${id}`}>
      <div className="panel-head">
        <h2>Payment {id}</h2>
        <button ref={close} onClick={onClose}>Close</button>
      </div>
      {error && <Problem error={error} retry={reload} />}
      {current && (
        <>
          <p className="verdict"><strong>{Math.round(t.risk_score)}</strong> out of 100 <Level level={t.risk_level} /></p>
          {t.reasons.length > 0 && <ul>{t.reasons.map((r) => <li key={r}>{r}</li>)}</ul>}
          <Compare now={t} before={t.original} />
          {t.original && <button className="link" onClick={() => onOpen(t.original.txn_id)}>Open the earlier payment</button>}
          <p className="muted">
            {t.vendor_id} has {count(t.vendor.payments)} payments. A typical one is {money(t.vendor.median)}.
          </p>
          <ReviewForm key={`${id}${t.reviewed_at}`} payment={t} onDone={() => { reload(); onSaved(); }} />
        </>
      )}
    </aside>
  );
}
