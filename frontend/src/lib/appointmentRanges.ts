/**
 * Quick date ranges for appointment lists (APT-11). The server decides what
 * "today" means in the hospital time zone; the client only names the range.
 */
export const APPOINTMENT_RANGES = ["today", "tomorrow", "this_week", "past", "all"] as const;

export type AppointmentRange = (typeof APPOINTMENT_RANGES)[number];

export const RANGE_LABELS: Record<AppointmentRange, string> = {
  today: "Today",
  tomorrow: "Tomorrow",
  this_week: "This week",
  past: "Past",
  all: "All dates",
};

/** Staff open appointment lists to see today's work, so Today is the default. */
export const DEFAULT_RANGE: AppointmentRange = "today";

export function parseRange(value: unknown): AppointmentRange {
  return typeof value === "string" && (APPOINTMENT_RANGES as readonly string[]).includes(value)
    ? (value as AppointmentRange)
    : DEFAULT_RANGE;
}

/** "Today · 4 appointments" for list headers. */
export function rangeSummary(range: AppointmentRange, total: number | undefined): string {
  const label = RANGE_LABELS[range];
  if (total === undefined) return label;
  return `${label} · ${total} appointment${total === 1 ? "" : "s"}`;
}
