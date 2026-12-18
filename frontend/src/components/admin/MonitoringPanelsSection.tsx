import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Save } from "lucide-react";
import { toast } from "sonner";
import {
  Badge,
  Field,
  Panel,
  inputCls,
  tableWrap,
  td,
  th,
  tbodyRow,
  theadRow,
} from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { listUsers } from "@/lib/api/management";
import {
  approvePanel,
  getTrendSettings,
  listPanels,
  trendKeys,
  updatePanel,
  updateTrendSettings,
} from "@/lib/api/trends";
import type { MonitoringPanel, MonitoringPanelItem, TrendSettings } from "@/types/trends";

type Drafts = Record<string, MonitoringPanelItem[]>;

export function MonitoringPanelsSection() {
  const queryClient = useQueryClient();
  const panels = useQuery({ queryKey: trendKeys.panels, queryFn: () => listPanels() });
  const settings = useQuery({ queryKey: trendKeys.settings, queryFn: getTrendSettings });
  const users = useQuery({
    queryKey: ["admin", "users", "reviewers"],
    queryFn: () => listUsers({ page_size: 100 }),
  });
  const [drafts, setDrafts] = useState<Drafts>({});
  const [reviewer, setReviewer] = useState("");
  const [aiEnabled, setAiEnabled] = useState(false);
  useEffect(() => {
    if (settings.data) {
      setReviewer(settings.data.clinical_reviewer?.id ?? "");
      setAiEnabled(settings.data.ai_summary_enabled);
    }
  }, [settings.data]);
  const saveSettings = useMutation({
    mutationFn: () =>
      updateTrendSettings({
        clinical_reviewer_id: reviewer || null,
        ai_summary_enabled: aiEnabled,
      }),
    onSuccess: (value: TrendSettings) => {
      queryClient.setQueryData(trendKeys.settings, value);
      toast.success("Monitoring settings saved");
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  const savePanel = useMutation({
    mutationFn: (panel: MonitoringPanel) =>
      updatePanel(panel.id, { items: drafts[panel.id] ?? panel.items }),
    onSuccess: () => {
      toast.success("Panel draft saved");
      void queryClient.invalidateQueries({ queryKey: trendKeys.panels });
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  const approve = useMutation({
    mutationFn: (panel: MonitoringPanel) => {
      const reviewerId = settings.data?.clinical_reviewer?.id;
      const confirmed = reviewerId
        ? undefined
        : (window.prompt(
            "No clinical reviewer is designated. Type that a clinician has reviewed this panel:",
          ) ?? "");
      return approvePanel(panel.id, confirmed ? { clinician_confirmed: confirmed } : {});
    },
    onSuccess: () => {
      toast.success("Panel approved");
      void queryClient.invalidateQueries({ queryKey: trendKeys.panels });
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  if (panels.isLoading || settings.isLoading) return <LoadingRows rows={5} />;
  if (panels.error)
    return <ErrorBlock error={panels.error} onRetry={() => void panels.refetch()} />;
  if (settings.error)
    return <ErrorBlock error={settings.error} onRetry={() => void settings.refetch()} />;
  const doctors = (users.data?.items ?? []).filter((user) => user.role === "DOCTOR");
  return (
    <div className="space-y-4">
      <Panel title="Clinical monitoring settings">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Designated clinical reviewer (doctor)">
            <select
              className={inputCls}
              value={reviewer}
              onChange={(event) => setReviewer(event.target.value)}
            >
              <option value="">No reviewer</option>
              {doctors.map((doctor) => (
                <option key={doctor.id} value={doctor.id}>
                  {doctor.full_name}
                </option>
              ))}
            </select>
          </Field>
          <label className="flex items-center gap-2 pt-6 text-sm">
            <input
              type="checkbox"
              checked={aiEnabled}
              onChange={(event) => setAiEnabled(event.target.checked)}
            />
            Enable optional AI trend summary (last step; off by default)
          </label>
        </div>
        <Button
          className="mt-3"
          onClick={() => saveSettings.mutate()}
          disabled={saveSettings.isPending}
        >
          <Save /> Save settings
        </Button>
      </Panel>

      {panels.data?.items.map((panel) => {
        const items = drafts[panel.id] ?? panel.items;
        const readOnly = panel.status === "superseded";
        return (
          <Panel
            key={panel.id}
            title={`${panel.name} · v${panel.version}`}
            action={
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
            }
          >
            <p className="mb-2 text-xs text-muted-foreground">{panel.source_note}</p>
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
                  {items.map((item) => (
                    <tr key={item.id} className={tbodyRow}>
                      <td className={td}>
                        {item.display_name}
                        <span className="block text-xs text-muted-foreground">
                          {item.measurement_code}
                        </span>
                      </td>
                      <td className={td}>
                        <select
                          className={inputCls}
                          value={item.better_direction}
                          disabled={readOnly}
                          onChange={(e) =>
                            updateItem(
                              panel,
                              item,
                              {
                                better_direction: e.target
                                  .value as MonitoringPanelItem["better_direction"],
                              },
                              setDrafts,
                              drafts,
                            )
                          }
                        >
                          <option value="none">none</option>
                          <option value="lower">lower</option>
                          <option value="higher">higher</option>
                          <option value="band">band</option>
                        </select>
                      </td>
                      <td className={td}>
                        <div className="flex gap-1">
                          <input
                            type="number"
                            placeholder="low"
                            className={inputCls}
                            disabled={readOnly}
                            value={item.target_low ?? ""}
                            onChange={(e) =>
                              updateItem(
                                panel,
                                item,
                                {
                                  target_low: e.target.value === "" ? null : Number(e.target.value),
                                },
                                setDrafts,
                                drafts,
                              )
                            }
                          />
                          <input
                            type="number"
                            placeholder="high"
                            className={inputCls}
                            disabled={readOnly}
                            value={item.target_high ?? ""}
                            onChange={(e) =>
                              updateItem(
                                panel,
                                item,
                                {
                                  target_high:
                                    e.target.value === "" ? null : Number(e.target.value),
                                },
                                setDrafts,
                                drafts,
                              )
                            }
                          />
                        </div>
                      </td>
                      <td className={td}>
                        <div className="flex gap-1">
                          <input
                            type="number"
                            placeholder="at"
                            className={inputCls}
                            disabled={readOnly}
                            value={item.interval_at_target_days ?? ""}
                            onChange={(e) =>
                              updateItem(
                                panel,
                                item,
                                {
                                  interval_at_target_days:
                                    e.target.value === "" ? null : Number(e.target.value),
                                },
                                setDrafts,
                                drafts,
                              )
                            }
                          />
                          <input
                            type="number"
                            placeholder="not"
                            className={inputCls}
                            disabled={readOnly}
                            value={item.interval_not_at_target_days ?? ""}
                            onChange={(e) =>
                              updateItem(
                                panel,
                                item,
                                {
                                  interval_not_at_target_days:
                                    e.target.value === "" ? null : Number(e.target.value),
                                },
                                setDrafts,
                                drafts,
                              )
                            }
                          />
                        </div>
                      </td>
                      <td className={td}>
                        <input
                          type="number"
                          className={inputCls}
                          disabled={readOnly}
                          value={item.meaningful_change_threshold ?? ""}
                          onChange={(e) =>
                            updateItem(
                              panel,
                              item,
                              {
                                meaningful_change_threshold:
                                  e.target.value === "" ? null : Number(e.target.value),
                              },
                              setDrafts,
                              drafts,
                            )
                          }
                        />
                      </td>
                      <td className={td}>
                        <input
                          type="number"
                          className={inputCls}
                          disabled={readOnly}
                          value={item.applies_from_gestational_week ?? ""}
                          onChange={(e) =>
                            updateItem(
                              panel,
                              item,
                              {
                                applies_from_gestational_week:
                                  e.target.value === "" ? null : Number(e.target.value),
                              },
                              setDrafts,
                              drafts,
                            )
                          }
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!readOnly && (
              <div className="mt-3 flex flex-wrap gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => savePanel.mutate(panel)}
                  disabled={savePanel.isPending}
                >
                  <Save /> {panel.status === "approved" ? "Save as new draft" : "Save draft"}
                </Button>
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
            )}
          </Panel>
        );
      })}
    </div>
  );
}

function updateItem(
  panel: MonitoringPanel,
  item: MonitoringPanelItem,
  patch: Partial<MonitoringPanelItem>,
  setDrafts: (fn: (current: Drafts) => Drafts) => void,
  drafts: Drafts,
) {
  setDrafts((current) => {
    const items = current[panel.id] ?? panel.items;
    return {
      ...current,
      [panel.id]: items.map((row) => (row.id === item.id ? { ...row, ...patch } : row)),
    };
  });
}
