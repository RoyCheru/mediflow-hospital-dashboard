import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Field, Modal, inputCls, textareaCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { overrideNoShow } from "@/lib/api/appointmentRules";
import { errorMessage } from "@/lib/api/client";
import { OVERRIDE_REASON_MIN, invalidateAppointmentViews } from "@/lib/noShowOverride";
import type { NoShowOverrideTarget } from "@/types/api";

type Target = {
  id: string;
  patientName: string | null;
  /** Slot (or arrival) instant, to mirror the server's same-day rule. */
  when: string | null;
};

const TARGET_LABELS: Record<NoShowOverrideTarget, string> = {
  CHECKED_IN: "Check in (the patient has arrived)",
  SCHEDULED: "Restore to scheduled",
};

export function OverrideNoShowDialog({
  target,
  targets,
  onClose,
}: {
  target: Target | null;
  targets: NoShowOverrideTarget[];
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [choice, setChoice] = useState<NoShowOverrideTarget | "">("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const selected = choice || targets[0] || "";

  const close = () => {
    setChoice("");
    setReason("");
    setError(null);
    onClose();
  };

  const mutation = useMutation({
    mutationFn: () => {
      if (!target || !selected) throw new Error("Nothing to override");
      return overrideNoShow(target.id, { target_status: selected, reason: reason.trim() });
    },
    onSuccess: (appointment) => {
      toast.success(
        appointment.status === "CHECKED_IN"
          ? `${appointment.patient_name ?? "Patient"} checked in after a no-show`
          : `${appointment.patient_name ?? "Appointment"} restored to scheduled`,
      );
      invalidateAppointmentViews(queryClient);
      close();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });

  const submit = () => {
    if (reason.trim().length < OVERRIDE_REASON_MIN) {
      setError(`Give a reason of at least ${OVERRIDE_REASON_MIN} characters.`);
      return;
    }
    setError(null);
    mutation.mutate();
  };

  return (
    <Modal
      open={Boolean(target)}
      onClose={close}
      title="Override no-show"
      subtitle={target?.patientName ?? undefined}
      footer={
        <>
          <Button variant="outline" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" form="override-no-show" disabled={mutation.isPending || !selected}>
            {mutation.isPending ? "Saving…" : "Override"}
          </Button>
        </>
      }
    >
      <form
        id="override-no-show"
        aria-label="Override no-show"
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Field label="Change to">
          <select
            className={inputCls}
            value={selected}
            onChange={(event) => setChoice(event.target.value as NoShowOverrideTarget)}
          >
            {targets.map((value) => (
              <option key={value} value={value}>
                {TARGET_LABELS[value]}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Reason (required)">
          <textarea
            className={textareaCls}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="For example: arrived late after a traffic delay"
          />
        </Field>
        <p className="text-xs text-muted-foreground">
          The change, your name and the reason are kept in the audit log and the appointment's
          status timeline.
        </p>
        {error && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {error}
          </p>
        )}
      </form>
    </Modal>
  );
}
