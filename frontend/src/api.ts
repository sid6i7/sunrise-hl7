import { useEffect, useState } from "react";

// These match what backend/views.py returns.

export type Person = {
  mrn: string;
  name: string;
  birthDate: string | null;
  sex: string;
  phone: string;
};

export type Order = {
  id: number;
  number: string;
  hospital: string;
  patient: Person;
  duplicates: Person[];
  otherPerson: { name: string; sex: string } | null; // who the order names, if not this patient
  repeats: string[]; // other orders for the same patient, scan and time
  procedure: string | null;
  modality: string | null;
  localCode: string | null;
  localName: string | null;
  standardCode: string | null;
  needsMapping: boolean;
  approvedOnScreen: boolean;
  priority: "Urgent" | "ASAP" | "Routine" | "Unknown";
  priorityCode: string | null;
  scheduledAt: string | null;
  status: "Scheduled" | "Reported" | "Cancelled";
  report: { findings: string; finalisedAt: string; messageRow: number } | null;
};

export type Procedure = { code: string; name: string; modality: string };

export type Suggestion = {
  status: "found" | "none" | "off" | "unavailable";
  code: string | null;
  reason: string | null;
};

export type Message = {
  id: number;
  direction: "in" | "out";
  status: "received" | "accepted" | "rejected" | "failed" | "created";
  fixed: boolean;
  messageId: string | null;
  hospital: string | null;
  kind: string;
  order: string | null;
  mrn: string | null;
  errors: string[];
  notes: string[];
  raw: string;
  reply: string | null;
  createdAt: string;
  checked: boolean; // a person marked it as dealt with
};

/** Messages that never arrived, from first to last. */
export type Missed = {
  row: number; // the message just after them
  hospital: string;
  first: string;
  last: string;
  count: number;
  before: string;
  after: string;
  checked: boolean;
};

export type MessageLog = {
  messages: Message[];
  missed: Missed[];
  open: Message | null; // the message in the address, which may be too old to be in the list
  total: number;
  rejected: number; // still to fix
  toFix: number; // rejected and missed
  more: boolean;
  configProblems: string[];
};

const REFRESH_MS = 3000;

/** Loads a URL and keeps it fresh. If the server stops answering, the last data stays on screen. */
export function useLive<T>(url: string): { data: T | null; offline: boolean; refresh: () => void } {
  const [version, setVersion] = useState(0);
  const [data, setData] = useState<T | null>(null);
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function load() {
      try {
        const next = await get<T>(url);
        if (stopped) return;
        setData(next);
        setOffline(false);
      } catch (error) {
        console.error(error);
        if (!stopped) setOffline(true);
      }
      if (!stopped) timer = window.setTimeout(load, REFRESH_MS);
    }
    load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [url, version]);

  return { data, offline, refresh: () => setVersion((current) => current + 1) };
}

export async function get<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return (await response.json()) as T;
}

/** Sends a change. Returns why it was refused, or null when it worked. */
export const post = async (url: string, body: object) => (await send(url, body)).error;

/** Sends a change whose answer matters. Exactly one of data and error is set. */
export async function send<T>(url: string, body: object): Promise<{ data: T; error: null } | { data: null; error: string }> {
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (response.ok) return { data: (await response.json()) as T, error: null };
    const { error } = (await response.json()) as { error: string };
    return { data: null, error };
  } catch (error) {
    console.error(error);
    return { data: null, error: "Can't reach the server. Nothing was saved. Try again." };
  }
}
