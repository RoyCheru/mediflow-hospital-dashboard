import { useState } from "react";
import { Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, Panel } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { PriorityBadge } from "@/components/lab/orderUi";
import { elapsedSince } from "@/lib/elapsed";
import { errorMessage } from "@/lib/api/client";
import {
  bulkVerify,
  labKeys,
  listCompleted,
  listCriticalAlerts,
  listVerification,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { canVerifyResults } from "@/lib/labAccess";
import { formatDateTime } from "@/lib/format";
import type { ItemFlags, VerificationRow } from "@/types/lab";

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
                          disabled={flagged(row.flags)}
                          title={flagged(row.flags) ? "Flagged: open it to verify" : undefined}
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
                      <div className="mt-1">
                        <PriorityBadge priority={row.priority} />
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
                        to="/lab/results/$itemId"
                        params={{ itemId: row.item_id }}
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
  const list = useQuery({
    queryKey: labKeys.completed,
    queryFn: listCompleted,
    refetchInterval: 60_000,
  });
  if (list.isLoading) return <LoadingRows rows={4} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows = list.data?.items ?? [];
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
                    <div className="flex gap-1">
                      <Button size="sm" variant="outline" disabled title="Coming in the next phase">
                        PDF
                      </Button>
                      <Button size="sm" variant="ghost" disabled title="Coming in the next phase">
                        Print
                      </Button>
                    </div>
                    <span className="text-[11px] text-muted-foreground">
                      Coming in the next phase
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

export function CriticalAlertsView() {
  const list = useQuery({
    queryKey: labKeys.criticalAlerts,
    queryFn: listCriticalAlerts,
    refetchInterval: 30_000,
  });
  if (list.isLoading) return <LoadingRows rows={3} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows = list.data?.items ?? [];
  return (
    <Panel title="Critical alerts awaiting the doctor's acknowledgment">
      {rows.length === 0 ? (
        <EmptyBlock
          title="No open critical alerts"
          message="Every critical result is acknowledged."
        />
      ) : (
        <ul className="space-y-2" aria-label="Critical alerts">
          {rows.map((row) => (
            <li
              key={row.id}
              className="flex flex-wrap items-center gap-2 rounded-xl border border-destructive/40 p-3 text-sm"
            >
              <Badge tone="danger">Critical</Badge>
              <span className="font-semibold">{row.patient_name}</span>
              <span className="text-xs text-muted-foreground">
                {row.patient_number} · {row.test_name} · order {row.order_reference} ·{" "}
                {row.ordering_doctor ?? "no doctor"}
              </span>
              <span className="ml-auto text-xs">
                Released {elapsedSince(row.released_at)} ago
                {row.escalated_at && (
                  <span className="ml-2 font-semibold text-destructive">
                    Escalated {formatDateTime(row.escalated_at)}
                  </span>
                )}
              </span>
              <Link
                to="/lab/results/$itemId"
                params={{ itemId: row.item_id }}
                className="text-sm font-semibold text-primary underline"
              >
                Open
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
