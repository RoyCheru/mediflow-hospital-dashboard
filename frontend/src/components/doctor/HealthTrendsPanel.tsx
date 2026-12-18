import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Activity, Plus, Target } from "lucide-react";
import { toast } from "sonner";
import { Badge, Field, Modal, Panel, inputCls, textareaCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  createClinicalEvent,
  createCondition,
  createExternalObservation,
  createPregnancy,
  getTrends,
  setPatientTarget,
  trendKeys,
  updateCondition,
  updatePregnancy,
} from "@/lib/api/trends";
import { formatDate, formatDateTime, titleize } from "@/lib/format";
import { chartRows, formatPointValue, markerLabels, seriesMarkers } from "@/lib/trends";
import type { TrendChartRow } from "@/lib/trends";
import { cn } from "@/lib/utils";
import type {
  ClinicalEvent,
  PatientCondition,
  PregnancyRecord,
  TrendMeasurement,
} from "@/types/trends";

const RANGES = ["3 months", "6 months", "1 year", "All"] as const;
type RangeLabel = (typeof RANGES)[number];

function fromForRange(range: RangeLabel): string | undefined {
  if (range === "All") return undefined;
  const days = range === "3 months" ? 90 : range === "6 months" ? 182 : 365;
  const date = new Date();
  date.setDate(date.getDate() - days);
  return date.toISOString().slice(0, 10);
}

function flagTone(flag: string | null): "danger" | "warning" | "success" | "muted" {
  if (flag?.startsWith("critical")) return "danger";
  if (flag && flag !== "normal" && flag !== "none") return "warning";
  if (flag === "normal") return "success";
  return "muted";
}

function directionTone(direction: TrendMeasurement["direction"]): "success" | "warning" | "muted" {
  if (direction === "improving") return "success";
  if (direction === "worsening") return "warning";
  return "muted";
}

export function HealthTrendsPanel({ patientId }: { patientId: string }) {
  const queryClient = useQueryClient();
  const [panelCode, setPanelCode] = useState("");
  const [range, setRange] = useState<RangeLabel>("1 year");
  const [view, setView] = useState<"cards" | "table">("cards");
  const [conditionOpen, setConditionOpen] = useState(false);
  const [pregnancyOpen, setPregnancyOpen] = useState(false);
  const [targetFor, setTargetFor] = useState<TrendMeasurement | null>(null);
  const [eventOpen, setEventOpen] = useState(false);
  const [externalOpen, setExternalOpen] = useState(false);
  const [expanded, setExpanded] = useState<string | null>(null);
  const from = fromForRange(range);
  const trends = useQuery({
    queryKey: trendKeys.patient(patientId, { panels: panelCode, from }),
    queryFn: () => getTrends(patientId, { panels: panelCode || undefined, from }),
    staleTime: 30_000,
  });
  const refresh = () =>
    void queryClient.invalidateQueries({ queryKey: trendKeys.patient(patientId) });
  const data = trends.data;
  const panels = data?.panels ?? [];
  const selectedPanel =
    panels.find((item) => item.panel.code === panelCode) ??
    (panels.length === 1 ? panels[0] : null);
  const measurements = panelCode
    ? (selectedPanel?.measurements ?? [])
    : panels.flatMap((item) => item.measurements).concat(data?.all_measurements ?? []);
  const conditionMutation = useMutation({
    mutationFn: (body: Record<string, unknown>) => createCondition(patientId, body),
    onSuccess: () => {
      toast.success("Condition recorded");
      setConditionOpen(false);
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const resolveMutation = useMutation({
    mutationFn: (condition: PatientCondition) =>
      updateCondition(condition.id, { status: "resolved" }),
    onSuccess: () => {
      toast.success("Condition resolved");
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const pregnancyMutation = useMutation({
    mutationFn: (body: Record<string, unknown>) => createPregnancy(patientId, body),
    onSuccess: () => {
      toast.success("Pregnancy record added");
      setPregnancyOpen(false);
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const endPregnancy = useMutation({
    mutationFn: (pregnancy: PregnancyRecord) => updatePregnancy(pregnancy.id, { status: "ended" }),
    onSuccess: () => {
      toast.success("Pregnancy record ended");
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });

  if (trends.isLoading) return <LoadingRows rows={4} />;
  if (trends.error)
    return <ErrorBlock error={trends.error} onRetry={() => void trends.refetch()} />;
  if (!data) return null;

  return (
    <div className="space-y-4">
      <Panel
        title="Conditions"
        action={
          <Button size="sm" onClick={() => setConditionOpen(true)}>
            Add condition
          </Button>
        }
      >
        {data.conditions.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            Add an active condition to select its monitoring panel.
          </p>
        ) : (
          <ul className="flex flex-wrap gap-2" aria-label="Conditions">
            {data.conditions.map((condition) => (
              <li
                key={condition.id}
                className="flex items-center gap-2 rounded-lg bg-secondary/50 px-2 py-1 text-sm"
              >
                <span>
                  {condition.name}
                  {condition.code ? ` (${condition.code})` : ""}
                </span>
                <Badge tone={condition.status === "active" ? "success" : "muted"}>
                  {titleize(condition.status)}
                </Badge>
                {condition.status === "active" && (
                  <button
                    type="button"
                    className="text-xs underline"
                    onClick={() => resolveMutation.mutate(condition)}
                  >
                    Resolve
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel
        title="Pregnancy"
        action={
          <div className="flex gap-2">
            <Button size="sm" variant="outline" onClick={() => setPregnancyOpen(true)}>
              Add record
            </Button>
            {data.active_pregnancy && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() => endPregnancy.mutate(data.active_pregnancy!)}
              >
                End pregnancy
              </Button>
            )}
          </div>
        }
      >
        {data.active_pregnancy ? (
          <p className="text-sm">
            Active pregnancy · LMP {formatDate(data.active_pregnancy.last_menstrual_period)} · EDD{" "}
            {formatDate(data.active_pregnancy.estimated_due_date)} · gestational age{" "}
            {data.active_pregnancy.gestational_age?.label ?? "—"} weeks
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">No active pregnancy record.</p>
        )}
      </Panel>

      <Panel
        title="Health trends"
        action={
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => setExternalOpen(true)}>
              External result
            </Button>
            <Button size="sm" variant="outline" onClick={() => setEventOpen(true)}>
              <Plus /> Add clinical event
            </Button>
          </div>
        }
      >
        <div className="mb-4 flex flex-wrap items-end gap-2">
          <Field label="Panel">
            <select
              className={inputCls}
              value={panelCode}
              onChange={(event) => {
                setPanelCode(event.target.value);
                setExpanded(null);
              }}
            >
              <option value="">All measurements</option>
              {panels.map((item) => (
                <option key={item.panel.id} value={item.panel.code}>
                  {item.panel.name} (v{item.panel.version})
                </option>
              ))}
            </select>
          </Field>
          <Field label="Range">
            <select
              className={inputCls}
              value={range}
              onChange={(event) => setRange(event.target.value as RangeLabel)}
            >
              {RANGES.map((value) => (
                <option key={value} value={value}>
                  {value}
                </option>
              ))}
            </select>
          </Field>
          <div className="pb-1">
            <Button
              size="sm"
              variant="outline"
              onClick={() => setView(view === "cards" ? "table" : "cards")}
            >
              {view === "cards" ? "Table view" : "Chart view"}
            </Button>
          </div>
        </div>

        {data.pending_panels.length > 0 && (
          <div
            role="status"
            className="mb-4 rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm"
          >
            <p className="font-semibold">Panel awaiting clinical approval</p>
            <p className="mt-1 text-xs text-muted-foreground">
              {data.pending_panels.map((panel) => panel.name).join(", ")}{" "}
              {data.pending_panels.length === 1 ? "exists as a draft" : "exist as drafts"} and
              cannot be selected or applied until the designated clinical reviewer approves{" "}
              {data.pending_panels.length === 1 ? "it" : "them"}. Targets, intervals and direction
              labels are not active yet.
            </p>
          </div>
        )}

        {measurements.length === 0 ? (
          <EmptyBlock
            title={
              panels.length === 0 && data.pending_panels.length > 0
                ? "Panel awaiting clinical approval"
                : panels.length === 0
                  ? "No approved monitoring panel"
                  : "No measurements"
            }
            message={
              panels.length === 0 && data.pending_panels.length > 0
                ? "A monitoring panel matches this patient's condition but is still a draft. It becomes available after the designated clinical reviewer approves it."
                : panels.length === 0
                  ? "Add an active condition with an approved panel, or enter an external result. Panels ship as drafts and must be approved by the clinical reviewer."
                  : "No final observations match this selection."
            }
            icon={<Activity className="h-5 w-5" />}
          />
        ) : view === "table" ? (
          <TrendTable measurements={measurements} events={data.events} />
        ) : (
          <div className="space-y-3">
            {measurements.map((measurement) => {
              if (
                measurement.measurement_code === "BP_DIA" &&
                measurements.some((item) => item.measurement_code === "BP_SYS")
              )
                return null;
              const isBp = measurement.measurement_code === "BP_SYS";
              const pair = isBp
                ? measurements.find((item) => item.measurement_code === "BP_DIA")
                : undefined;
              return (
                <MeasurementCard
                  key={measurement.measurement_code}
                  measurement={measurement}
                  pair={pair}
                  events={data.events}
                  expanded={expanded === measurement.measurement_code}
                  onToggle={() =>
                    setExpanded(
                      expanded === measurement.measurement_code
                        ? null
                        : measurement.measurement_code,
                    )
                  }
                  onTarget={() => setTargetFor(measurement)}
                  pregnancy={data.active_pregnancy}
                  isAntenatal={selectedPanel?.panel.code === "ANTENATAL"}
                />
              );
            })}
          </div>
        )}
        {data.events.length > 0 && (
          <div className="mt-4">
            <p className="text-xs font-semibold uppercase text-muted-foreground">Context events</p>
            <ul className="mt-1 space-y-1 text-sm" aria-label="Context events">
              {data.events.slice(-8).map((event) => (
                <li key={event.id}>
                  <span className="font-medium">{titleize(event.type)}</span> ·{" "}
                  {formatDate(event.date)} · {event.text}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Panel>

      {conditionOpen && (
        <ConditionDialog
          onClose={() => setConditionOpen(false)}
          onSave={(body) => conditionMutation.mutate(body)}
          pending={conditionMutation.isPending}
        />
      )}
      {pregnancyOpen && (
        <PregnancyDialog
          onClose={() => setPregnancyOpen(false)}
          onSave={(body) => pregnancyMutation.mutate(body)}
          pending={pregnancyMutation.isPending}
        />
      )}
      {targetFor && (
        <TargetDialog
          measurement={targetFor}
          onClose={() => setTargetFor(null)}
          patientId={patientId}
          onDone={() => {
            setTargetFor(null);
            refresh();
          }}
        />
      )}
      {eventOpen && (
        <EventDialog
          patientId={patientId}
          onClose={() => setEventOpen(false)}
          onDone={() => {
            setEventOpen(false);
            refresh();
          }}
        />
      )}
      {externalOpen && (
        <ExternalResultDialog
          patientId={patientId}
          onClose={() => setExternalOpen(false)}
          onDone={() => {
            setExternalOpen(false);
            refresh();
          }}
        />
      )}
    </div>
  );
}

function TrendTable({
  measurements,
  events,
}: {
  measurements: TrendMeasurement[];
  events: ClinicalEvent[];
}) {
  return (
    <div className="space-y-4" aria-label="Health trends table">
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-muted-foreground">
              <th className="p-2">Measurement</th>
              <th className="p-2">Latest</th>
              <th className="p-2">Flag</th>
              <th className="p-2">Change</th>
              <th className="p-2">Target</th>
              <th className="p-2">Direction</th>
              <th className="p-2">Next due</th>
              <th className="p-2">Points</th>
            </tr>
          </thead>
          <tbody>
            {measurements.map((measurement) => (
              <tr key={measurement.measurement_code} className="border-t border-border align-top">
                <td className="p-2 font-medium">{measurement.display_name}</td>
                <td className="p-2">
                  {measurement.latest
                    ? `${formatPointValue(measurement.latest)} ${measurement.latest.unit ?? ""}`
                    : "Never recorded"}
                </td>
                <td className="p-2">
                  {measurement.latest && (
                    <Badge tone={flagTone(measurement.latest.flag)}>
                      {measurement.latest.flag_label ?? "—"}
                    </Badge>
                  )}
                </td>
                <td className="p-2">
                  {measurement.change
                    ? `${measurement.change.value > 0 ? "+" : ""}${measurement.change.value.toFixed(2)}${measurement.change.elapsed_days != null ? ` · ${measurement.change.elapsed_days} d` : ""}`
                    : measurement.change_reason
                      ? titleize(measurement.change_reason)
                      : "—"}
                  {measurement.latest && markerLabels(measurement.latest).length > 0 && (
                    <span className="block text-xs text-warning">
                      {markerLabels(measurement.latest).join(", ")}
                    </span>
                  )}
                </td>
                <td className="p-2">
                  {measurement.target.low != null || measurement.target.high != null
                    ? `${measurement.target.low ?? "—"}–${measurement.target.high ?? "—"} (${measurement.target.origin})`
                    : "Not set"}
                </td>
                <td className="p-2">
                  {measurement.direction ? (
                    <Badge tone={directionTone(measurement.direction)}>
                      {titleize(measurement.direction)}
                    </Badge>
                  ) : (
                    <span className="text-xs text-muted-foreground">
                      {measurement.direction_reason ?? "No label"}
                    </span>
                  )}
                </td>
                <td className="p-2">
                  {measurement.next_due
                    ? `${formatDate(measurement.next_due)}${measurement.overdue ? " · overdue" : ""}`
                    : measurement.never_recorded
                      ? "Never recorded"
                      : "—"}
                </td>
                <td className="p-2">{measurement.series.length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {events.length > 0 && (
        <p className="text-xs text-muted-foreground">
          {events.length} context event(s) shown on charts.
        </p>
      )}
      {measurements.map((measurement) => (
        <div key={measurement.measurement_code}>
          <h3 className="mb-1 text-sm font-semibold">
            {measurement.display_name} — observations ({measurement.series.length})
          </h3>
          <div className="overflow-x-auto">
            <table
              className="w-full text-xs"
              aria-label={`${measurement.display_name} observations`}
            >
              <thead>
                <tr className="text-left text-muted-foreground">
                  <th className="p-2">Date</th>
                  <th className="p-2">Value</th>
                  <th className="p-2">Unit</th>
                  <th className="p-2">Flag</th>
                  <th className="p-2">Visit</th>
                  <th className="p-2">Recorded by</th>
                  <th className="p-2">Verifier</th>
                  <th className="p-2">Source</th>
                  <th className="p-2">Markers</th>
                  <th className="p-2">Sensitive</th>
                </tr>
              </thead>
              <tbody>
                {measurement.series.length === 0 ? (
                  <tr className="border-t border-border">
                    <td className="p-2 text-muted-foreground" colSpan={10}>
                      No observations recorded.
                    </td>
                  </tr>
                ) : (
                  measurement.series.map((point) => (
                    <tr key={point.id} className="border-t border-border align-top">
                      <td className="p-2">{formatDateTime(point.observed_at)}</td>
                      <td className="p-2 font-medium">{formatPointValue(point)}</td>
                      <td className="p-2">{point.unit ?? "—"}</td>
                      <td className="p-2">
                        <Badge tone={flagTone(point.flag)}>{point.flag_label ?? "—"}</Badge>
                      </td>
                      <td className="p-2 font-mono text-[11px]">{point.visit_id ?? "—"}</td>
                      <td className="p-2">{point.recorded_by ?? "—"}</td>
                      <td className="p-2">{point.verified_by ?? "Not verified"}</td>
                      <td className="p-2">{titleize(point.source)}</td>
                      <td className="p-2 text-warning">{markerLabels(point).join(", ") || "—"}</td>
                      <td className="p-2">{point.sensitive ? "Sensitive" : "—"}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      ))}
    </div>
  );
}

function MeasurementCard({
  measurement,
  pair,
  events,
  expanded,
  onToggle,
  onTarget,
  pregnancy,
  isAntenatal,
}: {
  measurement: TrendMeasurement;
  pair: TrendMeasurement | undefined;
  events: ClinicalEvent[];
  expanded: boolean;
  onToggle: () => void;
  onTarget: () => void;
  pregnancy: PregnancyRecord | null;
  isAntenatal: boolean;
}) {
  const latest = measurement.latest;
  const markers = seriesMarkers(measurement);
  const latestMarkers = markerLabels(latest);
  return (
    <div className="rounded-xl border border-border p-3">
      <div className="flex flex-wrap items-start gap-2">
        <button
          type="button"
          className="min-w-0 flex-1 text-left"
          onClick={onToggle}
          aria-expanded={expanded}
        >
          <p className="font-semibold">{measurement.display_name}</p>
          <p className="mt-1 text-xl font-bold">
            {latest
              ? `${formatPointValue(latest)}${pair?.latest ? `/${formatPointValue(pair.latest)}` : ""} ${latest.unit ?? ""}`
              : "Never recorded"}
          </p>
          <p className="text-xs text-muted-foreground">
            {latest ? formatDateTime(latest.observed_at) : "No final observation"}
            {latest?.flag_label ? ` · ${latest.flag_label}` : ""}
            {measurement.change
              ? ` · ${measurement.change.value > 0 ? "+" : ""}${measurement.change.value.toFixed(2)} from previous`
              : measurement.change_reason
                ? ` · ${titleize(measurement.change_reason)}; no change computed`
                : ""}
          </p>
        </button>
        <div className="flex flex-wrap gap-1">
          {latest && <Badge tone={flagTone(latest.flag)}>{latest.flag_label ?? "—"}</Badge>}
          {measurement.direction && (
            <Badge tone={directionTone(measurement.direction)}>
              {titleize(measurement.direction)}
            </Badge>
          )}
          {latest?.sensitive && <Badge tone="danger">Sensitive</Badge>}
          {latest?.unit_differs && <Badge tone="warning">Unit differs from panel</Badge>}
          {measurement.overdue && <Badge tone="danger">Overdue</Badge>}
          {measurement.at_target === true && <Badge tone="success">At target</Badge>}
          {measurement.at_target === false && <Badge tone="warning">Outside target</Badge>}
          <Button size="sm" variant="outline" onClick={onTarget}>
            <Target /> Target
          </Button>
        </div>
      </div>
      {latestMarkers.length > 0 && (
        <p className="mt-2 text-xs text-warning">Comparability: {latestMarkers.join(", ")}</p>
      )}
      {markers.length > 0 && (
        <ul className="mt-1 space-y-0.5 text-xs text-muted-foreground" aria-label="Change markers">
          {markers.map(({ point, labels }) => (
            <li key={`marker-${point.id}`}>
              {formatDateTime(point.observed_at)}: {labels.join(", ")}
            </li>
          ))}
        </ul>
      )}
      {!expanded && measurement.series.length > 1 && (
        <div className="mt-2 h-16" aria-hidden="true">
          <MiniLine measurement={measurement} pair={pair} />
        </div>
      )}
      {expanded && (
        <div className="mt-3">
          <div className="h-64" aria-label={`Chart for ${measurement.display_name}`}>
            <TrendChart
              measurement={measurement}
              pair={pair}
              events={events}
              pregnancy={isAntenatal ? pregnancy : null}
            />
          </div>
          <p className="mt-1 text-xs text-muted-foreground">
            {measurement.direction
              ? `Direction: ${measurement.direction}.`
              : (measurement.direction_reason ?? "No direction label.")}{" "}
            Use the table view for a complete, keyboard-readable list.
          </p>
        </div>
      )}
    </div>
  );
}

function MiniLine({
  measurement,
  pair,
}: {
  measurement: TrendMeasurement;
  pair: TrendMeasurement | undefined;
}) {
  const rows = chartRows(measurement, pair);
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={rows}>
        <Line type="monotone" dataKey="value" dot={false} stroke="var(--chart-1)" strokeWidth={2} />
        {pair && (
          <Line
            type="monotone"
            dataKey="pair"
            dot={false}
            stroke="var(--chart-2)"
            strokeWidth={2}
          />
        )}
      </LineChart>
    </ResponsiveContainer>
  );
}

function TrendTooltip({
  active,
  payload,
  pregnancy,
  unit,
  pairName,
}: {
  active?: boolean;
  payload?: { payload?: TrendChartRow }[];
  pregnancy?: PregnancyRecord | null;
  unit?: string | null;
  pairName?: string | null | undefined;
}) {
  const row = payload?.[0]?.payload;
  if (!active || !row) return null;
  const point = row.point;
  return (
    <div className="rounded-lg border border-border bg-popover p-2 text-xs shadow-lg">
      <p className="font-semibold">
        {pregnancy ? `Gestational week ${Math.round(row.x)} · ` : ""}
        {formatDateTime(row.date)}
      </p>
      <p className="mt-1">
        {point.sensitive ? "Sensitive observation · " : ""}
        Value: {formatPointValue(point)} {point.unit ?? unit ?? ""}
      </p>
      <p>Flag: {point.flag_label ?? "—"}</p>
      <p>Visit: {point.visit_id ?? "—"}</p>
      <p>Verifier: {point.verified_by ?? "Not verified"}</p>
      {markerLabels(point).map((label) => (
        <p key={label} className="text-warning">
          {label}
        </p>
      ))}
      {row.pairPoint && row.pair != null && (
        <p className="mt-1">
          {pairName ?? "Paired value"}: {row.pair} {row.pairPoint.unit ?? ""} · Flag:{" "}
          {row.pairPoint.flag_label ?? "—"}
        </p>
      )}
    </div>
  );
}

function TrendDot(props: { cx?: number; cy?: number; payload?: TrendChartRow; pair?: boolean }) {
  if (props.cx == null || props.cy == null || !props.payload) return null;
  const point = props.pair ? props.payload.pairPoint : props.payload.point;
  if (!point) return null;
  const marked = markerLabels(point).length > 0 || Boolean(point.change_marker);
  return (
    <circle
      cx={props.cx}
      cy={props.cy}
      r={marked ? 5 : 3}
      fill={props.pair ? "var(--chart-2)" : "var(--chart-1)"}
      stroke={point.sensitive ? "var(--destructive)" : marked ? "var(--warning)" : "none"}
      strokeWidth={marked ? 2 : 0}
    />
  );
}

function TrendChart({
  measurement,
  pair,
  events,
  pregnancy,
}: {
  measurement: TrendMeasurement;
  pair: TrendMeasurement | undefined;
  events: ClinicalEvent[];
  pregnancy: PregnancyRecord | null;
}) {
  const rows = chartRows(measurement, pair, pregnancy);
  const latestRange = measurement.latest?.range as {
    low?: number | null;
    high?: number | null;
    critical?: { low?: number | null; high?: number | null };
  } | null;
  const chartPoints = measurement.comparable_series ?? measurement.series;
  const rangeChanged = chartPoints.some((point) => point.change_marker?.range_changed);
  const unitMismatch = Boolean(
    measurement.unit && measurement.latest?.unit && measurement.unit !== measurement.latest.unit,
  );
  const low = rangeChanged ? null : latestRange?.low;
  const high = rangeChanged ? null : latestRange?.high;
  return (
    <ResponsiveContainer width="100%" height="100%">
      <LineChart data={rows} margin={{ left: -12, right: 8, top: 8 }}>
        <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
        <XAxis
          dataKey="x"
          type="number"
          domain={["dataMin", "dataMax"]}
          tick={{ fill: "var(--muted-foreground)", fontSize: 11 }}
          tickFormatter={(value: number) =>
            pregnancy
              ? `${Math.round(value)}w`
              : new Date(value).toLocaleDateString("en-KE", { month: "short", year: "2-digit" })
          }
        />
        <YAxis tick={{ fill: "var(--muted-foreground)", fontSize: 11 }} domain={["auto", "auto"]} />
        <Tooltip
          contentStyle={{
            background: "var(--popover)",
            border: "1px solid var(--border)",
            borderRadius: 10,
          }}
          content={
            <TrendTooltip
              pregnancy={pregnancy}
              unit={measurement.latest?.unit ?? measurement.unit}
              pairName={pair?.display_name}
            />
          }
        />
        {!unitMismatch && measurement.target.low != null && measurement.target.high != null && (
          <ReferenceArea
            y1={measurement.target.low}
            y2={measurement.target.high}
            fill="var(--chart-2)"
            fillOpacity={0.12}
            label="Patient target"
          />
        )}
        {low != null && high != null && (
          <ReferenceArea
            y1={low}
            y2={high}
            fill="var(--chart-1)"
            fillOpacity={0.09}
            label="Latest reference range"
          />
        )}
        {!rangeChanged && latestRange?.critical?.low != null && (
          <ReferenceLine
            y={latestRange.critical.low}
            stroke="var(--destructive)"
            strokeDasharray="4 3"
            label="Critical low"
          />
        )}
        {!rangeChanged && latestRange?.critical?.high != null && (
          <ReferenceLine
            y={latestRange.critical.high}
            stroke="var(--destructive)"
            strokeDasharray="4 3"
            label="Critical high"
          />
        )}
        {events.map((event) => {
          const date = new Date(event.date).getTime();
          const x = pregnancy?.last_menstrual_period
            ? (date - new Date(`${pregnancy.last_menstrual_period}T00:00:00Z`).getTime()) /
              (7 * 24 * 3600 * 1000)
            : date;
          return (
            <ReferenceLine
              key={event.id}
              x={x}
              stroke="var(--muted-foreground)"
              strokeDasharray="2 4"
              label={event.type}
            />
          );
        })}
        <Line
          type="monotone"
          dataKey="value"
          name={measurement.display_name}
          dot={<TrendDot />}
          stroke="var(--chart-1)"
          strokeWidth={2}
        />
        {pair && (
          <Line
            type="monotone"
            dataKey="pair"
            name={pair.display_name}
            dot={<TrendDot pair />}
            stroke="var(--chart-2)"
            strokeWidth={2}
          />
        )}
      </LineChart>
    </ResponsiveContainer>
  );
}

function ConditionDialog({
  onClose,
  onSave,
  pending,
}: {
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
  pending: boolean;
}) {
  const [name, setName] = useState("");
  const [code, setCode] = useState("");
  const [onset, setOnset] = useState("");
  return (
    <Modal
      open
      onClose={onClose}
      title="Add condition"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={!name.trim() || pending}
            onClick={() =>
              onSave({ name: name.trim(), code: code.trim() || null, onset_date: onset || null })
            }
          >
            Save
          </Button>
        </>
      }
    >
      <Field label="Condition">
        <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      <Field label="Code (ICD-10 or local)">
        <input className={inputCls} value={code} onChange={(e) => setCode(e.target.value)} />
      </Field>
      <Field label="Onset date">
        <input
          type="date"
          className={inputCls}
          value={onset}
          onChange={(e) => setOnset(e.target.value)}
        />
      </Field>
    </Modal>
  );
}

function PregnancyDialog({
  onClose,
  onSave,
  pending,
}: {
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => void;
  pending: boolean;
}) {
  const [lmp, setLmp] = useState("");
  const [edd, setEdd] = useState("");
  return (
    <Modal
      open
      onClose={onClose}
      title="Add pregnancy record"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={(!lmp && !edd) || pending}
            onClick={() =>
              onSave({ last_menstrual_period: lmp || null, estimated_due_date: edd || null })
            }
          >
            Save
          </Button>
        </>
      }
    >
      <Field label="Last menstrual period">
        <input
          type="date"
          className={inputCls}
          value={lmp}
          onChange={(e) => setLmp(e.target.value)}
        />
      </Field>
      <Field label="Estimated due date">
        <input
          type="date"
          className={inputCls}
          value={edd}
          onChange={(e) => setEdd(e.target.value)}
        />
      </Field>
      <p className="text-xs text-muted-foreground">Give either date; the other is calculated.</p>
    </Modal>
  );
}

function TargetDialog({
  patientId,
  measurement,
  onClose,
  onDone,
}: {
  patientId: string;
  measurement: TrendMeasurement;
  onClose: () => void;
  onDone: () => void;
}) {
  const [low, setLow] = useState(
    measurement.target.low != null ? String(measurement.target.low) : "",
  );
  const [high, setHigh] = useState(
    measurement.target.high != null ? String(measurement.target.high) : "",
  );
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: () =>
      setPatientTarget(patientId, {
        measurement_code: measurement.measurement_code,
        target_low: low ? Number(low) : null,
        target_high: high ? Number(high) : null,
        reason: reason.trim(),
      }),
    onSuccess: () => {
      toast.success("Patient target saved");
      onDone();
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      title={`Set target for ${measurement.display_name}`}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!reason.trim() || mutation.isPending} onClick={() => mutation.mutate()}>
            Save target
          </Button>
        </>
      }
    >
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="Target low">
          <input
            className={inputCls}
            type="number"
            value={low}
            onChange={(e) => setLow(e.target.value)}
          />
        </Field>
        <Field label="Target high">
          <input
            className={inputCls}
            type="number"
            value={high}
            onChange={(e) => setHigh(e.target.value)}
          />
        </Field>
      </div>
      <Field label="Reason (required)">
        <textarea
          className={textareaCls}
          rows={3}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </Field>
      <p className="text-xs text-muted-foreground">
        The patient target replaces the panel default for charts and direction labels.
      </p>
    </Modal>
  );
}

function EventDialog({
  patientId,
  onClose,
  onDone,
}: {
  patientId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [type, setType] = useState("medication_change");
  const [text, setText] = useState("");
  const mutation = useMutation({
    mutationFn: () => createClinicalEvent(patientId, { type, text: text.trim() }),
    onSuccess: () => {
      toast.success("Clinical event recorded");
      onDone();
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      title="Add clinical event"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button disabled={!text.trim() || mutation.isPending} onClick={() => mutation.mutate()}>
            Save event
          </Button>
        </>
      }
    >
      <Field label="Type">
        <select className={inputCls} value={type} onChange={(e) => setType(e.target.value)}>
          <option value="medication_start">Medication start</option>
          <option value="medication_change">Medication change</option>
          <option value="medication_stop">Medication stop</option>
          <option value="diagnosis">Diagnosis</option>
          <option value="other">Other</option>
        </select>
      </Field>
      <Field label="Text">
        <textarea
          className={textareaCls}
          rows={3}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      </Field>
    </Modal>
  );
}

function ExternalResultDialog({
  patientId,
  onClose,
  onDone,
}: {
  patientId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [code, setCode] = useState("");
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState("");
  const [observed, setObserved] = useState(new Date().toISOString().slice(0, 10));
  const [sourceLabel, setSourceLabel] = useState("");
  const mutation = useMutation({
    mutationFn: () =>
      createExternalObservation(patientId, {
        measurement_code: code.trim(),
        display_name: name.trim() || code.trim(),
        value: Number(value),
        unit: unit.trim() || null,
        observed_at: `${observed}T09:00:00Z`,
        source: "external",
        source_label: sourceLabel.trim() || null,
      }),
    onSuccess: () => {
      toast.success("External result recorded");
      onDone();
    },
    onError: (error: unknown) => toast.error(errorMessage(error)),
  });
  const numeric = value.trim() !== "" && Number.isFinite(Number(value));
  return (
    <Modal
      open
      onClose={onClose}
      title="Record an external lab result"
      subtitle="Only a doctor can enter this. It is audit-logged and shown as external."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={!code.trim() || !numeric || mutation.isPending}
            onClick={() => mutation.mutate()}
          >
            Save external result
          </Button>
        </>
      }
    >
      <div className="grid gap-2 sm:grid-cols-2">
        <Field label="Measurement code">
          <input
            className={inputCls}
            value={code}
            onChange={(event) => setCode(event.target.value)}
          />
        </Field>
        <Field label="Display name">
          <input
            className={inputCls}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
        <Field label="Value">
          <input
            type="number"
            className={inputCls}
            value={value}
            onChange={(event) => setValue(event.target.value)}
          />
        </Field>
        <Field label="Unit">
          <input
            className={inputCls}
            value={unit}
            onChange={(event) => setUnit(event.target.value)}
          />
        </Field>
        <Field label="Observed date">
          <input
            type="date"
            className={inputCls}
            value={observed}
            onChange={(event) => setObserved(event.target.value)}
          />
        </Field>
        <Field label="Source label">
          <input
            className={inputCls}
            value={sourceLabel}
            onChange={(event) => setSourceLabel(event.target.value)}
          />
        </Field>
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        Units that differ from an approved panel item are kept and marked “unit differs”; they are
        never plotted on the same axis without conversion.
      </p>
    </Modal>
  );
}
