const SEX: Record<string, string> = { F: "Female", M: "Male", O: "Other", U: "Sex unknown" };

export const sexName = (code: string) => SEX[code] ?? "Sex not given";

/** "28 Dec, 09:45", with the year only when it is not this year. */
export function dateTime(iso: string): string {
  return `${day(iso)}, ${time(iso, { hour: "2-digit", minute: "2-digit" })}`;
}

/** "28 Dec, 09:45:07", for messages, where the seconds help to find one in another system. */
export function exactTime(iso: string): string {
  return `${day(iso)}, ${time(iso, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
}

const time = (iso: string, options: Intl.DateTimeFormatOptions) => new Date(iso).toLocaleTimeString("en-GB", options);

function day(iso: string): string {
  const date = new Date(iso);
  const year = date.getFullYear() === new Date().getFullYear() ? undefined : "numeric";
  return date.toLocaleDateString("en-GB", { day: "numeric", month: "short", year });
}

/** The month is written as a word, so nobody has to guess which number is the day. */
export function birthDate(iso: string | null): string {
  if (!iso) return "Not given";
  return new Date(`${iso}T00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

export function age(iso: string | null): string | null {
  if (!iso) return null;
  const born = new Date(`${iso}T00:00`);
  const now = new Date();
  const hadBirthday =
    now.getMonth() > born.getMonth() || (now.getMonth() === born.getMonth() && now.getDate() >= born.getDate());
  const years = now.getFullYear() - born.getFullYear() - (hadBirthday ? 0 : 1);
  return years < 1 ? "Under 1 year" : `${years} ${years === 1 ? "year" : "years"}`;
}

/** HL7 separates lines with a carriage return, which browsers do not show as a new line. */
export const hl7Lines = (raw: string) => raw.replace(/\r\n?/g, "\n").trim();
