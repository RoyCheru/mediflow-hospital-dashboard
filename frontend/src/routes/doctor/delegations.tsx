import { useState } from "react";
import { createFileRoute } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  Badge,
  DetailRow,
  Field,
  Modal,
  PageHeader,
  Panel,
  inputCls,
  textareaCls,
} from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  createDelegation,
  labKeys,
  listDelegationCandidates,
  listDelegations,
  revokeDelegation,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { formatDateTime } from "@/lib/format";
import { delegationStatusTone } from "@/lib/labDelegation";
import { requireRole } from "@/lib/roleGuard";
import type { DoctorDelegation } from "@/types/lab";

export const Route = createFileRoute("/doctor/delegations")({
  beforeLoad: requireRole(["DOCTOR"]),
  head: () => ({ meta: [{ title: "Cover my results — MediFlow" }] }),
  component: DelegationsPage,
});

function DelegationsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const delegations = useQuery({
    queryKey: labKeys.delegations(),
    queryFn: () => listDelegations(),
  });
  const candidates = useQuery({
    queryKey: labKeys.delegationCandidates,
    queryFn: listDelegationCandidates,
  });
  const [delegateId, setDelegateId] = useState("");
  const [startAt, setStartAt] = useState("");
  const [endAt, setEndAt] = useState("");
  const [reason, setReason] = useState("");
  const [labScope, setLabScope] = useState(true);
  const [includeSensitive, setIncludeSensitive] = useState(false);
  const [revoking, setRevoking] = useState<DoctorDelegation | null>(null);
  const [revokeReason, setRevokeReason] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: labKeys.delegations() });
    void queryClient.invalidateQueries({ queryKey: labKeys.covering });
    void queryClient.invalidateQueries({ queryKey: labKeys.all });
  };
  const create = useMutation({
    mutationFn: () => {
      if (!delegateId) throw new Error("Choose the doctor who will cover you");
      if (!startAt || !endAt) throw new Error("Choose the start and end of the coverage");
      if (reason.trim().length < 5) throw new Error("Give a reason of at least 5 characters");
      const start = new Date(startAt);
      const end = new Date(endAt);
      if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
        throw new Error("Enter valid start and end times");
      }
      if (end <= start) throw new Error("The end must be after the start");
      return createDelegation({
        delegate_id: delegateId,
        start_at: start.toISOString(),
        end_at: end.toISOString(),
        reason: reason.trim(),
        lab_results_and_alerts: labScope,
        include_sensitive_results: includeSensitive,
      });
    },
    onSuccess: () => {
      toast.success("Delegation saved; both doctors were notified");
      setDelegateId("");
      setStartAt("");
      setEndAt("");
      setReason("");
      setLabScope(true);
      setIncludeSensitive(false);
      setFormError(null);
      refresh();
    },
    onError: (failure: unknown) => {
      const message = errorMessage(failure);
      setFormError(message);
      toast.error(message);
    },
  });
  const revoke = useMutation({
    mutationFn: () => revokeDelegation(revoking?.id as string, revokeReason.trim()),
    onSuccess: () => {
      toast.success("Delegation revoked");
      setRevoking(null);
      setRevokeReason("");
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });

  const rows = delegations.data?.items ?? [];
  const doctors = (candidates.data?.items ?? []).filter((item) => item.user_id !== user?.id);
  return (
    <div>
      <PageHeader
        title="Cover my results"
        subtitle="Choose a doctor to cover your lab results and critical alerts while you are away. Delegations are time-limited, direct (no onward chaining) and audit-logged."
      />
      <div className="grid gap-6 xl:grid-cols-[420px_minmax(0,1fr)]">
        <Panel title="Delegate coverage">
          <form
            className="space-y-3"
            aria-label="Create delegation"
            onSubmit={(event) => {
              event.preventDefault();
              create.mutate();
            }}
          >
            <Field label="Doctor covering you">
              <select
                className={inputCls}
                value={delegateId}
                onChange={(event) => setDelegateId(event.target.value)}
                aria-label="Delegate doctor"
              >
                <option value="">Choose a doctor</option>
                {doctors.map((doctor) => (
                  <option key={doctor.user_id} value={doctor.user_id}>
                    {doctor.name}
                    {doctor.department ? ` · ${doctor.department}` : ""}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Start">
              <input
                className={inputCls}
                type="datetime-local"
                value={startAt}
                onChange={(event) => setStartAt(event.target.value)}
                aria-label="Delegation start"
              />
            </Field>
            <Field label="End">
              <input
                className={inputCls}
                type="datetime-local"
                value={endAt}
                onChange={(event) => setEndAt(event.target.value)}
                aria-label="Delegation end"
              />
            </Field>
            <Field label="Reason (required)">
              <textarea
                className={textareaCls}
                rows={2}
                value={reason}
                onChange={(event) => setReason(event.target.value)}
                aria-label="Delegation reason"
              />
            </Field>
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={labScope}
                onChange={(event) => setLabScope(event.target.checked)}
              />
              <span>
                <span className="font-medium">Lab results and critical alerts</span>
                <span className="block text-xs text-muted-foreground">
                  The delegate can view, acknowledge, review and share/unshare the released report
                  on your behalf. They cannot manage orders or change clinical work.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-1"
                checked={includeSensitive}
                onChange={(event) => setIncludeSensitive(event.target.checked)}
                disabled={!labScope}
              />
              <span>
                <span className="font-medium">Include sensitive results</span>
                <span className="block text-xs text-muted-foreground">
                  Off by default. Restricted tests remain hidden from the delegate unless you
                  explicitly include them; every delegated sensitive view is audit-logged.
                </span>
              </span>
            </label>
            {formError && (
              <p role="alert" className="text-sm text-destructive">
                {formError}
              </p>
            )}
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? "Saving…" : "Delegate coverage"}
            </Button>
          </form>
        </Panel>

        <Panel title="Delegation history">
          {delegations.isLoading ? (
            <LoadingRows rows={3} />
          ) : delegations.error ? (
            <ErrorBlock error={delegations.error} onRetry={() => void delegations.refetch()} />
          ) : rows.length === 0 ? (
            <EmptyBlock
              title="No delegations yet"
              message="Delegations you give or receive appear here with their full history."
            />
          ) : (
            <ul className="space-y-3" aria-label="Delegation history">
              {rows.map((row) => {
                const canRevoke = row.status !== "revoked" && row.delegate_id !== user?.id;
                return (
                  <li key={row.id} className="rounded-xl border border-border p-3 text-sm">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold">
                        {row.delegator_name ?? "Doctor"} → {row.delegate_name ?? "Doctor"}
                      </span>
                      <Badge tone={delegationStatusTone(row.status)}>{row.status}</Badge>
                      {row.include_sensitive_results && (
                        <Badge tone="warning">Sensitive included</Badge>
                      )}
                      {row.revoked_at && (
                        <span className="text-xs text-muted-foreground">
                          Revoked by {row.revoked_by ?? "—"} · {row.revoke_reason}
                        </span>
                      )}
                    </div>
                    <div className="mt-2 grid gap-2 sm:grid-cols-2">
                      <DetailRow label="Start" value={formatDateTime(row.start_at)} />
                      <DetailRow label="End" value={formatDateTime(row.end_at)} />
                    </div>
                    <p className="mt-2 text-xs text-muted-foreground">Reason: {row.reason}</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      Created by {row.created_by ?? "—"} · {formatDateTime(row.created_at)}
                    </p>
                    {canRevoke && (
                      <div className="mt-2">
                        <Button size="sm" variant="outline" onClick={() => setRevoking(row)}>
                          Revoke
                        </Button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </Panel>
      </div>
      {revoking && (
        <Modal
          open
          onClose={() => setRevoking(null)}
          title="Revoke delegation"
          subtitle="The delegate loses access immediately and pending alerts are reassigned to the ordering doctor."
          footer={
            <>
              <Button variant="outline" onClick={() => setRevoking(null)}>
                Cancel
              </Button>
              <Button
                disabled={revokeReason.trim().length < 5 || revoke.isPending}
                onClick={() => revoke.mutate()}
              >
                Revoke
              </Button>
            </>
          }
        >
          <Field label="Reason (required)">
            <textarea
              className={textareaCls}
              rows={3}
              value={revokeReason}
              onChange={(event) => setRevokeReason(event.target.value)}
              aria-label="Revoke reason"
            />
          </Field>
        </Modal>
      )}
    </div>
  );
}
