import type { BillingReasonCode, BillingState, BillingStateFields } from "@/types/api";

/**
 * Wording for the server's billing state (BIL-18). The state, reason and
 * `payable` come from the API (app/billing/state.py); this file only turns them
 * into words for the person looking. It never decides what is payable.
 */

export type BillingAudience = "desk" | "admin" | "patient";

type Tone = "success" | "danger" | "warning" | "info" | "muted";

const LABELS: Record<BillingState, string> = {
  awaiting_completion: "Awaiting visit completion",
  ready_for_payment: "Ready for payment",
  partially_paid: "Partially paid · balance due",
  paid: "Paid",
  no_charge: "No charge",
  refunded: "Refunded",
  needs_reissue: "Needs reissue",
  voided: "Voided",
};

const TONES: Record<BillingState, Tone> = {
  awaiting_completion: "warning",
  ready_for_payment: "info",
  partially_paid: "warning",
  paid: "success",
  no_charge: "muted",
  refunded: "muted",
  needs_reissue: "danger",
  voided: "muted",
};

export function billingStateLabel(state: BillingState | null | undefined): string {
  return state ? LABELS[state] : "—";
}

export function billingStateTone(state: BillingState | null | undefined): Tone {
  return state ? TONES[state] : "muted";
}

/** One sentence on what the state means for this audience and what happens next. */
export function billingStateMessage(
  item: Pick<BillingStateFields, "billing_state" | "reason_code" | "void_pending">,
  audience: BillingAudience = "desk",
): string {
  const reason: BillingReasonCode = item.reason_code;
  let message: string;
  switch (reason) {
    case "NO_INVOICE_YET":
    case "DRAFT_OPEN":
      message =
        audience === "patient"
          ? "Your bill is being prepared and will be ready when your visit ends."
          : "Draft: the bill is finalized when the doctor completes the visit.";
      break;
    case "DRAFT_AFTER_COMPLETION":
      message =
        audience === "admin"
          ? "The visit is completed but its bill is still a draft (legacy). Force-complete finalizes it."
          : "The visit is completed but its bill is still a draft. An admin must finalize it.";
      break;
    case "FINALIZED_BEFORE_COMPLETION":
      message =
        "Finalized before the visit was completed. Payments open when the doctor completes the visit.";
      break;
    case "NOT_SEEN":
      message = "The patient has not been seen yet. Payments open once the visit is completed.";
      break;
    case "FINALIZED":
      message = audience === "patient" ? "Ready to pay." : "Finalized and ready for payment.";
      break;
    case "BALANCE_DUE":
      message = "Part paid; the balance is still due.";
      break;
    case "PAID":
    case "NOTHING_DUE":
      message = "Settled in full.";
      break;
    case "ZERO_TOTAL":
      message = "Nothing to collect: the visit had no billable charge.";
      break;
    case "REFUNDED":
      message = "The payment was refunded.";
      break;
    case "INVOICE_VOIDED":
      message =
        audience === "admin"
          ? "The invoice was voided. Reissue it so the visit can be paid."
          : "Invoice was voided. Waiting for an admin to reissue it.";
      break;
    case "NO_INVOICE":
      message =
        audience === "admin"
          ? "No invoice was created for this completed visit. Reissue one so it can be paid."
          : "No invoice was created for this visit. Waiting for an admin to issue one.";
      break;
    case "VOIDED":
      message = "This invoice was voided; it cannot be paid.";
      break;
    case "REPLACED":
      message = "This invoice was voided and replaced by a reissued invoice.";
      break;
    case "NOT_ACTIVE":
      message = "Another invoice is the active bill for this visit; this one cannot be paid.";
      break;
    default:
      message = billingStateLabel(item.billing_state);
  }
  if (item.void_pending && audience !== "patient") {
    message += " A void request is waiting for an admin decision.";
  }
  return message;
}
