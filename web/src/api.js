import { useCallback, useEffect, useState } from "react";

export async function request(url, options) {
  const res = await fetch(url, options);
  if (!res.ok) throw new Error(`The server answered with error ${res.status}`);
  return res.json();
}

/** Load a URL; keeps the old data on screen while new data is on its way. */
export function useApi(url) {
  const [state, setState] = useState({ loading: true });
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    if (!url) return setState({ loading: false });
    const stop = new AbortController();
    setState((s) => ({ ...s, loading: true, error: null }));
    request(url, { signal: stop.signal })
      .then((data) => setState({ data, url, loading: false }))
      .catch((error) => {
        if (!stop.signal.aborted) setState({ error, loading: false });
      });
    return () => stop.abort();
  }, [url, turn]);
  const reload = useCallback(() => setTurn((t) => t + 1), []);
  return { ...state, reload };
}

const rupees = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const short = new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", notation: "compact", maximumFractionDigits: 1,
});
const whole = new Intl.NumberFormat("en-IN");

export const money = (n) => rupees.format(n);
export const moneyShort = (n) => short.format(n);
export const count = (n) => whole.format(n);
export const day = (s) =>
  new Date(s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
export const dayTime = (s) =>
  new Date(s).toLocaleString("en-IN", {
    weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit",
  });
