import { Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { Badge, Panel } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { labKeys, listCoveringDelegations } from "@/lib/api/lab";
import { formatDateTime } from "@/lib/format";

/** Active delegations under which this doctor is covering another doctor. */
export function CoveringForPanel() {
  const covering = useQuery({
    queryKey: labKeys.covering,
    queryFn: listCoveringDelegations,
    refetchInterval: 60_000,
  });
  const items = covering.data?.items ?? [];
  return (
    <Panel
      title="Covering for"
      action={
        <Link
          to="/doctor/delegations"
          className="text-sm font-semibold text-primary hover:underline"
        >
          Cover my results
        </Link>
      }
    >
      {covering.isLoading ? (
        <LoadingRows rows={2} />
      ) : covering.error ? (
        <ErrorBlock error={covering.error} onRetry={() => void covering.refetch()} />
      ) : items.length === 0 ? (
        <p className="rounded-xl bg-secondary/50 p-3 text-sm text-muted-foreground">
          You are not covering another doctor&apos;s results right now.
        </p>
      ) : (
        <ul className="space-y-2" aria-label="Active covering delegations">
          {items.map((delegation) => (
            <li key={delegation.id} className="rounded-xl bg-secondary/50 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">
                  Covering for {delegation.delegator_name ?? "another doctor"}
                </span>
                <Badge tone="success">Active</Badge>
                {delegation.include_sensitive_results && (
                  <Badge tone="warning">Sensitive included</Badge>
                )}
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                {formatDateTime(delegation.start_at)} – {formatDateTime(delegation.end_at)}
                {" · "}
                {delegation.reason}
              </p>
              <p className="mt-1 text-xs text-muted-foreground">
                You can view, acknowledge and review their lab results and critical alerts while
                this delegation is active. They remain the ordering doctor on reports.
              </p>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
