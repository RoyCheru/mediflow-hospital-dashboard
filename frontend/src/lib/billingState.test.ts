import { describe, expect, it } from "vitest";
import { billingStateLabel, billingStateMessage, billingStateTone } from "@/lib/billingState";
import type { BillingReasonCode, BillingState } from "@/types/api";

const item = (
  billing_state: BillingState,
  reason_code: BillingReasonCode,
  void_pending = false,
) => ({
  billing_state,
  reason_code,
  void_pending,
});

describe("billing state wording (BIL-18)", () => {
  it("labels every state the server returns", () => {
    expect(billingStateLabel("ready_for_payment")).toBe("Ready for payment");
    expect(billingStateLabel("awaiting_completion")).toBe("Awaiting visit completion");
    expect(billingStateLabel("needs_reissue")).toBe("Needs reissue");
    expect(billingStateLabel(null)).toBe("—");
    expect(billingStateTone("needs_reissue")).toBe("danger");
  });

  it("never calls a voided bill 'cancelled' and tells each role what happens next", () => {
    const voided = item("needs_reissue", "INVOICE_VOIDED");
    expect(billingStateMessage(voided, "desk")).toBe(
      "Invoice was voided. Waiting for an admin to reissue it.",
    );
    expect(billingStateMessage(voided, "admin")).toMatch(/^The invoice was voided\. Reissue it/);
    for (const audience of ["desk", "admin", "patient"] as const) {
      expect(billingStateMessage(voided, audience)).not.toMatch(/cancel|force-complete/i);
    }
  });

  it("explains a legacy invoice finalized before the visit was completed", () => {
    expect(billingStateMessage(item("awaiting_completion", "NOT_SEEN"))).toMatch(/not been seen/);
    expect(billingStateMessage(item("awaiting_completion", "FINALIZED_BEFORE_COMPLETION"))).toMatch(
      /doctor completes the visit/,
    );
  });

  it("mentions a pending void to staff, not to the patient", () => {
    const paid = item("paid", "PAID", true);
    expect(billingStateMessage(paid, "desk")).toMatch(/void request is waiting/);
    expect(billingStateMessage(paid, "patient")).not.toMatch(/void/);
  });
});
