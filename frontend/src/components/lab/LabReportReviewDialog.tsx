import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Download, FileText, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import { Badge, DetailRow, Field, Modal, inputCls, textareaCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  downloadOrderReport,
  labKeys,
  resendLabReportNotice,
  shareLabReport,
  unshareLabReport,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { formatDateTime } from "@/lib/format";
import type { LabOrder } from "@/types/lab";

const CRITICAL = new Set(["critical_low", "critical_high"]);
const RELEASED = new Set(["released", "amended"]);

/** LAB-15/16/17: review a released order, download its PDF and share it explicitly. */
export function LabReportReviewDialog({
  order,
  onClose,
  onChanged,
}: {
  order: LabOrder;
  onClose: () => void;
  onChanged: () => void;
}) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [comment, setComment] = useState(order.share?.comment ?? "");
  const [reason, setReason] = useState("");
  const [unshareReason, setUnshareReason] = useState("");
  const [criticalConfirmed, setCriticalConfirmed] = useState(false);
  const [sensitiveConfirmed, setSensitiveConfirmed] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const released = order.items.filter((item) => RELEASED.has(item.result_state));
  const sensitive = released.filter((item) => item.is_sensitive);
  const critical = released.some((item) =>
    item.results.some((result) => CRITICAL.has(result.flag)),
  );
  const isAdmin = user?.role === "ADMIN";
  const blockedSensitive = isAdmin && sensitive.length > 0;
  const shared = Boolean(order.share);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: labKeys.all });
    onChanged();
  };
  const share = useMutation({
    mutationFn: () =>
      shareLabReport(order.id, {
        comment: comment.trim() || null,
        sensitive_item_ids: sensitiveConfirmed ? sensitive.map((item) => item.id) : [],
        critical_contact_confirmed: criticalConfirmed,
        ...(isAdmin ? { reason: reason.trim() } : {}),
      }),
    onSuccess: () => {
      toast.success("Report shared with the patient");
      setConfirming(false);
      refresh();
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const unshare = useMutation({
    mutationFn: () => unshareLabReport(order.id, unshareReason.trim()),
    onSuccess: () => {
      toast.success("Patient access withdrawn");
      setUnshareReason("");
      refresh();
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const resend = useMutation({
    mutationFn: () => resendLabReportNotice(order.id),
    onSuccess: () => toast.success("Report-ready notice queued"),
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  async function download() {
    try {
      const blob = await downloadOrderReport(order.id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${order.report?.reference ?? `lab-report-${order.reference}`}.pdf`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (failure) {
      toast.error(errorMessage(failure));
    }
  }
  const ready =
    !blockedSensitive &&
    (!critical || criticalConfirmed) &&
    (!isAdmin || reason.trim().length >= 10) &&
    (sensitive.length === 0 || sensitiveConfirmed);

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={`Review lab order ${order.reference}`}
      subtitle={`${order.patient_name ?? "Patient"} · ${order.ordering_doctor ?? "ordering doctor"}${
        order.covering_for ? ` · covering for ${order.covering_for}` : ""
      }`}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button variant="outline" onClick={() => void download()}>
            <Download /> PDF
          </Button>
          {!shared && (
            <Button disabled={!ready} onClick={() => setConfirming(true)}>
              Share with patient
            </Button>
          )}
        </>
      }
    >
      <div className="grid gap-2 sm:grid-cols-3">
        <DetailRow label="Report" value={order.report?.reference ?? "Generate on download"} />
        <DetailRow
          label="Version"
          value={order.report ? String(order.report.version_number) : "—"}
        />
        <DetailRow
          label="Status"
          value={
            order.report ? (
              <Badge tone={order.report.amended ? "warning" : "success"}>
                {order.report.amended ? "Amended" : "Original"}
              </Badge>
            ) : (
              <Badge tone="muted">Not generated</Badge>
            )
          }
        />
      </div>
      <ul className="mt-3 space-y-1 text-sm" aria-label="Released tests for review">
        {released.map((item) => (
          <li
            key={item.id}
            className="flex flex-wrap items-center gap-2 rounded-lg bg-secondary/40 p-2"
          >
            <span className="flex-1">
              {item.name}
              {item.is_sensitive && <Badge tone="warning">Restricted test</Badge>}
            </span>
            <span className="text-xs text-muted-foreground">
              {item.results.length} result{item.results.length === 1 ? "" : "s"}
            </span>
          </li>
        ))}
      </ul>
      {critical && (
        <div
          role="note"
          className="mt-3 rounded-xl border border-destructive/40 bg-destructive/10 p-3 text-sm"
        >
          <p className="flex items-center gap-2 font-semibold text-destructive">
            <AlertTriangle className="h-4 w-4" /> Critical result
          </p>
          <p className="mt-1">
            Confirm that you have contacted the patient about this critical result before sharing.
          </p>
          <label className="mt-2 flex items-center gap-2">
            <input
              type="checkbox"
              checked={criticalConfirmed}
              onChange={(event) => setCriticalConfirmed(event.target.checked)}
            />
            I have contacted the patient
          </label>
        </div>
      )}
      {blockedSensitive && (
        <p className="mt-3 rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm">
          <ShieldAlert className="mr-1 inline h-4 w-4" />
          This report contains a restricted test. Only the ordering doctor can share it.
        </p>
      )}
      {sensitive.length > 0 && !isAdmin && (
        <div className="mt-3 rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm">
          <p className="font-semibold">Restricted tests in this report</p>
          <ul className="mt-1 list-disc pl-5">
            {sensitive.map((item) => (
              <li key={item.id}>{item.name}</li>
            ))}
          </ul>
          <label className="mt-2 flex items-center gap-2">
            <input
              type="checkbox"
              checked={sensitiveConfirmed}
              onChange={(event) => setSensitiveConfirmed(event.target.checked)}
            />
            I confirm these restricted tests may be shared with this patient
          </label>
        </div>
      )}
      {isAdmin && (
        <Field label="Reason for sharing on the doctor's behalf (required)">
          <textarea
            className={textareaCls}
            rows={2}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
          />
        </Field>
      )}
      <Field label="Comment for the patient (optional)">
        <textarea
          className={textareaCls}
          rows={3}
          maxLength={1000}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
        />
      </Field>
      {shared && (
        <div className="mt-4 rounded-xl bg-secondary/40 p-3 text-sm">
          <p className="font-semibold">
            Shared with the patient {formatDateTime(order.share?.shared_at)}
          </p>
          <p className="text-xs text-muted-foreground">
            Shared by {order.share?.shared_by ?? "—"}
            {order.share?.on_behalf ? " on the doctor's behalf" : ""}
            {order.share?.auto_amendment ? " · amended report notice" : ""}
          </p>
          {order.share?.comment && <p className="mt-1">Comment: {order.share.comment}</p>}
          <div className="mt-2 flex flex-wrap items-end gap-2">
            <Field label="Withdraw access — reason">
              <input
                className={inputCls}
                value={unshareReason}
                onChange={(event) => setUnshareReason(event.target.value)}
              />
            </Field>
            <Button
              variant="outline"
              disabled={unshareReason.trim().length < 10 || unshare.isPending}
              onClick={() => unshare.mutate()}
            >
              Unshare
            </Button>
            <Button variant="outline" disabled={resend.isPending} onClick={() => resend.mutate()}>
              <FileText /> Resend notice
            </Button>
          </div>
        </div>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
      {confirming && (
        <Modal
          open
          onClose={() => setConfirming(false)}
          title="Confirm sharing with the patient"
          subtitle="This makes the report available in the patient portal and may send a report-ready notice."
          footer={
            <>
              <Button variant="outline" onClick={() => setConfirming(false)}>
                Back
              </Button>
              <Button disabled={share.isPending} onClick={() => share.mutate()}>
                {share.isPending ? "Sharing…" : "Confirm and share"}
              </Button>
            </>
          }
        >
          <p className="text-sm">
            The patient will see the report with your comment. Restricted tests and critical results
            require the confirmations you made on the previous step.
          </p>
        </Modal>
      )}
    </Modal>
  );
}
