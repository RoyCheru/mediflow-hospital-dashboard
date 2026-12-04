import type { AppliedRange, ResultFlag } from "@/types/lab";

/**
 * LAB-10: the flag shown while typing, before the autosave returns the server's
 * flag. Same boundaries as the backend engine (`classify`): critical when at or
 * beyond a critical limit, low/high strictly outside the range, the limits
 * themselves normal, and no flag without a range.
 */
export function provisionalFlag(value: number, range: AppliedRange | null): ResultFlag {
  if (!range || Number.isNaN(value)) return "none";
  if (range.critical_low != null && value <= range.critical_low) return "critical_low";
  if (range.critical_high != null && value >= range.critical_high) return "critical_high";
  if (range.low != null && value < range.low) return "low";
  if (range.high != null && value > range.high) return "high";
  if (range.low == null && range.high == null) return "none";
  return "normal";
}

export const FLAG_LABEL: Record<ResultFlag, string> = {
  normal: "Normal",
  low: "L",
  high: "H",
  critical_low: "Critical low",
  critical_high: "Critical high",
  abnormal: "Abnormal",
  none: "—",
};

export const isCritical = (flag: ResultFlag) => flag === "critical_low" || flag === "critical_high";
