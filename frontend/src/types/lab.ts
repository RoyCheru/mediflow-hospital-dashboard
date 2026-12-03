/** Laboratory catalog types (LAB-1 to LAB-5). */

export type LabResultType =
  "numeric" | "coded" | "semi_quantitative" | "titre" | "text" | "calculated";
export type LoincStatus = "pending" | "mapped" | "ambiguous" | "manual";
export type WorkflowStatus = "draft" | "pending_approval" | "approved";

export type ValueOption = { value: string; normal: boolean };

export type LabRange = {
  id: string;
  parameter_id: string;
  sex: "any" | "male" | "female";
  age_unit: "days" | "months" | "years";
  age_low_value: number;
  age_high_value: number | null;
  age_low_days: number;
  age_high_days: number | null;
  condition: string | null;
  low: number | null;
  high: number | null;
  critical_low: number | null;
  critical_high: number | null;
  normal_text: string | null;
  valid_from: string | null;
  status: "draft" | "approved";
  source_note: string | null;
  approved_at: string | null;
  is_active: boolean;
};

export type FormulaTestCase = {
  id: string;
  description: string | null;
  inputs: Record<string, unknown>;
  expected: number | null;
  tolerance: number;
};

export type LabFormula = {
  id: string;
  parameter_id: string;
  method: string | null;
  expression: string;
  inputs: string[];
  applicability: string | null;
  applicability_message: string | null;
  required_settings: string[];
  output_unit: string | null;
  output_decimals: number;
  version: number;
  status: "draft" | "approved";
  test_cases: FormulaTestCase[];
};

export type LabParameter = {
  id: string;
  test_id: string;
  code: string;
  name: string;
  unit: string | null;
  ucum: string | null;
  decimals: number;
  display_order: number;
  result_type: LabResultType;
  value_set: ValueOption[] | null;
  loinc_code: string | null;
  loinc_status: LoincStatus;
  loinc_hint: Record<string, string> | null;
  plausibility_low: number | null;
  plausibility_high: number | null;
  delta_mode: "percent" | "absolute" | null;
  delta_value: number | null;
  delta_window_hours: number | null;
  visibility: "printed" | "hidden";
  is_active: boolean;
  ranges: LabRange[];
  formula: LabFormula | null;
};

export type LabRule = {
  id: string;
  rule_order: number;
  condition: string;
  text: string;
  severity: "info" | "abnormal" | "critical";
  is_active: boolean;
};

export type Validation = { errors: string[]; warnings: string[] };

type CatalogBase = {
  id: string;
  code: string;
  name: string;
  description: string | null;
  is_active: boolean;
  is_sensitive: boolean;
  loinc_code: string | null;
  loinc_status: LoincStatus;
  loinc_hint: Record<string, string> | null;
  workflow_status: WorkflowStatus;
  current_version_number: number | null;
  has_approved_version: boolean;
  orderable: boolean;
  seeded: boolean;
  seed_untouched: boolean;
  source_note: string | null;
  department: { id: string; name: string } | null;
  updated_at: string | null;
  range_required: boolean;
  loinc_pending: boolean;
};

export type LabTestSummary = CatalogBase & {
  kind: "test";
  short_code: string | null;
  specimen_type: { id: string; name: string; container: string | null } | null;
  alternate_specimens: string[];
  tat_routine_minutes: number | null;
  tat_stat_minutes: number | null;
  patient_preparation: string | null;
  parameter_count: number;
};

export type LabPanelSummary = CatalogBase & {
  kind: "panel";
  members: {
    test_id: string;
    code: string;
    name: string;
    display_order: number;
    has_approved_version: boolean;
  }[];
};

export type CatalogItem = LabTestSummary | LabPanelSummary;

export type LabTestDetail = LabTestSummary & {
  /** LAB-6: the priced service that bills this test (admin sets it). */
  billing_service?: import("@/types/api").Service | null;
  parameters: LabParameter[];
  rules: LabRule[];
  validation: Validation;
};

export type LabPanelDetail = LabPanelSummary & { rules: LabRule[]; validation: Validation };

export type LabReferenceData = {
  departments: { id: string; code: string; name: string; is_active: boolean }[];
  specimen_types: { id: string; code: string; name: string; container: string | null }[];
  units: { code: string; ucum: string | null; description: string | null }[];
  conversions: {
    analyte: string;
    from_unit: string;
    to_unit: string;
    factor: number;
    offset: number;
  }[];
  result_types: LabResultType[];
  formula_settings: string[];
};

export type Change = { path: string; before: unknown; after: unknown };

export type LabVersion = {
  id: string;
  item_type: "test" | "panel";
  item_id: string;
  version_number: number;
  approved_by: string | null;
  approved_at: string | null;
  note: string | null;
};

export type VersionHistory = {
  versions: LabVersion[];
  draft_changes: Change[];
  workflow_status: WorkflowStatus;
};

export type PreviewRow = {
  code: string;
  name: string;
  unit: string | null;
  value: number | string | null;
  flag: string;
  range_status: "found" | "no_range" | "ambiguous";
  range: Partial<LabRange> | null;
  plausible: boolean;
  visibility: string;
  calculation?: { status: "ok" | "not_calculable"; value?: number; reason?: string };
};

export type PreviewResult = {
  parameters: PreviewRow[];
  interpretations: { text: string; severity: string }[];
  source: "draft" | "approved";
  version_number: number | null;
};

export type ApprovalItem = CatalogItem & { validation: Validation; changes: Change[] | null };

export type LabSettings = { require_separate_verifier: boolean; ldl_method: string };

export type CoagCalibration = {
  id: string;
  analyzer: string;
  reagent: string | null;
  reagent_lot: string;
  isi: number;
  mean_normal_pt: number;
  is_active: boolean;
  created_at: string | null;
};

export type LoincTerm = {
  loinc_num: string;
  long_common_name: string | null;
  component: string | null;
  property: string | null;
  time_aspect: string | null;
  system: string | null;
  scale: string | null;
  method: string | null;
  status: string | null;
};

export type LoincStatusInfo = {
  imported: boolean;
  term_count: number;
  version: string | null;
  imported_at: string | null;
  excluded_copyright_rows: number | null;
  item_counts: Record<LoincStatus, number>;
  notice: string;
};

export type DoctorLabItem = {
  id: string;
  kind: "test" | "panel";
  code: string;
  name: string;
  department: string | null;
  specimen_type: string | null;
  tat_routine_minutes: number | null;
  tat_stat_minutes: number | null;
  is_sensitive: boolean;
  version_number: number | null;
};

// --- Phase 2: orders, specimens, worklist (LAB-6..9, LAB-18) --------------------------

export type LabItemStatus =
  | "ordered"
  | "cleared_for_lab"
  | "sample_collected"
  | "sample_received"
  | "in_processing"
  | "results_entered"
  | "verified"
  | "amended"
  | "cancelled";
export type LabOrderStatus = "draft" | LabItemStatus;
export type LabClearance = "not_cleared" | "cleared" | "exempt" | "override";
export type SpecimenStatus =
  "awaiting_collection" | "collected" | "received" | "in_processing" | "rejected" | "cancelled";

export type LabOrderItem = {
  id: string;
  test_id: string | null;
  code: string | null;
  name: string;
  is_sensitive: boolean;
  version_number: number;
  panel_id: string | null;
  specimen_type: string;
  specimen_id: string | null;
  status: LabItemStatus;
  status_changed_at: string | null;
  cleared_at: string | null;
  collected_at: string | null;
  received_at: string | null;
  processing_at: string | null;
  cancel_reason: string | null;
  cancelled_at: string | null;
};

export type LabSpecimen = {
  id: string;
  order_id: string;
  accession_id: string | null;
  specimen_type: string;
  specimen_type_code: string;
  container: string | null;
  status: SpecimenStatus;
  collected_by: string | null;
  collected_at: string | null;
  received_by: string | null;
  received_at: string | null;
  processing_at: string | null;
  rejection_code: string | null;
  rejection_reason: string | null;
  rejected_at: string | null;
  recollection_of: string | null;
  created_at: string | null;
  tests: string[];
};

export type LabOrder = {
  id: string;
  reference: string;
  visit_id: string;
  patient_id: string;
  patient_name: string | null;
  patient_number: string | null;
  ordering_doctor_id: string;
  ordering_doctor: string | null;
  priority: "routine" | "stat";
  status: LabOrderStatus;
  clinical_notes: string | null;
  signed_at: string | null;
  created_at: string | null;
  clearance: LabClearance;
  clearance_reason: string | null;
  cleared_at: string | null;
  locked: boolean;
  lock_reason: string | null;
  override_by: string | null;
  override_justification: string | null;
  cancel_reason: string | null;
  cancelled_at: string | null;
  invoice: {
    id: string;
    invoice_number: string | null;
    status: string;
    total_minor: number;
    balance_minor: number;
    currency: string;
  } | null;
  items: LabOrderItem[];
  specimens: LabSpecimen[];
};

export type ProcessingRow = LabSpecimen & {
  priority: "routine" | "stat";
  order_reference: string;
  patient_name: string;
  patient_number: string | null;
  signed_at: string | null;
};

export type WorklistSummary = {
  stat: number;
  awaiting_collection: number;
  in_processing: number;
  pending_verification: number;
  critical_alerts: number;
};

export type SpecimenLabel = {
  accession_id: string;
  barcode: string;
  patient_name: string;
  patient_number: string | null;
  date_of_birth: string | null;
  sex: string | null;
  specimen_type: string;
  container: string | null;
  collected_at: string | null;
  collected_at_local: string | null;
};

export type OrderableItem = {
  id: string;
  kind: "test" | "panel";
  code: string;
  name: string;
  department: string | null;
  specimen_type: string | null;
  tat_routine_minutes: number | null;
  tat_stat_minutes: number | null;
  is_sensitive: boolean;
  patient_preparation: string | null;
  version_number: number | null;
  loinc_code?: string | null;
};
