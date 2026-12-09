import type { RecentLabResult } from "@/types/lab";

/** In-app notifications that mean the "Lab results" widget is out of date. */
export const LAB_RESULT_EVENTS = ["lab.results_released", "lab.critical_result"];

/** Poll interval while the dashboard has focus (no push channel in the app). */
export const LAB_RESULTS_POLL_MS = 30_000;

/** The newest lab-result notification id, to refetch the widget when it changes. */
export function latestLabResultNotification(
  items: { id: string; event_type: string | null }[] | undefined,
): string | null {
  return items?.find((item) => LAB_RESULT_EVENTS.includes(item.event_type ?? ""))?.id ?? null;
}

/** "2 critical · 1 abnormal · 3 normal": critical first, zero groups left out. */
export function flagSummaryText(flags: RecentLabResult["flags"]): string {
  const parts = (["critical", "abnormal", "normal"] as const)
    .filter((group) => (flags[group] ?? 0) > 0)
    .map((group) => `${flags[group]} ${group}`);
  return parts.length ? parts.join(" · ") : "No flagged values";
}
