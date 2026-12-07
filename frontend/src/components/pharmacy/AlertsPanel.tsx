import { useQuery } from "@tanstack/react-query";
import { TriangleAlert } from "lucide-react";
import { Badge, EmptyState, Panel, tableWrap, td, th, tbodyRow, theadRow } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { getReconciliation, listPharmacyAlerts, pharmacyKeys } from "@/lib/api/pharmacy";
import { formatDate, formatDateTime } from "@/lib/format";
import { ALERT_KIND } from "@/lib/pharmacy";
import type { PharmacyAlert } from "@/types/api";

const GROUPS: { title: string; kinds: PharmacyAlert["kind"][] }[] = [
  { title: "Low stock", kinds: ["LOW_STOCK"] },
  { title: "Expiring soon", kinds: ["EXPIRY_CRITICAL", "EXPIRY_WARNING"] },
  { title: "Expired (awaiting write-off)", kinds: ["EXPIRED"] },
];

function describe(alert: PharmacyAlert): string {
  const detail = alert.detail;
  if (alert.kind === "LOW_STOCK")
    return `${detail.available} available · reorder at ${detail.reorder_level}`;
  if (alert.kind === "RECONCILIATION")
    return `Batch ${detail.batch_number}: cached ${detail.cached_on_hand}, ledger ${detail.ledger_on_hand}`;
  const expiry = detail.expiry_date ? ` · expires ${formatDate(String(detail.expiry_date))}` : "";
  return `Batch ${detail.batch_number} · ${detail.quantity} on hand${expiry}`;
}

/** PHM-6: open low-stock and expiry alerts (pharmacist and admin). */
export function AlertsPanel() {
  const alerts = useQuery({
    queryKey: pharmacyKeys.alerts(),
    queryFn: () => listPharmacyAlerts(),
    refetchInterval: 60_000,
    refetchIntervalInBackground: false,
  });
  if (alerts.isLoading) return <LoadingRows rows={4} />;
  if (alerts.error)
    return <ErrorBlock error={alerts.error} onRetry={() => void alerts.refetch()} />;
  const items = alerts.data?.items ?? [];
  return (
    <div className="grid gap-6 xl:grid-cols-3">
      {GROUPS.map((group) => {
        const rows = items.filter((alert) => group.kinds.includes(alert.kind));
        return (
          <Panel
            key={group.title}
            title={
              <span className="flex items-center gap-2">
                <TriangleAlert className="h-4 w-4" /> {`${group.title} · ${rows.length}`}
              </span>
            }
          >
            {rows.length === 0 ? (
              <p className="text-sm text-muted-foreground">Nothing here.</p>
            ) : (
              <ul className="space-y-2" aria-label={group.title}>
                {rows.map((alert) => (
                  <li key={alert.id} className="rounded-xl bg-secondary/50 p-3 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold">{alert.drug_name}</span>
                      <Badge tone={ALERT_KIND[alert.kind].tone}>
                        {ALERT_KIND[alert.kind].label}
                      </Badge>
                    </div>
                    <p className="mt-1 text-xs text-muted-foreground">{describe(alert)}</p>
                    <p className="mt-1 text-[11px] text-muted-foreground">
                      {`Since ${formatDateTime(alert.opened_at)}`}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        );
      })}
    </div>
  );
}

/** PHM-8: cached stock against the ledger (admin). Reported, never corrected. */
export function ReconciliationPanel() {
  const report = useQuery({ queryKey: pharmacyKeys.reconciliation, queryFn: getReconciliation });
  const data = report.data;
  return (
    <Panel
      title={
        data
          ? `Stock reconciliation · ${data.mismatches.length} mismatch${data.mismatches.length === 1 ? "" : "es"} in ${data.checked_batches} batches`
          : "Stock reconciliation"
      }
    >
      {report.isLoading ? (
        <LoadingRows rows={3} />
      ) : report.error ? (
        <ErrorBlock error={report.error} onRetry={() => void report.refetch()} />
      ) : (
        <div className={tableWrap}>
          <table className="w-full">
            <thead>
              <tr className={theadRow}>
                <th className={th}>Drug</th>
                <th className={th}>Batch</th>
                <th className={th}>Cached on hand</th>
                <th className={th}>Ledger</th>
                <th className={th}>Difference</th>
              </tr>
            </thead>
            <tbody>
              {(data?.mismatches.length ?? 0) === 0 ? (
                <EmptyState cols={5} message="Every batch matches its ledger." />
              ) : (
                data?.mismatches.map((row) => (
                  <tr key={row.batch_id} className={tbodyRow}>
                    <td className={td}>{row.drug_name}</td>
                    <td className={td}>{row.batch_number}</td>
                    <td className={td}>{row.cached_on_hand}</td>
                    <td className={td}>{row.ledger_on_hand}</td>
                    <td className={td}>
                      <Badge tone="danger">{String(row.difference)}</Badge>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}
      <p className="mt-3 text-xs text-muted-foreground">
        Checked daily as well. Mismatches are reported to admins and never corrected automatically.
      </p>
    </Panel>
  );
}
