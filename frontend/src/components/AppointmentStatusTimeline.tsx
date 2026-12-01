import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { appointmentRuleKeys, getStatusHistory } from "@/lib/api/appointmentRules";
import { formatDateTime, titleize } from "@/lib/format";

/** Who (or the system) changed the status, from what, to what, why and when. */
export function AppointmentStatusTimeline({ appointmentId }: { appointmentId: string }) {
  const history = useQuery({
    queryKey: appointmentRuleKeys.history(appointmentId),
    queryFn: () => getStatusHistory(appointmentId),
    staleTime: 10_000,
  });
  const items = history.data?.items ?? [];

  return (
    <section aria-label="Status timeline" className="mt-4">
      <h3 className="mb-2 text-sm font-semibold">Status timeline</h3>
      {history.isLoading ? (
        <LoadingRows rows={2} />
      ) : history.error ? (
        <ErrorBlock error={history.error} onRetry={() => void history.refetch()} />
      ) : items.length === 0 ? (
        <p className="text-sm text-muted-foreground">No status changes recorded yet.</p>
      ) : (
        <ol className="space-y-2">
          {items.map((item) => (
            <li key={item.id} className="rounded-xl bg-secondary/50 p-3 text-sm">
              <div className="flex flex-wrap items-center gap-1.5">
                {item.from_status && <Badge>{titleize(item.from_status)}</Badge>}
                <span aria-hidden>→</span>
                <Badge>{titleize(item.to_status)}</Badge>
                <span className="ml-auto text-xs text-muted-foreground">
                  {formatDateTime(item.created_at)}
                </span>
              </div>
              <p className="mt-1 text-xs text-muted-foreground">
                {item.actor_type === "system"
                  ? "System (automatic no-show)"
                  : `${item.actor_name ?? "Staff"}${item.actor_role ? ` · ${titleize(item.actor_role)}` : ""}`}
              </p>
              {item.reason && <p className="mt-1 text-xs">Reason: {item.reason}</p>}
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
