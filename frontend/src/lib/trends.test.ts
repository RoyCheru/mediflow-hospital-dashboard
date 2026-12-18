import { describe, expect, it } from "vitest";
import { chartRows, markerLabels, seriesMarkers } from "./trends";
import type { TrendMeasurement, TrendPoint } from "@/types/trends";

function point(overrides: Partial<TrendPoint> = {}): TrendPoint {
  return {
    id: "p1",
    value: 7,
    value_text: null,
    unit: "%",
    unit_differs: false,
    observed_at: "2026-01-01T09:00:00+00:00",
    flag: "normal",
    flag_label: "Normal",
    range: null,
    range_text: null,
    source: "external",
    visit_id: "visit-1",
    recorded_by: "Dr One",
    verified_by: "Dr Two",
    status: "final",
    amended: false,
    sensitive: false,
    change_marker: null,
    ...overrides,
  };
}

function measurement(overrides: Partial<TrendMeasurement> = {}): TrendMeasurement {
  const first = point();
  const second = point({ id: "p2", observed_at: "2026-02-01T09:00:00+00:00", value: 6.5 });
  return {
    measurement_code: "HBA1C",
    display_name: "HbA1c",
    unit: "%",
    latest: second,
    series: [first, second],
    comparable_series: [first, second],
    target: { low: 4, high: 7, origin: "panel", reason: null },
    at_target: true,
    change: {
      value: -0.5,
      elapsed_days: 31,
      previous_value: 7,
      previous_at: first.observed_at,
    },
    change_reason: null,
    direction: "improving",
    direction_reason: null,
    next_due: null,
    overdue: false,
    never_recorded: false,
    better_direction: "lower",
    threshold: 0.5,
    threshold_unit: "%",
    gestational_age: null,
    ...overrides,
  };
}

describe("trend markers", () => {
  it("labels comparability and sensitivity markers", () => {
    expect(
      markerLabels(
        point({
          sensitive: true,
          unit_differs: true,
          change_marker: {
            unit_changed: true,
            range_changed: true,
            method_changed: false,
            catalog_changed: true,
          },
        }),
      ),
    ).toEqual([
      "Unit changed",
      "Reference range changed",
      "Catalog version changed",
      "Unit differs from panel",
      "Sensitive",
    ]);
    expect(markerLabels(point())).toEqual([]);
  });

  it("lists only points that carry a marker", () => {
    const marked = point({
      id: "p2",
      change_marker: {
        unit_changed: true,
        range_changed: false,
        method_changed: false,
        catalog_changed: false,
      },
    });
    const rows = seriesMarkers(measurement({ series: [point(), marked] }));
    expect(rows).toHaveLength(1);
    expect(rows[0]?.point.id).toBe("p2");
    expect(rows[0]?.labels).toEqual(["Unit changed"]);
  });
});

describe("chartRows", () => {
  it("plots only the comparable same-unit series", () => {
    const old = point({ id: "old", observed_at: "2026-01-01T09:00:00+00:00", unit: "mmol/L" });
    const latest = point({ id: "new", observed_at: "2026-02-01T09:00:00+00:00", unit: "mg/dL" });
    const rows = chartRows(measurement({ series: [old, latest], comparable_series: [latest] }));
    expect(rows.map((row) => row.point.id)).toEqual(["new"]);
  });

  it("plots gestational weeks when a pregnancy is supplied", () => {
    const row = chartRows(
      measurement({ series: [point()], comparable_series: [point()] }),
      undefined,
      {
        id: "preg",
        patient_id: "patient",
        last_menstrual_period: "2026-01-01",
        estimated_due_date: "2026-10-08",
        status: "active",
        gestational_age: null,
        recorded_by: null,
        ended_at: null,
        note: null,
      },
    )[0];
    expect(row?.x).toBeCloseTo(9 / (7 * 24), 5);
    expect(row?.date).toBe("2026-01-01T09:00:00+00:00");
  });
});
