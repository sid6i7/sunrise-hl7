import { ArrowDownLeft, ArrowUpRight, Check, Copy, RotateCw, TriangleAlert, Unlink } from "lucide-react";
import { useState } from "react";

import { post, send, useLive, type Message, type MessageLog as Log, type Missed } from "./api";
import { exactTime, hl7Lines } from "./format";
import { Badge, Drawer, Empty, Facts, Filter, Loading, MessageStatus } from "./ui";

const PAGE = 50;

export function MessageLog({ openId, refreshCount }: { openId: number | null; refreshCount: () => void }) {
  const [onlyToFix, setOnlyToFix] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const [retried, setRetried] = useState<string | null>(null);
  const { data: log, refresh: refreshLog } = useLive<Log>(
    `/api/messages?limit=${limit}${onlyToFix ? "&toFix" : ""}${openId ? `&open=${openId}` : ""}`,
  );
  if (!log) return <Loading />;

  function refresh() {
    refreshLog();
    refreshCount(); // the number next to "Message log"
  }

  const selected = [log.open, ...log.messages].find((message) => message?.id === openId);

  async function tryAllAgain() {
    const { data, error } = await send<{ accepted: number; rejected: number }>("/api/messages/retry", {});
    setRetried(error ?? `${data!.accepted} accepted, ${data!.rejected} still rejected`);
    refresh();
  }

  async function tryAgain(message: Message) {
    const { data, error } = await send<{ accepted: boolean }>(`/api/messages/${message.id}/retry`, {});
    refresh();
    if (!data?.accepted) return error ?? "Still rejected. The reasons are above.";
    setRetried(`Message ${message.messageId} accepted`);
    location.hash = "#/messages";
    return null;
  }

  // A gap shows just below the message that came after it. In "To fix" that message may not be in the list.
  const rows = [
    ...log.messages.map((message) => ({ at: message.id, element: <Row key={message.id} message={message} /> })),
    ...log.missed.map((gap) => ({ at: gap.row - 0.5, element: <MissedRow key={`gap ${gap.row}`} gap={gap} refresh={refresh} /> })),
  ].sort((a, b) => b.at - a.at);
  return (
    <>
      {log.configProblems.map((problem) => (
        <div className="note bad" role="alert" key={problem}>
          <strong><TriangleAlert size={16} aria-hidden /> Hospital config not loaded</strong>
          <p>{problem}</p>
        </div>
      ))}
      <div className="toolbar">
        <Filter
          label="Filter messages"
          options={[
            { value: "all", label: "All", count: log.total },
            { value: "toFix", label: "To fix", count: log.toFix },
          ]}
          value={onlyToFix ? "toFix" : "all"}
          onChange={(value) => {
            setOnlyToFix(value === "toFix");
            setRetried(null);
          }}
        />
        <div className="actions">
          <span role="status">{retried}</span>
          {onlyToFix && log.rejected > 0 && <RetryButton label="Try all again" onClick={tryAllAgain} />}
        </div>
      </div>
      {rows.length === 0 ? (
        onlyToFix
          ? <Empty title="Nothing to fix">Every rejected or missed message has been dealt with.</Empty>
          : <Empty title="No messages yet">Messages appear here as soon as a hospital sends them.</Empty>
      ) : (
        <table className="messages">
          <thead>
            <tr>
              <th>Time</th>
              <th>Message</th>
              <th>Message ID</th>
              <th>Order</th>
              <th>Status</th>
              <th>Details</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => row.element)}
          </tbody>
        </table>
      )}
      {log.more && (
        <button className="button" onClick={() => setLimit(limit + PAGE)}>Show more</button>
      )}
      {selected && <MessageDrawer key={selected.id} message={selected} refresh={refresh} tryAgain={() => tryAgain(selected)} />}
    </>
  );
}

function Row({ message }: { message: Message }) {
  const link = `#/messages/${message.id}`;
  const lines = [...message.errors, ...message.notes];
  const Direction = message.direction === "in" ? ArrowDownLeft : ArrowUpRight;
  return (
    <tr onClick={() => (location.hash = link)}>
      <td data-cell="time">{exactTime(message.createdAt)}</td>
      <td data-cell="kind">
        <a href={link}>
          <Direction size={16} aria-label={message.direction === "in" ? "Received" : "Sent"} /> {message.kind}
        </a>
        <small>{message.hospital ?? "Unknown sender"}</small>
      </td>
      <td data-cell="id">{message.messageId || <span className="muted">None</span>}</td>
      <td data-cell="order">{message.order ?? <span className="muted">–</span>}</td>
      <td data-cell="status"><MessageStatus message={message} /></td>
      <td data-cell="details">
        {lines.length > 0 && <span className="clamp">{lines[0]}</span>}
        {lines.length > 1 && <small>and {lines.length - 1} more</small>}
      </td>
    </tr>
  );
}

function MissedRow({ gap, refresh }: { gap: Missed; refresh: () => void }) {
  return (
    <tr className={gap.checked ? "missed checked" : "missed"}>
      <td colSpan={6}>
        <div>
          <span><Unlink size={14} aria-hidden /> {missedText(gap)}</span>
          <div className="actions">
            {!gap.checked && <CopyButton label="Copy for hospital IT" text={missedNote(gap)} />}
            <CheckedButton url={`/api/messages/${gap.row}/missed/checked`} checked={gap.checked} refresh={refresh} />
          </div>
        </div>
      </td>
    </tr>
  );
}

/** Takes something off "To fix" once a person has dealt with it with the hospital. Undo puts it back. */
function CheckedButton({ url, checked, refresh }: { url: string; checked: boolean; refresh: () => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function save() {
    setSaving(true);
    setError(await post(url, { checked: !checked }));
    setSaving(false);
    refresh();
  }
  return (
    <>
      {checked && <Badge tone="neutral" icon={Check}>Checked</Badge>}
      <button className={checked ? "text-button" : "button"} onClick={save} disabled={saving} title={saving ? "Saving" : undefined}>
        {checked ? "Undo" : <><Check size={14} aria-hidden /> Mark as checked</>}
      </button>
      {error && <span className="error" role="alert">{error}</span>}
    </>
  );
}

function MessageDrawer(props: { message: Message; refresh: () => void; tryAgain: () => Promise<string | null> }) {
  const { message, refresh, tryAgain } = props;
  const [problem, setProblem] = useState<string | null>(null);
  const rejected = message.status === "rejected";
  return (
    <Drawer title={`${message.kind} ${message.messageId ?? ""}`} onClose={() => (location.hash = "#/messages")}>
      <Facts
        items={[
          ["Status", <MessageStatus message={message} />],
          [message.direction === "in" ? "Received" : "Created", exactTime(message.createdAt)],
          ["Hospital", message.hospital ?? "Unknown sender"],
          ["Order", message.order ?? "None"],
          ["Patient ID", message.mrn ?? "None"],
        ]}
      />
      {message.errors.length > 0 && (
        <div className="note bad">
          <strong>{rejected ? "What the hospital needs to fix" : "What went wrong"}</strong>
          <ul>{message.errors.map((error) => <li key={error}>{error}</li>)}</ul>
          <div className="actions">
            {rejected && <CopyButton label="Copy for hospital IT" text={noteForHospital(message)} />}
            {!message.fixed && <RetryButton label="Try again" onClick={async () => setProblem(await tryAgain())} />}
            {!message.fixed && <CheckedButton url={`/api/messages/${message.id}/checked`} checked={message.checked} refresh={refresh} />}
            <span role="status">{problem}</span>
          </div>
        </div>
      )}
      {message.notes.length > 0 && (
        <div className="note warn">
          <ul>{message.notes.map((note) => <li key={note}>{note}</li>)}</ul>
        </div>
      )}
      <Hl7 title={message.direction === "in" ? "Message received" : "Message"} raw={message.raw} />
      {message.reply && <Hl7 title="Our reply" raw={message.reply} />}
    </Drawer>
  );
}

function Hl7({ title, raw }: { title: string; raw: string }) {
  return (
    <section>
      <div className="heading">
        <h3>{title}</h3>
        <CopyButton label="Copy" text={hl7Lines(raw)} />
      </div>
      <div className="hl7">
        {hl7Lines(raw) ? hl7Lines(raw).split("\n").map((line, index) => <code key={index}>{line}</code>) : "(empty)"}
      </div>
    </section>
  );
}

function RetryButton({ label, onClick }: { label: string; onClick: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  async function run() {
    setBusy(true);
    await onClick();
    setBusy(false);
  }
  return (
    <button className="button" onClick={run} disabled={busy} title={busy ? "Trying again" : "Use this after you fix the hospital's config"}>
      <RotateCw size={14} aria-hidden /> {label}
    </button>
  );
}

function CopyButton({ label, text }: { label: string; text: string }) {
  const [state, setState] = useState<"ready" | "copied" | "failed">("ready");
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setState("copied");
    } catch {
      setState("failed");
    }
    setTimeout(() => setState("ready"), 2000);
  }
  return (
    <button className="button" onClick={copy}>
      <Copy size={14} aria-hidden /> {{ ready: label, copied: "Copied", failed: "Couldn't copy" }[state]}
    </button>
  );
}

const noteForHospital = (message: Message) =>
  [
    `Message ${message.messageId || "(no message ID)"} was rejected.`,
    ...message.errors.map((error) => `- ${error}`),
    "Please fix this in the HIS and send the message again.",
  ].join("\n");

const missedText = ({ first, last, count }: Missed) =>
  count === 1 ? `${first} was not received` : `${first} to ${last} were not received (${count} messages)`;

const missedNote = ({ first, last, count, before, after }: Missed) =>
  count === 1
    ? `We did not receive message ${first}. It falls between ${before} and ${after}. ` +
      "Please check what it was, and send it again if it was meant for us."
    : `We did not receive messages ${first} to ${last} (${count} messages). They fall between ${before} and ${after}. ` +
      "Please check what they were, and send them again if they were meant for us.";
