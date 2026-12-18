import { useState } from "react";
import { Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, Field, Modal, Panel, textareaCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { labKeys, listAwaitingReview, reviewLabOrder } from "@/lib/api/lab";
import { formatDateTime } from "@/lib/format";
import { reviewAgeLabel } from "@/lib/labDelegation";
import type { UnreviewedResult } from "@/types/lab";

function flagText(flags: UnreviewedResult["flags"]): string {
  const bits: string[] = [];
  if (flags.critical) bits.push(`${flags.critical} critical`);
  if (flags.abnormal) bits.push(`${flags.abnormal} abnormal`);
  if (flags.normal) bits.push(`${flags.normal} normal`);
  return bits.length ? bits.join(" · ") : "No flags";
}

/** Ordinary released results still awaiting clinician review (does not gate care). */
export function AwaitingReviewWidget({ full = false }: { full?: boolean }) {
  const queryClient = useQueryClient();
  const list = useQuery({
    queryKey: labKeys.awaitingReview,
    queryFn: listAwaitingReview,
    refetchInterval: 60_000,
  });
  const [reviewing, setReviewing] = useState<UnreviewedResult | null>(null);
  const [note, setNote] = useState("");
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: labKeys.awaitingReview });
    void queryClient.invalidateQueries({ queryKey: labKeys.overdueReview });
    void queryClient.invalidateQueries({ queryKey: labKeys.all });
  };
  const review = useMutation({
    mutationFn: () => reviewLabOrder(reviewing?.order_id as string, note.trim() || undefined),
    onSuccess: () => {
      toast.success("Result marked reviewed");
      setReviewing(null);
      setNote("");
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const rows = list.data?.items ?? [];
  const oldest = rows.reduce((max, row) => Math.max(max, row.age_minutes), 0);
  const threshold = list.data?.overdue_threshold_minutes ?? null;
  return (
    <Panel
      title="Results awaiting review"
      action={
        rows.length > 0 ? (
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="warning">{`${rows.length} awaiting`}</Badge>
            {oldest > 0 && (
              <span className="text-xs text-muted-foreground">Oldest {reviewAgeLabel(oldest)}</span>
            )}
          </div>
        ) : !full ? (
          <Link
            to="/doctor/awaiting-review"
            className="text-sm font-semibold text-primary hover:underline"
          >
            View all
          </Link>
        ) : undefined
      }
    >
      {list.isLoading ? (
        <LoadingRows rows={2} />
      ) : list.error ? (
        <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyBlock
          title="Nothing awaiting review"
          message="Released ordinary results appear here until you mark them reviewed."
        />
      ) : (
        <>
          {threshold != null && (
            <p className="mb-2 text-xs text-muted-foreground">
              Results older than {threshold} minutes are flagged overdue for the lab manager and
              admin.
            </p>
          )}
          <ul className="space-y-2" aria-label="Results awaiting review">
            {rows.map((row) => (
              <li
                key={row.order_id}
                className="rounded-xl border border-border bg-secondary/30 p-3 text-sm"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-semibold">{row.patient_name}</span>
                  <span className="text-xs text-muted-foreground">
                    {row.patient_number} · order {row.order_reference}
                  </span>
                  {row.is_covering && (
                    <Badge tone="info">{`Covering for ${row.covering_for}`}</Badge>
                  )}
                  {row.overdue && <Badge tone="danger">Overdue</Badge>}
                  {row.sensitive_locked && <Badge tone="warning">Restricted locked</Badge>}
                  <Badge tone="warning">{reviewAgeLabel(row.age_minutes)}</Badge>
                </div>
                <p className="mt-1 text-xs text-muted-foreground">
                  Owner: {row.ordering_doctor ?? "—"} · Released {formatDateTime(row.released_at)}
                </p>
                <p className="mt-1 text-xs">{row.tests.join(", ")}</p>
                <p className="mt-1 text-xs text-muted-foreground">{flagText(row.flags)}</p>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <Button size="sm" variant="outline" onClick={() => setReviewing(row)}>
                    Mark reviewed
                  </Button>
                  <Link
                    to="/doctor/consultations/$visitId"
                    params={{ visitId: row.visit_id }}
                    hash={`lab-order-${row.order_id}`}
                    className="text-xs font-semibold text-primary underline"
                  >
                    Open results
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
      {reviewing && (
        <Modal
          open
          onClose={() => setReviewing(null)}
          title={`Mark result reviewed: ${reviewing.patient_name}`}
          subtitle="Reviewing is recorded on the order and does not change or gate release, trends or billing."
          footer={
            <>
              <Button variant="outline" onClick={() => setReviewing(null)}>
                Cancel
              </Button>
              <Button disabled={review.isPending} onClick={() => review.mutate()}>
                Mark reviewed
              </Button>
            </>
          }
        >
          <Field label="Review note (optional)">
            <textarea
              className={textareaCls}
              rows={3}
              value={note}
              onChange={(event) => setNote(event.target.value)}
              aria-label="Review note"
            />
          </Field>
        </Modal>
      )}
    </Panel>
  );
}
