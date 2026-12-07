import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileClock } from "lucide-react";
import { toast } from "sonner";
import { DetailRow, Field, textareaCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { reissueVisitInvoice } from "@/lib/api/billing";
import { invalidateBillingViews } from "@/lib/billingQueries";

const MIN_REASON = 10;

/**
 * Admin "Reissue invoice" (BIL-18) for a completed visit whose bill was voided
 * (billing state needs_reissue). The server checks the role, the state and the
 * reason; this form only collects the reason.
 */
export function ReissueInvoice({
  visitId,
  voidedNumber,
}: {
  visitId: string;
  voidedNumber?: string | null | undefined;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");

  const reissue = useMutation({
    mutationFn: () => reissueVisitInvoice(visitId, reason.trim()),
    onSuccess: (invoice) => {
      toast.success(`Invoice ${invoice.invoice_number ?? ""} reissued and ready for payment.`);
      setOpen(false);
      setReason("");
      invalidateBillingViews(queryClient);
    },
    onError: (error: Error) => toast.error(error.message),
  });

  if (!open) {
    return (
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>
        <FileClock /> Reissue invoice
      </Button>
    );
  }
  return (
    <form
      aria-label="Reissue invoice"
      className="space-y-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (reason.trim().length < MIN_REASON) {
          toast.error(`Give a reason of at least ${MIN_REASON} characters`);
          return;
        }
        reissue.mutate();
      }}
    >
      <DetailRow
        label="What happens"
        value={`A new invoice${voidedNumber ? ` replacing ${voidedNumber}` : ""} is issued for this visit with the same services at today's prices and a new number. Your reason is recorded in the audit log.`}
      />
      <Field label="Reason (required)">
        <textarea
          className={textareaCls}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          placeholder="e.g. Voided in error; the patient was seen and must be billed"
        />
      </Field>
      <div className="flex gap-2">
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(false)}>
          Cancel
        </Button>
        <Button type="submit" size="sm" disabled={reissue.isPending}>
          {reissue.isPending ? "Reissuing…" : "Reissue"}
        </Button>
      </div>
    </form>
  );
}
