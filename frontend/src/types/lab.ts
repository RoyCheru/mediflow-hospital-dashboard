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
  better_direction?: "none" | "lower" | "higher" | "band";
  needs_formula?: boolean;
  visibility: "printed" | "hidden";
  /** LAB-11: approved alternative units, each with an explicit factor into `unit`. */
  alternate_units?: AlternateUnit[];
  is_active: boolean;
  ranges: LabRange[];
  formula: LabFormula | null;
};

export type AlternateUnit = { unit: string; factor: number; offset: number };
export type Differential = { codes: string[]; total: number; tolerance: number };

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
  display_order?: number;
  workflow_status: WorkflowStatus;
  current_version_number: number | null;
  has_approved_version: boolean;
  /** Approved, active and linked to a priced service (UAT POT-1). */
  orderable: boolean;
  priced: boolean;
  needs_price: boolean;
  seeded: boolean;
  seed_untouched: boolean;
  source_note: string | null;
  department: { id: string; name: string } | null;
  updated_at: string | null;
  range_required: boolean;
  loinc_pending: boolean;
  validation?: Validation;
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
  specimen_type?: { id: string; name: string; container: string | null } | null;
  differential?: Differential | null;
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
  /** LAB-11: percentages that must add up (for example a CBC differential). */
  differential?: Differential | null;
  parameters: LabParameter[];
  rules: LabRule[];
  validation: Validation;
};

export type LabPanelDetail = LabPanelSummary & {
  rules: LabRule[];
  validation: Validation;
  billing_service?: import("@/types/api").Service | null;
};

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
  calculation?: {
    status: CalculationStatus;
    value?: number;
    reason?: string;
    missing?: string[];
  };
};

export type PreviewResult = {
  parameters: PreviewRow[];
  interpretations: { text: string; severity: string }[];
  source: "draft" | "approved";
  version_number: number | null;
};

export type ApprovalItem = CatalogItem & { validation: Validation; changes: Change[] | null };

// --- Catalog bulk import/export, approval and price linking ---------------------------------

export type BulkSheetCounts = {
  new: number;
  changed: number;
  unchanged: number;
  errors: number;
  warnings: number;
};

export type BulkImportIssue = {
  sheet: string;
  row: number;
  column: string;
  message: string;
};

export type BulkImportChange = {
  sheet: string;
  row: number;
  kind: string;
  code: string;
  action: string;
  service?: string;
  price_minor?: number;
};

export type BulkImportPreview = {
  file_name: string;
  sha256: string;
  counts: BulkSheetCounts;
  sheets?: Record<string, BulkSheetCounts>;
  errors: BulkImportIssue[];
  warnings: BulkImportIssue[];
  changes: BulkImportChange[];
};

export type BulkImportApplied = {
  created?: { kind: string; code: string; id: string }[];
  updated?: {
    kind: string;
    code: string;
    id: string;
    approved_version: number | null;
    working_status: string;
  }[];
  created_draft_versions?: {
    kind: string;
    code: string;
    id: string;
    approved_version?: number | null;
    working_status?: string;
  }[];
  created_services?: { id: string; name: string; code: string; department_id: string }[];
  created_prices?: { service_id: string; amount_minor: number; effective_from: string }[];
  linked?: { kind: string; code: string; service_id: string }[];
};

export type BulkImportResult = BulkImportPreview & { applied: BulkImportApplied };

export type BulkApproveResult = {
  approved: { kind: string; id: string; code: string; version: number }[];
  skipped: { kind?: string; id?: string; code?: string; reason: string }[];
};

export type LabSettings = {
  require_separate_verifier: boolean;
  ldl_method: string;
  /** LAB-13: minutes before an unacknowledged critical result escalates. */
  critical_escalation_minutes: number;
};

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
  pregnancy_status: PregnancyStatus | "not_applicable" | null;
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
  // Phase 3: what clinicians may see (release snapshots only).
  result_state: ResultState;
  released_at: string | null;
  results: ReleasedResult[];
  critical_alert: {
    id: string;
    acknowledged_at: string | null;
    acknowledged_by: string | null;
  } | null;
  results_entered_at?: string | null;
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

export type LabReport = {
  id: string;
  order_id: string;
  patient_id: string;
  version_number: number;
  reference: string;
  verification_code: string;
  kind: "original" | "amended";
  amended: boolean;
  supersedes: string | null;
  released_at: string;
  generated_at: string | null;
  page_count: number;
  sha256: string;
  byte_size: number;
  has_sensitive: boolean;
};

export type LabReportShare = {
  id: string;
  report_id: string;
  shared_at: string;
  shared_by: string | null;
  on_behalf: boolean;
  reason: string | null;
  comment: string | null;
  sensitive_item_ids: string[];
  critical_confirmed: boolean;
  auto_amendment: boolean;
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
  /** Set while a covering-doctor delegation lets this doctor act for the order. */
  covering_for?: string | null;
  covers_delegator_id?: string | null;
  reviewed_at?: string | null;
  reviewed_by?: string | null;
  reviewed_on_behalf_of_id?: string | null;
  review_note?: string | null;
  priority: "routine" | "stat";
  status: LabOrderStatus;
  clinical_notes: string | null;
  /** Set by the ordering doctor for female patients aged 12 to 55 (UAT round 2). */
  pregnancy: {
    status: PregnancyStatus | "not_applicable" | null;
    applicable: boolean;
    required: boolean | null;
  };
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
  report: LabReport | null;
  share: LabReportShare | null;
};

export type ProcessingRow = LabSpecimen & {
  items: { id: string; name: string; status: LabItemStatus; return_reason: string | null }[];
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
  /** Has a pregnancy-specific range or a formula reading `pregnant` (UAT round 2). */
  pregnancy_sensitive?: boolean;
};

export type PregnancyStatus = "yes" | "no" | "unknown";

/** The doctor dashboard's "Lab results": released results of the doctor's own orders. */
export type RecentLabResult = {
  order_id: string;
  order_reference: string;
  visit_id: string;
  patient_id: string;
  patient_name: string;
  patient_number: string | null;
  tests: string[];
  /** Counts per flag group: critical, abnormal, normal (absent when zero). */
  flags: Partial<Record<"critical" | "abnormal" | "normal", number>>;
  released_at: string;
  unacknowledged_critical: boolean;
  /** Set when this doctor is actively covering the ordering doctor's work. */
  covering_for?: string | null;
  is_covering?: boolean;
};

// --- Phase 3: results, verification, release (LAB-10..14) -------------------------------

export type ResultState =
  "pending" | "in_lab" | "awaiting_verification" | "released" | "amended" | "cancelled";
export type ResultFlag =
  "normal" | "low" | "high" | "critical_low" | "critical_high" | "abnormal" | "none";

export type AppliedRange = {
  low: number | null;
  high: number | null;
  critical_low?: number | null;
  critical_high?: number | null;
  normal_text: string | null;
  text: string | null;
  sex?: string | null;
  condition?: string | null;
  age_unit?: string | null;
  age_low_value?: number | null;
  age_high_value?: number | null;
};

/** "awaiting_inputs": an input or a patient value (sex, age) is missing or unknown. */
export type CalculationStatus = "ok" | "not_calculable" | "awaiting_inputs";

export type Calculation = {
  status: CalculationStatus;
  reason: string | null;
  missing?: string[] | null;
  formula_version?: number | null;
  method?: string | null;
  inputs?: string[];
  settings_used?: Record<string, number | null> | null;
  lot?: { analyzer: string; reagent_lot: string; isi: number; mean_normal_pt: number } | null;
};

/** LAB-14: the immutable snapshot stored at release; what clinicians see. */
export type ReleasedResult = {
  parameter: { code: string; name: string; result_type: string; display_order: number };
  value: number | string | null;
  display_value: string | null;
  unit: string | null;
  not_performed_reason: string | null;
  flag: ResultFlag;
  range: AppliedRange | null;
  critical: { low: number | null; high: number | null } | null;
  catalog: { version_number: number; test_name: string };
  formula: Calculation | null;
  interpretation: string | null;
  item_interpretation: string | null;
  technician_comment: string | null;
  item_comment: string | null;
  performed_by: { id: string; name: string | null } | null;
  verified_by: { id: string; name: string | null } | null;
  released_at: string;
  self_verified: boolean;
  version_number?: number;
  amendment?: {
    id: string;
    reason_code: string;
    reason: string;
    from_version: number;
  } | null;
};

export type WorksheetRow = {
  code: string;
  name: string;
  result_type: LabResultType;
  unit: string | null;
  alternate_units: AlternateUnit[];
  decimals: number;
  value_set: ValueOption[] | null;
  visibility: "printed" | "hidden";
  required: boolean;
  plausibility_low: number | null;
  plausibility_high: number | null;
  delta_rule: { mode: string; value: number; window_hours: number | null } | null;
  formula: { version: number; method: string | null; inputs: string[] } | null;
  result_id: string | null;
  status?: string;
  value: number | string | null;
  display_value: string | null;
  entered_value?: number | null;
  entered_unit?: string | null;
  not_performed_reason?: string | null;
  flag: ResultFlag;
  range_status: string | null;
  /** What the range waits for (for example "pregnancy status"). */
  range_missing?: string[] | null;
  range: AppliedRange | null;
  calculation: Calculation | null;
  interpretation_system?: string | null;
  interpretation_text?: string | null;
  technician_comment?: string | null;
  plausibility_override_reason?: string | null;
  plausibility_override_by?: string | null;
  delta_failed?: boolean;
  delta_previous?: {
    value: number;
    unit: string | null;
    released_at: string;
    change: number | null;
    mode: string;
    limit: number;
  } | null;
  delta_acknowledged_at?: string | null;
  delta_acknowledged_by?: string | null;
  performed_by?: string | null;
  performed_at?: string | null;
};

export type ItemFlags = {
  critical: boolean;
  abnormal: boolean;
  delta: boolean;
  plausibility: boolean;
  resubmitted: boolean;
};

export type CriticalCommunication = {
  id: string;
  notified_name: string;
  notified_role: string;
  notified_at: string;
  method: "phone" | "in_person" | "secure_message";
  read_back_confirmed: boolean;
  recorded_by: string | null;
  note: string | null;
};

export type ResultAttachment = {
  id: string;
  file_name: string;
  content_type: string;
  byte_size: number;
  uploaded_by: string | null;
  created_at: string;
  result_id: string | null;
};

export type Worksheet = {
  item: {
    id: string;
    code: string;
    name: string;
    is_sensitive: boolean;
    status: LabItemStatus;
    version_number: number;
    technician_comment: string | null;
    interpretation_system: string | null;
    interpretation_text: string | null;
    results_entered_at: string | null;
    submitted_by: string | null;
    return_count: number;
    return_reason: string | null;
    returned_at: string | null;
    returned_by: string | null;
    verified_at: string | null;
    verified_by: string | null;
    released_at: string | null;
    self_verified: boolean;
  };
  order: {
    id: string;
    reference: string;
    priority: "routine" | "stat";
    clinical_notes: string | null;
    ordering_doctor: string | null;
    visit_id: string;
  };
  patient: {
    name: string;
    patient_number: string | null;
    sex: string;
    age_years: number | null;
    date_of_birth: string | null;
    pregnancy_status: PregnancyStatus | "not_applicable";
  };
  specimen: {
    id: string;
    accession_id: string | null;
    specimen_type: string;
    collected_at: string | null;
    received_at: string | null;
  } | null;
  rows: WorksheetRow[];
  differential: {
    codes: string[];
    expected: number;
    tolerance: number;
    sum: number;
    complete: boolean;
    skipped: string[];
    ok: boolean | null;
  } | null;
  flags: ItemFlags;
  communications: CriticalCommunication[];
  communication_required: boolean;
  attachments: ResultAttachment[];
  separation: { require_separate_verifier: boolean; you_performed: boolean };
  can_enter: boolean;
  can_verify: boolean;
  can_communicate: boolean;
  amendment?: LabAmendment;
};

export type ResultEntry = {
  code: string;
  value?: number | string | null;
  unit?: string | null;
  not_performed_reason?: string | null;
  plausibility_reason?: string;
  acknowledge_delta?: boolean;
  interpretation_text?: string | null;
  technician_comment?: string | null;
};

type QueueBase = {
  item_id: string;
  order_id: string;
  order_reference: string;
  priority: "routine" | "stat";
  test_name: string;
  is_sensitive: boolean;
  patient_name: string;
  patient_number: string | null;
  accession_id: string | null;
  specimen_type: string;
};

export type VerificationRow = QueueBase & {
  technician: string | null;
  submitted_at: string | null;
  flags: ItemFlags;
  communication_recorded: boolean | null;
  amendment_id?: string | null;
  amendment_version?: number;
  amendment_reason?: string;
};

export type CompletedRow = QueueBase & {
  released_at: string;
  verified_by: string | null;
  self_verified: boolean;
  amended: boolean;
  critical: boolean;
  acknowledged_at: string | null;
  report: LabReport | null;
  share: LabReportShare | null;
};

export type AmendmentReason = { code: string; label: string };

export type LabAmendment = {
  id: string;
  item_id: string;
  test_name: string | null;
  patient_name: string | null;
  from_version: number;
  to_version: number;
  reason_code: string;
  reason_label: string | null;
  reason: string;
  status: "draft" | "submitted" | "verified" | "cancelled";
  started_by: string | null;
  started_at: string | null;
  submitted_by: string | null;
  submitted_at: string | null;
  verified_by: string | null;
  verified_at: string | null;
  cancelled_by: string | null;
  cancelled_at: string | null;
  cancel_reason: string | null;
};

export type ResultVersion = {
  version_number: number;
  amendment: LabAmendment | null;
  released_at: string;
  verified_by: string | null;
  self_verified: boolean;
  results: ReleasedResult[];
};

export type EscalationHistoryRow = {
  id: string;
  level: number;
  recipient_user_id: string | null;
  recipient_name: string | null;
  recipient_rule: string | null;
  channels: string[];
  notified_at: string;
  outcome: string;
  error: string | null;
};

export type CriticalAlert = {
  id: string;
  item_id: string;
  order_id: string;
  visit_id: string;
  order_reference: string;
  test_name: string;
  is_sensitive: boolean;
  patient_name: string;
  patient_number: string | null;
  ordering_doctor: string | null;
  ordering_doctor_id: string | null;
  covering_for?: string | null;
  is_covering?: boolean;
  released_at: string;
  age_minutes: number;
  current_level: number;
  current_recipient: string | null;
  current_recipient_id: string | null;
  delivery_state: "pending" | "delivered" | "failed" | "not_reached" | string;
  last_notified_at: string | null;
  escalated_at: string | null;
  escalated_to: string[];
  acknowledged_at: string | null;
  acknowledged_by: string | null;
  acknowledged_by_id: string | null;
  acknowledged_on_behalf: boolean;
  acknowledged_on_behalf_of: string | null;
  acknowledged_on_behalf_of_name: string | null;
  action_taken: string | null;
  acknowledgment_note: string | null;
  previous_alert_id: string | null;
  escalation_history: EscalationHistoryRow[];
};

export type DoctorDelegation = {
  id: string;
  delegator_id: string;
  delegator_name: string | null;
  delegate_id: string;
  delegate_name: string | null;
  start_at: string;
  end_at: string;
  reason: string;
  lab_results_and_alerts: boolean;
  include_sensitive_results: boolean;
  created_by_id: string;
  created_by: string | null;
  created_at: string | null;
  status: "scheduled" | "active" | "ended" | "revoked";
  active: boolean;
  revoked_by_id: string | null;
  revoked_by: string | null;
  revoked_at: string | null;
  revoke_reason: string | null;
};

export type DelegationCandidate = {
  user_id: string;
  doctor_id: string;
  name: string;
  department_id: string | null;
  department: string | null;
  specialty: string | null;
};

export type EscalationChannel = "in_app" | "whatsapp" | "sms";

export type EscalationLevel = {
  level: number;
  recipient_rule: string;
  timeout_minutes: number | null;
  channels: EscalationChannel[];
};

export type EscalationSettings = {
  levels: EscalationLevel[];
  is_default: boolean;
  require_action_note: boolean;
  repeat_interval_minutes: number | null;
  unreviewed_overdue_minutes: number | null;
  warning: string | null;
  critical_escalation_minutes: number;
};

export type UnreviewedResult = {
  order_id: string;
  order_reference: string;
  visit_id: string;
  patient_id: string;
  patient_name: string;
  patient_number: string | null;
  ordering_doctor: string | null;
  ordering_doctor_id: string | null;
  covering_for: string | null;
  is_covering: boolean;
  tests: string[];
  flags: Partial<Record<"critical" | "abnormal" | "normal", number>>;
  released_at: string;
  age_minutes: number;
  age_hours: number;
  sensitive_locked: boolean;
  overdue: boolean;
  overdue_threshold_minutes: number | null;
  reviewed_at: string | null;
};

export type AwaitingReviewResponse = {
  items: UnreviewedResult[];
  overdue_threshold_minutes: number | null;
};

export type OverdueReviewItem = {
  order_id: string;
  order_reference: string;
  patient_id: string;
  patient_name: string;
  patient_number: string | null;
  ordering_doctor: string | null;
  ordering_doctor_id: string | null;
  tests: string[];
  released_at: string;
  age_minutes: number;
  age_hours: number;
  overdue_threshold_minutes: number | null;
};

export type PatientLabReport = {
  report_id: string;
  order_id: string;
  order_reference: string;
  version_number: number;
  report_reference: string;
  kind: "original" | "amended";
  amended: boolean;
  current: boolean;
  superseded: boolean;
  tests: string[];
  doctor: string | null;
  comment: string | null;
  released_at: string;
  generated_at: string | null;
  download_path: string;
};
