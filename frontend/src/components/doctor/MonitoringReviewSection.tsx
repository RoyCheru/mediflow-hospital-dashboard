import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { toast } from "sonner";
import { Badge, Panel, tableWrap, td, th, tbodyRow, theadRow } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { approvePanel, listPanels, trendKeys } from "@/lib/api/trends";
import type { MonitoringPanel } from "@/types/trends";

/** Designated clinical reviewer: review and approve draft monitoring panels. */
export function MonitoringReviewSection() {
  const queryClient = useQueryClient();
  const panels = useQuery({ queryKey: trendKeys.panels, queryFn: () => listPanels() });
  const approve = useMutation({
    mutationFn: (panel: MonitoringPanel) => approvePanel(panel.id, {}),
    onSuccess: () => {
      toast.success("Panel approved");
      void queryClient.invalidateQueries({ queryKey: trendKeys.panels });
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  if (panels.isLoading) return <LoadingRows rows={5} />;
  if (panels.error)
    return <ErrorBlock error={panels.error} onRetry={() => void panels.refetch()} />;
  const items = panels.data?.items ?? [];
  return (
    <div className="space-y-4">
      {items.length === 0 && (
        <p className="text-sm text-muted-foreground">No monitoring panels configured.</p>
      )}
      {items.map((panel) => (
        <Panel
          key={panel.id}
          title={`${panel.name} · v${panel.version}`}
          action={
            <div className="flex items-center gap-2">
              <Badge
                tone={
                  panel.status === "approved"
                    ? "success"
                    : panel.status === "superseded"
                      ? "muted"
                      : "warning"
                }
              >
                {panel.status}
              </Badge>
              {panel.status === "draft" && (
                <Button
                  size="sm"
                  onClick={() => approve.mutate(panel)}
                  disabled={approve.isPending}
                >
                  <CheckCircle2 /> Approve
                </Button>
              )}
            </div>
          }
        >
          <p className="mb-2 text-xs text-muted-foreground">{panel.source_note}</p>
          <p className="mb-2 text-xs text-muted-foreground">
            Condition: {panel.condition_name} ({panel.condition_code}) · Panel code: {panel.code}
          </p>
          <div className={tableWrap}>
            <table className="w-full text-sm">
              <thead>
                <tr className={theadRow}>
                  <th className={th}>Measurement</th>
                  <th className={th}>Better</th>
                  <th className={th}>Target</th>
                  <th className={th}>Interval (at / not)</th>
                  <th className={th}>Threshold</th>
                  <th className={th}>From week</th>
                </tr>
              </thead>
              <tbody>
                {panel.items.map((item) => (
                  <tr key={item.id} className={tbodyRow}>
                    <td className={td}>
                      {item.display_name}
                      <span className="block text-xs text-muted-foreground">
                        {item.measurement_code}
                        {item.unit ? ` · ${item.unit}` : ""}
                      </span>
                    </td>
                    <td className={td}>{item.better_direction}</td>
                    <td className={td}>
                      {item.target_low ?? "—"}–{item.target_high ?? "—"}
                    </td>
                    <td className={td}>
                      {item.interval_at_target_days ?? "—"} /{" "}
                      {item.interval_not_at_target_days ?? "—"}
                    </td>
                    <td className={td}>
                      {item.meaningful_change_threshold ?? "—"} {item.threshold_unit ?? ""}
                    </td>
                    <td className={td}>{item.applies_from_gestational_week ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>
      ))}
    </div>
  );
}
