import { useEffect, useRef, useState } from "react";

import { post, type Order } from "./api";
import { birthDate, dateTime } from "./format";
import { DuplicateBadge, Facts, PatientBadge } from "./ui";

// Text not yet final, kept when the panel closes by accident. A page reload clears it.
const drafts = new Map<number, string>();

export function Report({ order, refresh }: { order: Order; refresh: () => void }) {
  const [text, setText] = useState(drafts.get(order.id) ?? "");
  const [checking, setChecking] = useState(false);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const confirmation = useRef<HTMLElement>(null);
  useEffect(() => {
    if (checking) confirmation.current?.scrollIntoView({ block: "end" }); // so its buttons are in view
  }, [checking]);

  function write(value: string) {
    setText(value);
    drafts.set(order.id, value);
  }

  async function finalise() {
    setSending(true);
    const problem = await post(`/api/orders/${order.id}/report`, { findings: text });
    setSending(false);
    setError(problem);
    if (!problem) drafts.delete(order.id);
    refresh();
  }

  if (order.report) {
    return (
      <section className="report">
        <h3>Final report</h3>
        <p className="findings">{order.report.findings}</p>
        <p className="muted">
          Final since {dateTime(order.report.finalisedAt)}.{" "}
          <a className="plain" href={`#/messages/${order.report.messageRow}`}>See the message for the hospital</a>
        </p>
      </section>
    );
  }

  if (order.status === "Cancelled") {
    // The hospital can cancel while someone is typing. Say so, and do not throw their text away.
    if (!text) return null;
    return (
      <section className="report">
        <h3>Report not sent</h3>
        <p className="error">The hospital has cancelled this order.</p>
        <p className="findings">{text}</p>
      </section>
    );
  }

  if (order.needsMapping) {
    const reason = "Link the procedure to a standard one first";
    return (
      <section className="report">
        <h3>Report</h3>
        <span title={reason}><button className="button" disabled>Write report</button></span>
        <p className="muted">{reason}.</p>
      </section>
    );
  }

  if (checking) {
    return (
      <section className="report" ref={confirmation}>
        <h3>Is this the right patient?</h3>
        <div className="confirm">
          <Facts
            items={[
              ["Patient", <strong>{order.patient.name}</strong>],
              ["Patient ID", <strong>{order.patient.mrn}</strong>],
              ["Born", birthDate(order.patient.birthDate)],
              ["Procedure", order.procedure],
            ]}
          />
          {order.otherPerson && <PatientBadge />}
          {order.duplicates.length > 0 && <DuplicateBadge />}
          <p className="findings">{text.trim()}</p>
        </div>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="actions">
          <button className="button primary" onClick={finalise} disabled={sending} title={sending ? "Saving" : undefined}>
            {sending ? "Saving…" : "Make final"}
          </button>
          <button className="button" onClick={() => setChecking(false)} disabled={sending} title={sending ? "Saving" : undefined}>
            Back to editing
          </button>
        </div>
        <p className="muted">A final report can't be changed.</p>
      </section>
    );
  }

  const empty = !text.trim();
  return (
    <section className="report">
      <label htmlFor="findings">Report</label>
      <textarea
        id="findings"
        value={text}
        onChange={(event) => write(event.target.value)}
        placeholder="Findings and impression"
      />
      <span title={empty ? "Write the findings first" : undefined}>
        <button className="button primary" disabled={empty} onClick={() => { setError(null); setChecking(true); }}>
          Check and finalise
        </button>
      </span>
    </section>
  );
}
