import { useState } from "react";
import { Link, useNavigate } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, Field, Modal, Panel, inputCls, textareaCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { PriorityBadge } from "@/components/lab/orderUi";
import { AcknowledgeDialog } from "@/components/lab/ReleasedResults";
import { elapsedSince } from "@/lib/elapsed";
import { errorMessage } from "@/lib/api/client";
import {
  bulkVerify,
  downloadOrderReport,
  labKeys,
  listAmendmentReasons,
  listCompleted,
  listAdminClosures,
  listCriticalAlerts,
  listOverdueReview,
  listResultVersions,
  listVerification,
  shareLabReport,
  startAmendment,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { canVerifyResults } from "@/lib/labAccess";
import type { Role } from "@/types/api";
import { formatDateTime } from "@/lib/format";
import {
  alertDeliverySummary,
  deliveryStateLabel,
  deliveryStateTone,
  escalationOutcomeLabel,
  reviewAgeLabel,
} from "@/lib/labDelegation";
import type { CompletedRow, CriticalAlert, ItemFlags, VerificationRow } from "@/types/lab";

/** LAB-12, LAB-13, LAB-18 tabs 3 and 4 and the Critical Alerts view. */

const flagged = (flags: ItemFlags) => Object.values(flags).some(Boolean);

function FlagBadges({ flags }: { flags: ItemFlags }) {
  return (
    <div className="flex flex-wrap gap-1">
      {flags.critical && <Badge tone="danger">Critical</Badge>}
      {flags.delta && <Badge tone="warning">Delta</Badge>}
      {flags.plausibility && <Badge tone="warning">Plausibility override</Badge>}
      {flags.resubmitted && <Badge tone="info">Resubmitted</Badge>}
      {!flags.critical && flags.abnormal && <Badge tone="warning">Abnormal</Badge>}
      {!flagged(flags) && <Badge tone="success">No flags</Badge>}
    </div>
  );
}

export function VerificationTab({ filter }: { filter?: string | undefined }) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const list = useQuery({
    queryKey: labKeys.verification(filter),
    queryFn: () => listVerification(filter),
    refetchInterval: 30_000,
  });
  const [selected, setSelected] = useState<string[]>([]);
  const bulk = useMutation({
    mutationFn: () => bulkVerify(selected),
    onSuccess: (data) => {
      toast.success(`${data.verified.length} result(s) verified and released`);
      setSelected([]);
      void queryClient.invalidateQueries({ queryKey: labKeys.all });
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  if (list.isLoading) return <LoadingRows rows={4} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows: VerificationRow[] = list.data?.items ?? [];
  const verifier = canVerifyResults(user?.role);
  return (
    <Panel>
      {rows.length === 0 ? (
        <EmptyBlock title="Nothing to verify" message="Submitted results appear here." />
      ) : (
        <>
          {verifier && (
            <div className="mb-3 flex items-center gap-2">
              <Button
                size="sm"
                disabled={selected.length === 0 || bulk.isPending}
                onClick={() => bulk.mutate()}
              >
                Verify and release selected ({selected.length})
              </Button>
              <span className="text-xs text-muted-foreground">
                Bulk verify is only for results with no flags at all. You cannot verify results you
                entered.
              </span>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-sm" aria-label="Verification queue">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  {verifier && <th className="p-2" />}
                  <th className="p-2">Test</th>
                  <th className="p-2">Patient</th>
                  <th className="p-2">Specimen</th>
                  <th className="p-2">Flags</th>
                  <th className="p-2">Technician</th>
                  <th className="p-2">Since entry</th>
                  <th className="p-2" />
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.item_id} className="border-t border-border align-top">
                    {verifier && (
                      <td className="p-2">
                        <input
                          type="checkbox"
                          aria-label={`Select ${row.test_name} for ${row.patient_name}`}
                          disabled={flagged(row.flags) || Boolean(row.amendment_id)}
                          title={
                            row.amendment_id
                              ? "Open the amendment to verify it"
                              : flagged(row.flags)
                                ? "Flagged: open it to verify"
                                : undefined
                          }
                          checked={selected.includes(row.item_id)}
                          onChange={(event) =>
                            setSelected((current) =>
                              event.target.checked
                                ? [...current, row.item_id]
                                : current.filter((id) => id !== row.item_id),
                            )
                          }
                        />
                      </td>
                    )}
                    <td className="p-2">
                      <span className="font-medium">{row.test_name}</span>
                      <div className="mt-1 flex flex-wrap gap-1">
                        <PriorityBadge priority={row.priority} />
                        {row.amendment_id && (
                          <Badge tone="warning">{`Amendment v${row.amendment_version ?? "—"}`}</Badge>
                        )}
                      </div>
                    </td>
                    <td className="p-2">
                      {row.patient_name}
                      <div className="text-xs text-muted-foreground">{row.patient_number}</div>
                    </td>
                    <td className="p-2 font-mono text-xs">
                      {row.accession_id}
                      <div className="font-sans text-muted-foreground">{row.specimen_type}</div>
                    </td>
                    <td className="p-2">
                      <FlagBadges flags={row.flags} />
                      {row.flags.critical && !row.communication_recorded && (
                        <span className="mt-1 block text-xs text-destructive">
                          Communication not recorded
                        </span>
                      )}
                    </td>
                    <td className="p-2">{row.technician ?? "—"}</td>
                    <td className="p-2 whitespace-nowrap">{elapsedSince(row.submitted_at)}</td>
                    <td className="p-2">
                      <Link
                        to={
                          row.amendment_id ? "/lab/amendments/$amendmentId" : "/lab/results/$itemId"
                        }
                        params={
                          row.amendment_id
                            ? { amendmentId: row.amendment_id }
                            : { itemId: row.item_id }
                        }
                        className="text-sm font-semibold text-primary underline"
                      >
                        Open
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Panel>
  );
}

export function CompletedTab() {
  const { user } = useAuth();
  const list = useQuery({
    queryKey: labKeys.completed,
    queryFn: listCompleted,
    refetchInterval: 60_000,
  });
  const [amending, setAmending] = useState<CompletedRow | null>(null);
  const [history, setHistory] = useState<CompletedRow | null>(null);
  const [sharing, setSharing] = useState<CompletedRow | null>(null);
  if (list.isLoading) return <LoadingRows rows={4} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows: CompletedRow[] = list.data?.items ?? [];
  return (
    <Panel>
      {rows.length === 0 ? (
        <EmptyBlock title="No released results yet" message="Released tests appear here." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" aria-label="Completed and reports">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="p-2">Test</th>
                <th className="p-2">Patient</th>
                <th className="p-2">Accession</th>
                <th className="p-2">Released</th>
                <th className="p-2">Verified by</th>
                <th className="p-2">Report</th>
                <th className="p-2">Actions</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.item_id} className="border-t border-border align-top">
                  <td className="p-2">
                    <Link
                      to="/lab/results/$itemId"
                      params={{ itemId: row.item_id }}
                      className="font-medium underline"
                    >
                      {row.test_name}
                    </Link>
                    {row.amended && (
                      <div className="mt-1">
                        <Badge tone="warning">Amended</Badge>
                      </div>
                    )}
                    {row.critical && (
                      <div className="mt-1">
                        <Badge tone={row.acknowledged_at ? "muted" : "danger"}>
                          {row.acknowledged_at ? "Critical, acknowledged" : "Critical"}
                        </Badge>
                      </div>
                    )}
                  </td>
                  <td className="p-2">
                    {row.patient_name}
                    <div className="text-xs text-muted-foreground">{row.patient_number}</div>
                  </td>
                  <td className="p-2 font-mono text-xs">{row.accession_id}</td>
                  <td className="p-2 whitespace-nowrap">{formatDateTime(row.released_at)}</td>
                  <td className="p-2">
                    {row.verified_by}
                    {row.self_verified && (
                      <span className="block text-xs text-warning">Self-verified</span>
                    )}
                  </td>
                  <td className="p-2">
                    {row.report ? (
                      <>
                        <span className="font-mono text-xs">{row.report.reference}</span>
                        <span className="block text-xs text-muted-foreground">
                          v{row.report.version_number}
                          {row.report.amended ? " · amended" : ""}
                        </span>
                      </>
                    ) : (
                      <span className="text-xs text-muted-foreground">Generated on download</span>
                    )}
                    {row.share && (
                      <span className="block text-xs text-success">Shared with patient</span>
                    )}
                  </td>
                  <td className="p-2">
                    <div className="flex flex-wrap gap-1">
                      <ReportActions
                        row={row}
                        canDownload={!(user?.role === "ADMIN" && row.report?.has_sensitive)}
                      />
                      {canAmend(user?.role) && (
                        <Button size="sm" variant="outline" onClick={() => setAmending(row)}>
                          Amend
                        </Button>
                      )}
                      <Button size="sm" variant="ghost" onClick={() => setHistory(row)}>
                        History
                      </Button>
                      {(user?.role === "ADMIN" || user?.role === "DOCTOR") &&
                        row.report &&
                        !row.report.has_sensitive && (
                          <Button size="sm" variant="ghost" onClick={() => setSharing(row)}>
                            Share
                          </Button>
                        )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {amending && (
        <AmendmentDialog
          row={amending}
          onClose={() => setAmending(null)}
          onDone={() => {
            setAmending(null);
            void list.refetch();
          }}
        />
      )}
      {history && <VersionHistoryDialog row={history} onClose={() => setHistory(null)} />}
      {sharing && (
        <AdminShareDialog
          row={sharing}
          onClose={() => setSharing(null)}
          onDone={() => {
            setSharing(null);
            void list.refetch();
          }}
        />
      )}
    </Panel>
  );
}

const canAmend = (role: Role | undefined) => role === "SENIOR_LAB_TECHNOLOGIST";

function ReportActions({ row, canDownload }: { row: CompletedRow; canDownload: boolean }) {
  async function download() {
    try {
      const blob = await downloadOrderReport(row.order_id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${row.report?.reference ?? `lab-report-${row.order_reference}`}.pdf`;
      anchor.click();
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (failure) {
      toast.error(errorMessage(failure));
    }
  }
  async function print() {
    try {
      const blob = await downloadOrderReport(row.order_id);
      const url = URL.createObjectURL(blob);
      const win = window.open(url);
      win?.addEventListener("load", () => win.print(), { once: true });
      window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
    } catch (failure) {
      toast.error(errorMessage(failure));
    }
  }
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        onClick={() => void download()}
        disabled={!canDownload}
        title={canDownload ? undefined : "Restricted report: laboratory and ordering doctor only"}
      >
        PDF
      </Button>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => void print()}
        disabled={!canDownload}
        title={canDownload ? undefined : "Restricted report: laboratory and ordering doctor only"}
      >
        Print
      </Button>
    </>
  );
}

function AmendmentDialog({
  row,
  onClose,
  onDone,
}: {
  row: CompletedRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const reasons = useQuery({
    queryKey: labKeys.amendmentReasons,
    queryFn: listAmendmentReasons,
  });
  const [code, setCode] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () => startAmendment(row.item_id, { reason_code: code, reason: reason.trim() }),
    onSuccess: (amendment) => {
      toast.success("Amendment started");
      void queryClient.invalidateQueries({ queryKey: labKeys.all });
      onDone();
      void navigate({
        to: "/lab/amendments/$amendmentId",
        params: { amendmentId: amendment.id },
      });
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const ready = Boolean(code) && reason.trim().length >= 10;
  return (
    <Modal
      open
      onClose={onClose}
      title={`Amend ${row.test_name}`}
      subtitle="The original released version is kept. A different senior technologist must verify the amendment."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Back
          </Button>
          <Button disabled={!ready || run.isPending} onClick={() => run.mutate()}>
            {run.isPending ? "Starting…" : "Start amendment"}
          </Button>
        </>
      }
    >
      <Field label="Reason code">
        <select
          className={inputCls}
          value={code}
          onChange={(event) => setCode(event.target.value)}
          aria-label="Amendment reason code"
        >
          <option value="">Choose…</option>
          {reasons.data?.items.map((item) => (
            <option key={item.code} value={item.code}>
              {item.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Reason (required)">
        <textarea
          className={textareaCls}
          rows={3}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          aria-label="Amendment reason"
        />
      </Field>
      <p className="mt-1 text-xs text-muted-foreground">At least 10 characters.</p>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}

function VersionHistoryDialog({ row, onClose }: { row: CompletedRow; onClose: () => void }) {
  const versions = useQuery({
    queryKey: labKeys.resultVersions(row.item_id),
    queryFn: () => listResultVersions(row.item_id),
  });
  return (
    <Modal open wide onClose={onClose} title={`Version history — ${row.test_name}`}>
      {versions.isLoading ? (
        <LoadingRows rows={3} />
      ) : versions.error ? (
        <ErrorBlock error={versions.error} onRetry={() => void versions.refetch()} />
      ) : (
        <div className="space-y-3">
          {versions.data?.items.map((version) => (
            <div key={version.version_number} className="rounded-xl border border-border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={version.version_number > 1 ? "warning" : "success"}>
                  {`Version ${version.version_number}`}
                </Badge>
                <span className="text-xs text-muted-foreground">
                  Released {formatDateTime(version.released_at)} · verified by{" "}
                  {version.verified_by ?? "—"}
                  {version.self_verified ? " · self-verified" : ""}
                </span>
              </div>
              {version.amendment && (
                <p className="mt-1 text-xs">
                  Amendment: {version.amendment.reason_label} — {version.amendment.reason}
                </p>
              )}
              <ul className="mt-2 space-y-0.5 text-xs">
                {version.results.map((result) => (
                  <li key={result.parameter.code}>
                    {result.parameter.name}: {result.display_value ?? "—"} {result.unit ?? ""}{" "}
                    <span className="text-muted-foreground">({result.flag})</span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Modal>
  );
}

function AdminShareDialog({
  row,
  onClose,
  onDone,
}: {
  row: CompletedRow;
  onClose: () => void;
  onDone: () => void;
}) {
  const [reason, setReason] = useState("");
  const [comment, setComment] = useState("");
  const [criticalConfirmed, setCriticalConfirmed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () =>
      shareLabReport(row.order_id, {
        comment: comment.trim() || null,
        reason: reason.trim(),
        critical_contact_confirmed: criticalConfirmed,
      }),
    onSuccess: () => {
      toast.success("Report shared with the patient");
      onDone();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const ready = reason.trim().length >= 10 && (!row.critical || criticalConfirmed);
  return (
    <Modal
      open
      onClose={onClose}
      title={`Share ${row.test_name} on the doctor's behalf`}
      subtitle="Admin sharing is audited. Restricted reports must be shared by the ordering doctor."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Back
          </Button>
          <Button disabled={!ready || run.isPending} onClick={() => run.mutate()}>
            Share with patient
          </Button>
        </>
      }
    >
      <Field label="Reason (required)">
        <textarea
          className={textareaCls}
          rows={2}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </Field>
      <Field label="Comment for the patient (optional)">
        <textarea
          className={textareaCls}
          rows={2}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
        />
      </Field>
      {row.critical && (
        <label className="mt-3 flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={criticalConfirmed}
            onChange={(event) => setCriticalConfirmed(event.target.checked)}
          />
          I have contacted the patient about the critical result
        </label>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}

export function CriticalAlertsView() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState<"open" | "not_reached" | "admin_closures">("open");
  const [acknowledging, setAcknowledging] = useState<string | null>(null);
  const canReviewClosures = user?.role === "ADMIN" || user?.role === "LAB_MANAGER";
  const list = useQuery({
    queryKey: [...labKeys.criticalAlerts, filter],
    queryFn: () =>
      filter === "admin_closures"
        ? listAdminClosures()
        : listCriticalAlerts(filter === "not_reached" ? { filter: "not_reached" } : undefined),
    refetchInterval: 30_000,
  });
  if (list.isLoading) return <LoadingRows rows={3} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows: CriticalAlert[] = list.data?.items ?? [];
  const title =
    filter === "admin_closures"
      ? "Admin closures on the doctor's behalf"
      : filter === "not_reached"
        ? "Critical alerts not reached"
        : "Critical alerts awaiting acknowledgment";
  return (
    <Panel
      title={title}
      action={
        <div className="flex flex-wrap gap-1" role="group" aria-label="Critical alert filters">
          <Button
            size="sm"
            variant={filter === "open" ? "default" : "outline"}
            onClick={() => setFilter("open")}
          >
            Open
          </Button>
          <Button
            size="sm"
            variant={filter === "not_reached" ? "default" : "outline"}
            onClick={() => setFilter("not_reached")}
          >
            Not reached
          </Button>
          {canReviewClosures && (
            <Button
              size="sm"
              variant={filter === "admin_closures" ? "default" : "outline"}
              onClick={() => setFilter("admin_closures")}
            >
              Admin closures
            </Button>
          )}
        </div>
      }
    >
      {rows.length === 0 ? (
        <EmptyBlock
          title={
            filter === "admin_closures"
              ? "No admin closures"
              : filter === "not_reached"
                ? "No unreached alerts"
                : "No open critical alerts"
          }
          message={
            filter === "admin_closures"
              ? "Critical alerts closed by an administrator on the doctor's behalf appear here for review."
              : "Critical results awaiting acknowledgment appear here with their escalation state."
          }
        />
      ) : (
        <ul className="space-y-2" aria-label="Critical alerts">
          {rows.map((row) => {
            const canAcknowledge =
              filter !== "admin_closures" &&
              !row.acknowledged_at &&
              (user?.role === "DOCTOR" || user?.role === "ADMIN");
            return (
              <li key={row.id} className="rounded-xl border border-destructive/40 p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone="danger">Critical</Badge>
                  <span className="font-semibold">{row.patient_name}</span>
                  <span className="text-xs text-muted-foreground">
                    {row.patient_number} · {row.test_name} · order {row.order_reference} ·{" "}
                    {row.ordering_doctor ?? "no doctor"}
                  </span>
                  {row.is_covering && row.covering_for && (
                    <Badge tone="info">{`Covering for ${row.covering_for}`}</Badge>
                  )}
                  {row.delivery_state === "not_reached" && <Badge tone="danger">Not reached</Badge>}
                  {row.acknowledged_on_behalf && row.acknowledged_by_id && (
                    <Badge tone="warning">Recorded on behalf</Badge>
                  )}
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                  <span className="rounded-lg bg-secondary/60 px-2 py-1 font-medium">
                    Level {row.current_level}
                  </span>
                  {row.current_recipient && (
                    <span className="rounded-lg bg-secondary/60 px-2 py-1">
                      Recipient: {row.current_recipient}
                    </span>
                  )}
                  <Badge tone={deliveryStateTone(row.delivery_state)}>
                    {deliveryStateLabel(row.delivery_state)}
                  </Badge>
                  <span className="text-muted-foreground">
                    Released {elapsedSince(row.released_at)} ago
                    {row.last_notified_at
                      ? ` · last notified ${formatDateTime(row.last_notified_at)}`
                      : ""}
                  </span>
                  {row.escalated_at && (
                    <span className="font-semibold text-destructive">
                      Escalated {formatDateTime(row.escalated_at)}
                    </span>
                  )}
                </div>
                {row.acknowledged_at && (
                  <p className="mt-2 text-xs text-muted-foreground">
                    Acknowledged {formatDateTime(row.acknowledged_at)} by{" "}
                    {row.acknowledged_by ?? "—"}
                    {row.acknowledged_on_behalf_of_name
                      ? ` on behalf of ${row.acknowledged_on_behalf_of_name}`
                      : ""}
                    {row.action_taken ? ` · Action: ${row.action_taken}` : ""}
                    {row.acknowledgment_note && row.acknowledgment_note !== row.action_taken
                      ? ` · Note: ${row.acknowledgment_note}`
                      : ""}
                  </p>
                )}
                {row.previous_alert_id && row.previous_alert_id !== row.id && (
                  <p className="mt-1 text-xs text-muted-foreground">
                    This alert is linked to a previous critical alert for an amended result.
                  </p>
                )}
                {row.escalation_history.length > 0 && (
                  <details className="mt-2 text-xs">
                    <summary className="cursor-pointer font-medium">
                      Escalation history ({row.escalation_history.length})
                    </summary>
                    <ul className="mt-1 space-y-1 text-muted-foreground">
                      {row.escalation_history.map((entry) => (
                        <li key={entry.id}>
                          Level {entry.level} ·{" "}
                          {entry.recipient_name ?? entry.recipient_rule ?? "—"} ·{" "}
                          {entry.channels.join(", ") || "—"} · {escalationOutcomeLabel(entry.outcome)}
                          {entry.error ? ` (${entry.error})` : ""} ·{" "}
                          {formatDateTime(entry.notified_at)}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span className="text-[11px] text-muted-foreground">
                    {alertDeliverySummary(row)}
                  </span>
                  <Link
                    to="/lab/results/$itemId"
                    params={{ itemId: row.item_id }}
                    className="text-sm font-semibold text-primary underline"
                  >
                    Open
                  </Link>
                  {canAcknowledge && (
                    <Button size="sm" onClick={() => setAcknowledging(row.id)}>
                      Acknowledge
                    </Button>
                  )}
                  {user?.role === "ADMIN" && filter === "open" && (
                    <Button size="sm" variant="outline" onClick={() => setAcknowledging(row.id)}>
                      Close on doctor&apos;s behalf
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {acknowledging && (
        <AcknowledgeDialog
          alertId={acknowledging}
          onClose={() => setAcknowledging(null)}
          onDone={() => {
            setAcknowledging(null);
            void queryClient.invalidateQueries({ queryKey: labKeys.all });
          }}
        />
      )}
    </Panel>
  );
}

export function OverdueReviewView() {
  const list = useQuery({
    queryKey: labKeys.overdueReview,
    queryFn: listOverdueReview,
    refetchInterval: 60_000,
  });
  if (list.isLoading) return <LoadingRows rows={3} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows = list.data?.items ?? [];
  const threshold = list.data?.overdue_threshold_minutes ?? null;
  return (
    <Panel title="Overdue unreviewed ordinary results">
      {threshold == null ? (
        <EmptyBlock
          title="No overdue threshold configured"
          message="Set an unreviewed-overdue threshold in Lab settings to list ordinary results awaiting clinician review past it."
        />
      ) : rows.length === 0 ? (
        <EmptyBlock
          title="No overdue unreviewed results"
          message={`No released ordinary result has waited over ${threshold} minutes without review.`}
        />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" aria-label="Overdue unreviewed results">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="p-2">Patient</th>
                <th className="p-2">Order</th>
                <th className="p-2">Tests</th>
                <th className="p-2">Ordering doctor</th>
                <th className="p-2">Released</th>
                <th className="p-2">Waiting</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.order_id} className="border-t border-border align-top">
                  <td className="p-2">
                    <span className="font-medium">{row.patient_name}</span>
                    <span className="block text-xs text-muted-foreground">
                      {row.patient_number}
                    </span>
                  </td>
                  <td className="p-2 font-mono text-xs">{row.order_reference}</td>
                  <td className="p-2">{row.tests.join(", ")}</td>
                  <td className="p-2">{row.ordering_doctor ?? "—"}</td>
                  <td className="p-2 whitespace-nowrap">{formatDateTime(row.released_at)}</td>
                  <td className="p-2 whitespace-nowrap">
                    {reviewAgeLabel(row.age_minutes)}
                    <span className="block text-xs text-muted-foreground">
                      threshold {row.overdue_threshold_minutes ?? threshold} min
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
