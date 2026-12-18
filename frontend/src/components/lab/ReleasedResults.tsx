import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, Field, Modal, textareaCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { FlagBadge } from "@/components/lab/ResultWorkspace";
import { errorMessage } from "@/lib/api/client";
import { acknowledgeCritical } from "@/lib/api/lab";
import { formatDateTime } from "@/lib/format";
import { isCritical } from "@/lib/labFlags";
import type { LabOrderItem } from "@/types/lab";

/**
 * LAB-12, LAB-14: released results as the clinician sees them, read from the
 * snapshot stored at release (later catalog edits never change this view).
 */
export function ReleasedResults({
  item,
  onAcknowledged,
  coveringFor,
}: {
  item: LabOrderItem;
  onAcknowledged: () => void;
  coveringFor?: string | null | undefined;
}) {
  const [acknowledging, setAcknowledging] = useState(false);
  const first = item.results[0];
  const alert = item.critical_alert;
  return (
    <div className="w-full rounded-lg bg-secondary/40 p-2">
      {coveringFor && (
        <p className="mb-1 text-xs font-medium text-info">Covering for {coveringFor}</p>
      )}
      {alert && !alert.acknowledged_at && (
        <div
          role="alert"
          className="mb-2 flex flex-wrap items-center gap-2 rounded-md bg-destructive/10 p-2 text-sm font-medium text-destructive"
        >
          Critical result: acknowledge that you have seen it.
          <Button size="sm" onClick={() => setAcknowledging(true)}>
            Acknowledge
          </Button>
        </div>
      )}
      {alert?.acknowledged_at && (
        <p className="mb-2 text-xs text-muted-foreground">
          Critical result acknowledged by {alert.acknowledged_by} at{" "}
          {formatDateTime(alert.acknowledged_at)}.
        </p>
      )}
      <table className="w-full text-sm" aria-label={`Results for ${item.name}`}>
        <thead>
          <tr className="text-left text-xs text-muted-foreground">
            <th className="p-1">Parameter</th>
            <th className="p-1">Result</th>
            <th className="p-1">Flag</th>
            <th className="p-1">Reference range</th>
          </tr>
        </thead>
        <tbody>
          {item.results.map((result) => (
            <tr
              key={result.parameter.code}
              className={isCritical(result.flag) ? "bg-destructive/5" : undefined}
            >
              <td className="p-1">{result.parameter.name}</td>
              <td className="p-1 font-medium">
                {result.not_performed_reason
                  ? `Not performed (${result.not_performed_reason})`
                  : `${result.display_value ?? "—"} ${result.unit ?? ""}`}
                {result.interpretation && (
                  <span className="block text-xs font-normal text-muted-foreground">
                    {result.interpretation}
                  </span>
                )}
              </td>
              <td className="p-1">
                <FlagBadge flag={result.flag} />
              </td>
              <td className="p-1 text-xs">{result.range?.text ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {first && (
        <p className="mt-1 text-xs text-muted-foreground">
          {first.item_interpretation && (
            <span className="block text-foreground">{first.item_interpretation}</span>
          )}
          {first.item_comment && <span className="block">Lab comment: {first.item_comment}</span>}
          Released {formatDateTime(first.released_at)} · performed by{" "}
          {first.performed_by?.name ?? "—"} · verified by {first.verified_by?.name ?? "—"}
          {first.self_verified && " "}
          {first.self_verified && <Badge tone="warning">Self-verified</Badge>} · catalog v
          {first.catalog.version_number}
        </p>
      )}
      {acknowledging && alert && (
        <AcknowledgeDialog
          alertId={alert.id}
          onClose={() => setAcknowledging(false)}
          onDone={() => {
            setAcknowledging(false);
            onAcknowledged();
          }}
        />
      )}
    </div>
  );
}

/** LAB-13: the ordering doctor's acknowledgment (recorded with name and time). */
export function AcknowledgeDialog({
  alertId,
  onClose,
  onDone,
}: {
  alertId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [note, setNote] = useState("");
  const run = useMutation({
    mutationFn: () => {
      const text = note.trim();
      return acknowledgeCritical(alertId, text ? { action_taken: text, note: text } : {});
    },
    onSuccess: () => {
      toast.success("Critical result acknowledged");
      onDone();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      title="Acknowledge critical result"
      subtitle="Your acknowledgment is recorded with your name and the time, and stops the escalation. Record the action taken when the escalation settings require it."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Back
          </Button>
          <Button disabled={run.isPending} onClick={() => run.mutate()}>
            Acknowledge
          </Button>
        </>
      }
    >
      <Field label="Action taken / note">
        <textarea
          className={textareaCls}
          rows={3}
          aria-label="Acknowledgment note"
          placeholder="For example: called the ward and reviewed the result"
          value={note}
          onChange={(event) => setNote(event.target.value)}
        />
      </Field>
    </Modal>
  );
}
