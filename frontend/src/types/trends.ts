export type PatientCondition = {
  id: string;
  patient_id: string;
  name: string;
  code: string | null;
  status: "active" | "resolved";
  onset_date: string | null;
  recorded_by: string | null;
  resolved_at: string | null;
  created_at: string | null;
};

export type TrendPoint = {
  id: string;
  value: number | null;
  value_text: string | null;
  unit: string | null;
  unit_differs: boolean;
  observed_at: string;
  flag: string | null;
  flag_label: string | null;
  range: Record<string, unknown> | null;
  range_text: string | null;
  source: string;
  visit_id: string | null;
  recorded_by: string | null;
  verified_by: string | null;
  status: string;
  amended: boolean;
  sensitive: boolean;
  change_marker: {
    unit_changed: boolean;
    range_changed: boolean;
    method_changed: boolean;
    catalog_changed: boolean;
    unit_differs?: boolean;
  } | null;
};

export type TrendTarget = {
  low: number | null;
  high: number | null;
  origin: "patient" | "panel" | "none";
  reason: string | null;
};

export type TrendMeasurement = {
  measurement_code: string;
  display_name: string;
  unit: string | null;
  latest: TrendPoint | null;
  series: TrendPoint[];
  comparable_series: TrendPoint[];
  target: TrendTarget;
  at_target: boolean | null;
  change: {
    value: number;
    elapsed_days: number | null;
    previous_value: number;
    previous_at: string;
  } | null;
  change_reason: string | null;
  direction: "improving" | "worsening" | "stable" | null;
  direction_reason: string | null;
  next_due: string | null;
  overdue: boolean;
  never_recorded: boolean;
  better_direction: "lower" | "higher" | "band" | "none";
  threshold: number | null;
  threshold_unit: string | null;
  gestational_age: { weeks: number; days: number; total_days: number; label: string } | null;
};

export type MonitoringPanelItem = {
  id: string;
  measurement_code: string;
  display_name: string;
  unit: string | null;
  display_order: number;
  better_direction: "lower" | "higher" | "band" | "none";
  target_low: number | null;
  target_high: number | null;
  interval_at_target_days: number | null;
  interval_not_at_target_days: number | null;
  meaningful_change_threshold: number | null;
  threshold_unit: string | null;
  applies_from_gestational_week: number | null;
  source_note: string | null;
};

export type MonitoringPanel = {
  id: string;
  code: string;
  name: string;
  condition_code: string;
  condition_name: string;
  version: number;
  status: "draft" | "approved" | "superseded";
  source_note: string;
  approved_by: string | null;
  approved_at: string | null;
  supersedes_id: string | null;
  items: MonitoringPanelItem[];
};

export type TrendPendingPanel = Omit<MonitoringPanel, "items">;

export type TrendPanel = { panel: MonitoringPanel; measurements: TrendMeasurement[] };

export type PregnancyRecord = {
  id: string;
  patient_id: string;
  last_menstrual_period: string | null;
  estimated_due_date: string | null;
  status: "active" | "delivered" | "ended";
  gestational_age: { weeks: number; days: number; total_days: number; label: string } | null;
  recorded_by: string | null;
  ended_at: string | null;
  note: string | null;
};

export type ClinicalEvent = {
  id: string;
  patient_id: string;
  type:
    "visit" | "medication_start" | "medication_change" | "medication_stop" | "diagnosis" | "other";
  text: string;
  date: string;
  visit_id: string | null;
  recorded_by: string | null;
};

export type TrendsResponse = {
  patient_id: string;
  conditions: PatientCondition[];
  pregnancies: PregnancyRecord[];
  active_pregnancy: PregnancyRecord | null;
  panels: TrendPanel[];
  pending_panels: TrendPendingPanel[];
  all_measurements: TrendMeasurement[];
  events: ClinicalEvent[];
};

export type MonitoringDue = {
  patient_id: string;
  patient_name: string;
  patient_number: string | null;
  measurement_code: string;
  display_name: string;
  days_overdue: number;
  next_due: string;
  latest: TrendPoint | null;
};

export type TrendSettings = {
  clinical_reviewer: { id: string; name: string } | null;
  ai_summary_enabled: boolean;
};
