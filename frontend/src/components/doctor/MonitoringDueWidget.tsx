import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CalendarClock } from "lucide-react";
import { Badge, Panel } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { listMonitoringDue, trendKeys } from "@/lib/api/trends";
import { formatDate } from "@/lib/format";

/** TRD-9: the doctor's own patients with overdue monitoring. Sensitive observations are excluded server-side. */
export function MonitoringDueWidget() {
  const due = useQuery({
    queryKey: trendKeys.due,
    queryFn: listMonitoringDue,
    refetchInterval: 60_000,
  });
  const items = due.data?.items ?? [];
  return (
    <Panel
      title="Monitoring due"
      action={
        items.length > 0 ? <Badge tone="warning">{`${items.length} overdue`}</Badge> : undefined
      }
    >
      {due.isLoading ? (
        <LoadingRows rows={2} />
      ) : due.error ? (
        <ErrorBlock error={due.error} onRetry={() => void due.refetch()} />
      ) : items.length === 0 ? (
        <p className="rounded-xl bg-secondary/50 p-4 text-center text-sm text-muted-foreground">
          No overdue monitoring for your patients.
        </p>
      ) : (
        <ul className="space-y-2" aria-label="Overdue monitoring">
          {items.map((item) => (
            <li key={`${item.patient_id}-${item.measurement_code}`}>
              <Link
                to="/doctor/patients"
                search={{ patient: item.patient_id }}
                className="flex items-center gap-2 rounded-xl bg-secondary/50 p-3 hover:bg-secondary"
              >
                <CalendarClock className="h-4 w-4 text-warning" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold">{item.patient_name}</span>
                  <span className="block text-xs text-muted-foreground">
                    {item.display_name} · due {formatDate(item.next_due)}
                  </span>
                </span>
                <Badge tone="danger">{`${item.days_overdue}d`}</Badge>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
