import type { PregnancyStatus } from "@/types/lab";

/**
 * UAT round 2: the order form's pregnancy question. Asked only when the server
 * says the visit's patient is a female aged 12 to 55. Defaults to "unknown",
 * except that a deliberate choice ("unknown" included) is needed before signing
 * when a selected test has pregnancy-specific ranges or calculations. The
 * server enforces the same rule at signing.
 */
export function pregnancyForm(
  applicable: boolean,
  selected: { pregnancy_sensitive?: boolean }[],
  chosen: PregnancyStatus | "",
  suggested = false,
) {
  const required = applicable && selected.some((item) => item.pregnancy_sensitive);
  // A status suggested by an active pregnancy record is never applied
  // silently: the doctor must explicitly confirm or change it before signing.
  const needsChoice = required || (applicable && suggested);
  const choice: PregnancyStatus | "" = !applicable ? "" : chosen || (needsChoice ? "" : "unknown");
  return { asks: applicable, required, choice, missing: needsChoice && chosen === "" };
}
