import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { Badge, DetailRow, Field, textareaCls } from "@/components/kit";
import { ReissueInvoice } from "@/components/admin/ReissueInvoice";
import { Button } from "@/components/ui/button";
import { billingKeys, getVisitBillingState } from "@/lib/api/billing";
import { forceCompleteVisit } from "@/lib/api/visits";
import { invalidateBillingViews } from "@/lib/billingQueries";
import { billingStateLabel, billingStateMessage, billingStateTone } from "@/lib/billingState";
import type { Visit } from "@/types/api";

const MIN_REASON = 10;

/**
 * The visit's bill state (BIL-18, from the server) and the admin action it
 * allows: "Force-complete visit" while the visit is not completed (BIL-17), or
 * "Reissue invoice" when a completed visit's bill was voided (needs_reissue).
 * Reasons are mandatory and audit-logged; the server enforces every rule.
 */
export function ForceCompleteVisit({ visit }: { visit: Visit }) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [open, setOpen] = useState(false);
  const bill = useQuery({
    queryKey: billingKeys.visitState(visit.id),
    queryFn: () => getVisitBillingState(visit.id),
  });
  const state = bill.data;
  const canForce =
    state?.billing_state === "awaiting_completion" &&
    (!visit.completed_at || state.reason_code === "DRAFT_AFTER_COMPLETION");
  const canReissue = state?.billing_state === "needs_reissue";
  const active = state?.invoices.find((item) => item.id === state.active_invoice_id);
  const voided = state?.invoices.find((item) => item.status === "VOIDED");

  const force = useMutation({
    mutationFn: () => forceCompleteVisit(visit.id, reason.trim()),
    onSuccess: (result) => {
      toast.success(
        result.invoice
          ? `Visit completed. Invoice ${result.invoice.invoice_number ?? ""} finalized.`
          : "Visit completed.",
      );
      setOpen(false);
      setReason("");
      invalidateBillingViews(queryClient);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <section aria-label="Visit bill" className="space-y-3 rounded-xl border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm font-semibold">Bill</p>
        {state ? (
          <>
            <Badge tone={billingStateTone(state.billing_state)}>
              {billingStateLabel(state.billing_state)}
            </Badge>
            <span className="text-xs text-muted-foreground">
              {[active?.invoice_number, billingStateMessage(state, "admin")]
                .filter(Boolean)
                .join(" · ")}
            </span>
          </>
        ) : (
          <span className="text-xs text-muted-foreground">Loading…</span>
        )}
      </div>
      {canReissue && voided?.void_reason && (
        <p className="text-xs text-muted-foreground">
          Voided {voided.invoice_number ?? "bill"}: {voided.void_reason}
        </p>
      )}
      {canReissue && <ReissueInvoice visitId={visit.id} voidedNumber={voided?.invoice_number} />}
      {canForce && !open && (
        <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
          <ShieldAlert /> Force-complete visit
        </Button>
      )}
      {open && (
        <form
          aria-label="Force-complete visit"
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (reason.trim().length < MIN_REASON) {
              toast.error(`Give a reason of at least ${MIN_REASON} characters`);
              return;
            }
            force.mutate();
          }}
        >
          <DetailRow
            label="What happens"
            value="The visit is completed and its bill finalized for payment. Your reason is recorded in the audit log."
          />
          <Field label="Reason (required)">
            <textarea
              className={textareaCls}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              placeholder="e.g. Doctor left before completing; patient was seen and discharged"
            />
          </Field>
          <div className="flex gap-2">
            <Button type="button" variant="outline" size="sm" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={force.isPending}>
              {force.isPending ? "Completing…" : "Force-complete"}
            </Button>
          </div>
        </form>
      )}
    </section>
  );
}
