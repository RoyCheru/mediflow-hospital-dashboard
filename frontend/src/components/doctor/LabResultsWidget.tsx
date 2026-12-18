import { useEffect, useRef } from "react";
import { Link } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Badge, Panel } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { labKeys, listRecentLabResults } from "@/lib/api/lab";
import { listMyNotifications, notificationKeys } from "@/lib/api/notifications";
import { formatDateTime } from "@/lib/format";
import {
  LAB_RESULTS_POLL_MS,
  flagSummaryText,
  latestLabResultNotification,
} from "@/lib/labResultsFeed";

/**
 * Doctor dashboard: released lab results of the doctor's own orders (the same
 * source as the consultation page), newest first. Never unreleased values.
 *
 * Kept fresh without a realtime stack: it polls while the window has focus, and
 * refetches as soon as the top bar's notification poll brings a lab-result
 * notification (it reads that cache; it does not fetch notifications itself).
 */
export function LabResultsWidget() {
  const queryClient = useQueryClient();
  const results = useQuery({
    queryKey: labKeys.recentResults,
    queryFn: listRecentLabResults,
    refetchInterval: () => (document.hasFocus() ? LAB_RESULTS_POLL_MS : false),
    refetchIntervalInBackground: false,
    staleTime: 10_000,
  });
  const notifications = useQuery({
    queryKey: notificationKeys.mine({ page_size: 8 }),
    queryFn: () => listMyNotifications({ page_size: 8 }),
    enabled: false,
  });
  const latest = latestLabResultNotification(notifications.data?.items);
  const seen = useRef(latest);
  useEffect(() => {
    if (latest && latest !== seen.current) {
      void queryClient.invalidateQueries({ queryKey: labKeys.recentResults });
    }
    seen.current = latest;
  }, [latest, queryClient]);

  const items = results.data?.items ?? [];
  const unacknowledged = items.filter((item) => item.unacknowledged_critical).length;
  return (
    <Panel
      title="Lab results"
      action={
        unacknowledged > 0 ? (
          <Badge tone="danger">{`${unacknowledged} critical to acknowledge`}</Badge>
        ) : undefined
      }
    >
      {results.isLoading ? (
        <LoadingRows rows={2} />
      ) : results.error ? (
        <ErrorBlock error={results.error} onRetry={() => void results.refetch()} />
      ) : items.length === 0 ? (
        <p className="rounded-xl bg-secondary/50 p-4 text-center text-sm text-muted-foreground">
          No released lab results yet.
        </p>
      ) : (
        <ul className="space-y-2" aria-label="Released lab results">
          {items.map((item) => (
            <li key={item.order_id}>
              <Link
                to="/doctor/consultations/$visitId"
                params={{ visitId: item.visit_id }}
                hash={`lab-order-${item.order_id}`}
                aria-label={`Lab results for ${item.patient_name}, order ${item.order_reference}`}
                className="block rounded-xl bg-secondary/50 p-3 hover:bg-secondary"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-semibold">{item.patient_name}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {item.tests.join(", ")}
                    </p>
                  </div>
                  {item.unacknowledged_critical && (
                    <Badge tone="danger">Critical, unacknowledged</Badge>
                  )}
                </div>
                <p
                  className={
                    (item.flags.critical ?? 0) > 0
                      ? "mt-1 text-xs font-semibold text-destructive"
                      : "mt-1 text-xs text-muted-foreground"
                  }
                >
                  {flagSummaryText(item.flags)}
                </p>
                {item.is_covering && (
                  <p className="mt-1 text-[11px] font-medium text-info">
                    Covering for {item.covering_for}
                  </p>
                )}
                <p className="mt-1 text-[11px] text-muted-foreground">
                  Released {formatDateTime(item.released_at)}
                </p>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}
