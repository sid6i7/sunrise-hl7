import { Sparkles } from "lucide-react";
import { useEffect, useState } from "react";

import { get, post, send, type Order, type Procedure, type Suggestion } from "./api";
import { MappingBadge } from "./ui";

/** Links the hospital's procedure code to a standard one. The AI may suggest, a person always decides. */
export function Mapping({ order, waiting, refresh }: { order: Order; waiting: number; refresh: () => void }) {
  const [procedures, setProcedures] = useState<Procedure[]>([]);
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [choice, setChoice] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Two separate requests, so the list can be used while the AI is still thinking.
  useEffect(() => {
    get<Procedure[]>("/api/procedures").then(setProcedures, () => setError("Can't load the procedure list. Close and try again."));
    get<Suggestion>(`/api/orders/${order.id}/suggestion`).then(setSuggestion, () =>
      setSuggestion({ status: "unavailable", code: null, reason: null }),
    );
  }, [order.id]);

  async function link(standardCode: string) {
    setSaving(true);
    setError(await post(`/api/orders/${order.id}/mapping`, { standardCode }));
    setSaving(false);
    refresh();
  }

  const suggested = procedures.find((procedure) => procedure.code === suggestion?.code);
  const others = procedures.filter((procedure) => procedure !== suggested);
  const wait = saving ? "Saving" : undefined;
  return (
    <div className="note warn mapping">
      <MappingBadge />
      <p>
        Which procedure is <strong>{order.localName || order.localCode}</strong>
        {order.localName && <> (<code>{order.localCode}</code>)</>}?
      </p>

      <div className="suggestion" aria-live="polite">
        <span className="by-ai"><Sparkles size={14} aria-hidden /> AI suggestion</span>
        {!suggestion && <p className="muted">Looking for a match…</p>}
        {suggestion?.status === "off" && <p>AI suggestions are off. Add a Gemini API key to turn them on.</p>}
        {suggestion?.status === "unavailable" && <p>Not available right now. Choose from the list.</p>}
        {suggestion?.status === "none" && <p>No match on the list. {suggestion.reason}</p>}
        {suggested && (
          <>
            <p><strong>{suggested.name}</strong> ({suggested.modality})</p>
            <p className="muted">{suggestion?.reason}</p>
            <button className="button primary" onClick={() => link(suggested.code)} disabled={saving} title={wait}>
              Approve
            </button>
          </>
        )}
      </div>

      <label htmlFor="procedure">{suggested ? "Or choose another" : "Choose a procedure"}</label>
      <div className="actions">
        <select id="procedure" value={choice} onChange={(event) => setChoice(event.target.value)}>
          <option value="" disabled>Select…</option>
          {others.map((procedure) => (
            <option key={procedure.code} value={procedure.code}>{procedure.name} ({procedure.modality})</option>
          ))}
        </select>
        <span title={choice ? wait : "Select a procedure first"}>
          <button className="button" onClick={() => link(choice)} disabled={!choice || saving}>Link</button>
        </span>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      <p className="muted">
        Applies to every {order.hospital} order with this code{waiting > 1 && `, including ${waiting} waiting now`}.
      </p>
    </div>
  );
}

export type Undone = { procedure: string | null; reported: string[] };

/** The procedure of an order. If its link was approved on screen, it can be undone here. */
export function LinkedProcedure(props: { order: Order; onUndone: (undone: Undone) => void; refresh: () => void }) {
  const { order, onUndone, refresh } = props;
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function undo() {
    setSaving(true);
    const { data, error } = await send<{ reported: string[] }>(`/api/orders/${order.id}/mapping/undo`, {});
    setSaving(false);
    setError(error);
    if (data) onUndone({ procedure: order.procedure, reported: data.reported });
    refresh();
  }

  return (
    <>
      {order.procedure ?? "Order not received"}
      {order.approvedOnScreen && (
        <small className="linked">
          Linked from <code>{order.localCode}</code> on screen
          <button className="text-button" onClick={undo} disabled={saving} title={saving ? "Saving" : undefined}>Undo</button>
        </small>
      )}
      {error && <p className="error" role="alert">{error}</p>}
    </>
  );
}

/** A final report keeps the link it was made with, so a person has to check it. */
export function ReportsToCheck({ procedure, reported }: Undone) {
  if (reported.length === 0) return null;
  return (
    <div className="note bad" role="status">
      <strong>{reported.length === 1 ? "Check this final report" : "Check these final reports"}</strong>
      <p>{reported.join(", ")}: reported as {procedure}, using the link you just undid.</p>
    </div>
  );
}
