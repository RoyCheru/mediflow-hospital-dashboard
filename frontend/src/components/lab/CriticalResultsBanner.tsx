import { useState } from "react";
import { Link } from "@tanstack/react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { AcknowledgeDialog } from "@/components/lab/ReleasedResults";
import { elapsedSince } from "@/lib/elapsed";
import { labKeys, listCriticalAlerts } from "@/lib/api/lab";

/**
 * LAB-13: a persistent banner on every doctor page while one of their critical
 * lab results is unacknowledged. No values here: open the visit to read them.
 */
export function CriticalResultsBanner() {
  const queryClient = useQueryClient();
  const alerts = useQuery({
    queryKey: labKeys.criticalAlerts,
    queryFn: () => listCriticalAlerts(),
    refetchInterval: 30_000,
  });
  const [open, setOpen] = useState<string | null>(null);
  const items = alerts.data?.items ?? [];
  if (items.length === 0) return null;
  return (
    <div
      role="alert"
      aria-label="Critical lab results"
      className="mb-4 space-y-2 rounded-2xl border border-destructive/50 bg-destructive/10 p-3 text-sm"
    >
      {items.map((alert) => (
        <div key={alert.id} className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-destructive">Critical lab result</span>
          <span>
            awaiting your acknowledgment for {alert.patient_name} ({alert.patient_number}) · order{" "}
            {alert.order_reference} · released {elapsedSince(alert.released_at)} ago
            {alert.covering_for && ` · covering for ${alert.covering_for}`}
            {alert.escalated_at && " · escalated"}
          </span>
          <Link
            to="/doctor/consultations/$visitId"
            params={{ visitId: alert.visit_id }}
            className="font-semibold underline"
          >
            Open results
          </Link>
          <Button size="sm" onClick={() => setOpen(alert.id)}>
            Acknowledge
          </Button>
        </div>
      ))}
      {open && (
        <AcknowledgeDialog
          alertId={open}
          onClose={() => setOpen(null)}
          onDone={() => {
            setOpen(null);
            void queryClient.invalidateQueries({ queryKey: labKeys.all });
          }}
        />
      )}
    </div>
  );
}
