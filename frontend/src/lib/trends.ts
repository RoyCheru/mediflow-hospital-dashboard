import type { PregnancyRecord, TrendMeasurement, TrendPoint } from "@/types/trends";

export type TrendChartRow = {
  x: number;
  date: string;
  value?: number;
  pair?: number;
  point: TrendPoint;
  pairPoint?: TrendPoint;
};

export function markerLabels(point: TrendPoint | null | undefined): string[] {
  if (!point) return [];
  const labels: string[] = [];
  const marker = point.change_marker;
  if (marker?.unit_changed) labels.push("Unit changed");
  if (marker?.range_changed) labels.push("Reference range changed");
  if (marker?.method_changed) labels.push("Method changed");
  if (marker?.catalog_changed) labels.push("Catalog version changed");
  if (point.unit_differs || marker?.unit_differs) labels.push("Unit differs from panel");
  if (point.sensitive) labels.push("Sensitive");
  if (point.amended) labels.push("Amended");
  return labels;
}

export function formatPointValue(point: TrendPoint): string {
  if (point.value != null) return String(point.value);
  return point.value_text ?? "—";
}

export function seriesMarkers(measurement: TrendMeasurement) {
  return measurement.series
    .map((point) => ({ point, labels: markerLabels(point) }))
    .filter((item) => item.labels.length > 0);
}

export function chartRows(
  measurement: TrendMeasurement,
  pair?: TrendMeasurement,
  pregnancy?: PregnancyRecord | null,
): TrendChartRow[] {
  const byTime = new Map<string, TrendChartRow>();
  const lmp = pregnancy?.last_menstrual_period
    ? new Date(`${pregnancy.last_menstrual_period}T00:00:00Z`)
    : null;
  const primary = measurement.comparable_series ?? measurement.series;
  for (const point of primary) {
    if (point.value == null) continue;
    const date = new Date(point.observed_at);
    const x = lmp ? (date.getTime() - lmp.getTime()) / (7 * 24 * 3600 * 1000) : date.getTime();
    byTime.set(point.observed_at, {
      x,
      date: point.observed_at,
      value: point.value,
      point,
    });
  }
  const pairSeries = pair?.comparable_series ?? pair?.series ?? [];
  for (const point of pairSeries) {
    if (point.value == null) continue;
    const existing = byTime.get(point.observed_at);
    if (existing) {
      existing.pair = point.value;
      existing.pairPoint = point;
    }
  }
  return [...byTime.values()].sort((a, b) => a.x - b.x);
}
