import {
  Ban, Check, CircleAlert, CircleHelp, Clock, CopyCheck, Send, Siren, Tag, TriangleAlert, UserX, Users, X, type LucideIcon,
} from "lucide-react";
import { Component, useEffect, useRef, type ReactNode } from "react";

import type { Message, Order } from "./api";

type Tone = "neutral" | "info" | "good" | "warn" | "bad" | "urgent";

export function Badge({ tone, icon: Icon, children }: { tone: Tone; icon: LucideIcon; children: ReactNode }) {
  return (
    <span className={`badge ${tone}`}>
      <Icon size={14} aria-hidden /> {children}
    </span>
  );
}

export function OrderStatus({ status }: { status: Order["status"] }) {
  if (status === "Reported") return <Badge tone="good" icon={Check}>Reported</Badge>;
  if (status === "Cancelled") return <Badge tone="neutral" icon={Ban}>Cancelled</Badge>;
  return <Badge tone="info" icon={Clock}>Scheduled</Badge>;
}

export function Priority({ order }: { order: Order }) {
  // Red is only for scans somebody still has to act on.
  const open = order.status === "Scheduled";
  if (order.priority === "Urgent" && open) return <Badge tone="urgent" icon={Siren}>Urgent</Badge>;
  if (order.priority === "ASAP" && open) return <Badge tone="warn" icon={CircleAlert}>ASAP</Badge>;
  if (order.priority === "Unknown") {
    if (!order.localCode) return <span className="muted">Not received</span>;
    return <Badge tone="warn" icon={CircleHelp}>{order.priorityCode ? `Unknown: ${order.priorityCode}` : "Not given"}</Badge>;
  }
  return <span>{order.priority}</span>;
}

export const DuplicateBadge = () => <Badge tone="warn" icon={Users}>Possible duplicate</Badge>;
export const PatientBadge = () => <Badge tone="warn" icon={UserX}>Check patient</Badge>;
export const RepeatBadge = () => <Badge tone="warn" icon={CopyCheck}>Possible repeat</Badge>;
export const MappingBadge = () => <Badge tone="warn" icon={Tag}>Needs mapping</Badge>;

export function MessageStatus({ message }: { message: Message }) {
  if (message.fixed) return <Badge tone="neutral" icon={Check}>Rejected, now fixed</Badge>;
  if (message.checked) return <Badge tone="neutral" icon={Check}>Rejected, checked</Badge>;
  switch (message.status) {
    case "accepted":
      return <Badge tone="good" icon={Check}>Accepted</Badge>;
    case "rejected":
      return <Badge tone="bad" icon={X}>Rejected</Badge>;
    case "failed":
      return <Badge tone="bad" icon={TriangleAlert}>Failed on our side</Badge>;
    case "created":
      return <Badge tone="info" icon={Send}>Created</Badge>;
    default:
      return <Badge tone="neutral" icon={Clock}>Processing</Badge>;
  }
}

/** Details of one row, over the list. Esc, the close button and a click outside all close it. */
export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    body.current?.focus(); // so Tab starts inside the panel, without a ring on the close button
  }, []);
  return (
    <dialog
      ref={dialog}
      className="drawer"
      aria-label={title}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && dialog.current?.close()}
    >
      <div className="drawer-body" ref={body} tabIndex={-1}>
        <header>
          <h2>{title}</h2>
          <button className="icon-button" onClick={() => dialog.current?.close()} aria-label="Close" title="Close">
            <X size={20} aria-hidden />
          </button>
        </header>
        {children}
      </div>
    </dialog>
  );
}

/** The same filter on every list: one choice at a time, each with its number. */
export function Filter<T extends string>(props: {
  label: string;
  options: { value: T; label: string; count: number }[];
  value: T;
  onChange: (value: T) => void;
}) {
  return (
    <div className="segments" role="group" aria-label={props.label}>
      {props.options.map(({ value, label, count }) => (
        <button key={value} aria-pressed={value === props.value} onClick={() => props.onChange(value)}>
          {label} <span className="total">{count}</span>
        </button>
      ))}
    </div>
  );
}

export function Facts({ items }: { items: [label: string, value: ReactNode][] }) {
  return (
    <dl className="facts">
      {items.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

export function Loading() {
  return (
    <div className="loading" role="status" aria-label="Loading">
      {[1, 2, 3, 4].map((row) => <span key={row} />)}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

/** If a screen crashes, say so and offer a way back. React leaves the page blank otherwise. */
export class CrashGuard extends Component<{ children: ReactNode }, { crashed: boolean }> {
  state = { crashed: false };
  static getDerivedStateFromError() {
    return { crashed: true };
  }
  render() {
    if (!this.state.crashed) return this.props.children;
    return (
      <Empty title="This screen stopped working">
        <button className="button" onClick={() => location.reload()}>Reload</button>
      </Empty>
    );
  }
}
