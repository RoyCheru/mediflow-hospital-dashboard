export type Role =
  | "ADMIN"
  | "DOCTOR"
  | "RECEPTIONIST"
  | "CASHIER"
  | "PATIENT"
  | "PHARMACIST"
  | "LAB_TECHNICIAN"
  | "SENIOR_LAB_TECHNOLOGIST"
  | "LAB_MANAGER";
export type UserStatus = "ACTIVE" | "INACTIVE" | "SUSPENDED" | "PENDING_VERIFICATION";

export type AuthUser = {
  id: string;
  email: string | null;
  phone: string | null;
  first_name: string | null;
  last_name: string | null;
  full_name: string;
  role: Role;
  status: UserStatus;
  email_verified: boolean;
  phone_verified: boolean;
  patient_id: string | null;
  doctor_id: string | null;
};

export type AuthTokens = {
  access_token: string;
  refresh_token: string;
  token_type: "Bearer";
  expires_in: number;
  user: AuthUser;
};

export type PatientRegistrationResult = Patient & {
  verification_token?: string | null;
};

export type PasswordResetRequestResult = {
  message: string;
  reset_token?: string | null;
};

export type PaginationMeta = {
  page: number;
  per_page: number;
  page_size: number;
  total: number;
  pages: number;
};

export type Paginated<T> = {
  items: T[];
  meta: PaginationMeta;
  /** Set when the list was narrowed by a quick date range (APT-11). */
  range?: string | null;
  date_from?: string | null;
  date_to?: string | null;
};

/** Today's appointments per status, cancelled left out (APT-11). */
export type TodayCounts = {
  SCHEDULED: number;
  CHECKED_IN: number;
  IN_CONSULTATION: number;
  COMPLETED: number;
  NO_SHOW: number;
  total: number;
};

export type ListParams = {
  page?: number | undefined;
  page_size?: number | undefined;
  sort?: string | undefined;
  q?: string | undefined;
  [key: string]: string | number | boolean | undefined;
};

export type DashboardChange = { value: number; change_pct: number | null };
export type DashboardMoneyChange = { value_minor: number; change_pct: number | null };

export type DashboardRevenueMonth = {
  month: string;
  total_minor: number;
  [method: string]: string | number;
};

export type DashboardSummary = {
  as_of: string;
  stats: {
    total_patients: DashboardChange;
    appointments_today: DashboardChange;
    revenue_month_minor: DashboardMoneyChange;
    pending_claims: DashboardChange;
    pending_voids: { value: number };
    pending_refunds: { value: number };
  };
  revenue_trend: {
    months: string[];
    methods: string[];
    departments: string[];
    by_method: DashboardRevenueMonth[];
    by_department: DashboardRevenueMonth[];
  };
  payment_split: { method: string; amount_minor: number; percentage: number }[];
  today_schedule: Appointment[];
  today_counts: TodayCounts;
  recent_claims: Claim[];
  recent_audit: AuditEntry[];
};

export type InvoiceStatus = "DRAFT" | "ISSUED" | "PARTIALLY_PAID" | "PAID" | "VOIDED" | "REFUNDED";
export type PaymentMethod = "SHA" | "MPESA" | "CASH" | "CARD" | "BANK" | "SELF_PAY";
export type TransactionStatus = "PENDING" | "SUCCESS" | "FAILED" | "UNCONFIRMED" | "REVERSED";
export type ApprovalStatus = "PENDING" | "APPROVED" | "REJECTED" | "COMPLETED";
export type CashReconciliationStatus = "OPEN" | "BALANCED" | "DISCREPANCY";

export type InvoiceLine = {
  id: string;
  service_id: string | null;
  description: string;
  service_code: string | null;
  quantity: number;
  unit_price_minor: number;
  line_total_minor: number;
};

export type DiscountStatus = "APPLIED" | "PENDING_APPROVAL" | "REJECTED";

export type InvoiceAllocation = {
  id: string;
  payer: "PATIENT" | "SHA" | "INSURANCE";
  amount_minor: number;
  status: "PENDING" | "PAID" | "VOIDED";
  external_reference: string | null;
};

export type Invoice = {
  id: string;
  invoice_number: string | null;
  patient_id: string;
  patient_name: string | null;
  patient_number: string | null;
  appointment_id: string | null;
  visit_id: string | null;
  /** LAB-6: set on a lab order's own invoice. */
  lab_order_id?: string | null;
  invoice_kind?: "encounter" | "lab_order";
  doctor_name: string | null;
  department_id: string | null;
  department_name: string | null;
  currency: string;
  subtotal_minor: number;
  discount_minor: number;
  discount_reason: string | null;
  discount_status: DiscountStatus | null;
  discount_requested_minor: number | null;
  total_minor: number;
  amount_paid_minor: number;
  balance_minor: number;
  status: InvoiceStatus;
  primary_method: PaymentMethod | null;
  issued_at: string | null;
  finalized_at: string | null;
  due_at: string | null;
  created_at: string;
  lines: InvoiceLine[];
  allocations: InvoiceAllocation[];
  void_reason: string | null;
  replaces_invoice_id: string | null;
  replaced_by_invoice_id: string | null;
} & BillingStateFields;

/**
 * BIL-18: the single billing state computed by the server (app/billing/state.py).
 * Screens render it; they never derive payable or unbilled from `status`.
 */
export type BillingState =
  | "awaiting_completion"
  | "ready_for_payment"
  | "partially_paid"
  | "paid"
  | "no_charge"
  | "refunded"
  | "needs_reissue"
  | "voided";

export type BillingReasonCode =
  | "NO_INVOICE_YET"
  | "DRAFT_OPEN"
  | "DRAFT_AFTER_COMPLETION"
  | "FINALIZED_BEFORE_COMPLETION"
  | "NOT_SEEN"
  | "FINALIZED"
  | "BALANCE_DUE"
  | "PAID"
  | "NOTHING_DUE"
  | "ZERO_TOTAL"
  | "REFUNDED"
  | "INVOICE_VOIDED"
  | "NO_INVOICE"
  | "VOIDED"
  | "REPLACED"
  | "NOT_ACTIVE";

export type BillingStateFields = {
  billing_state: BillingState;
  reason_code: BillingReasonCode;
  active_invoice_id: string | null;
  payable: boolean;
  void_pending: boolean;
};

export type VisitBillingState = BillingStateFields & {
  visit_id: string;
  invoices: {
    id: string;
    invoice_number: string | null;
    status: InvoiceStatus;
    replaces_invoice_id: string | null;
    void_reason: string | null;
  }[];
};

export type Transaction = {
  id: string;
  invoice_id: string;
  invoice_number: string | null;
  patient_name: string | null;
  allocation_id: string | null;
  method: PaymentMethod;
  amount_minor: number;
  tendered_minor: number | null;
  change_minor: number | null;
  currency: string;
  status: TransactionStatus;
  reference: string | null;
  provider_reference: string | null;
  paid_at: string | null;
  created_at: string;
  notes: string | null;
};

export type PaymentIntent = {
  id: string;
  invoice_id: string;
  method: PaymentMethod;
  amount_minor: number;
  phone: string | null;
  checkout_request_id: string | null;
  merchant_request_id: string | null;
  status: "PENDING" | "SUCCESS" | "FAILED" | "TIMEOUT" | "UNCONFIRMED";
  created_at: string;
};

export type VoidRequest = {
  id: string;
  invoice_id: string | null;
  invoice_number: string | null;
  patient_name: string | null;
  transaction_id: string | null;
  reason: string;
  status: ApprovalStatus;
  requested_by_id: string;
  requested_by_name: string | null;
  reviewed_by_id: string | null;
  reviewed_by_name: string | null;
  decision_reason: string | null;
  decided_at: string | null;
  created_at: string;
};

export type Refund = {
  id: string;
  invoice_id: string;
  invoice_number: string | null;
  patient_name: string | null;
  original_transaction_id: string;
  requested_by_name: string | null;
  approved_by_name: string | null;
  amount_minor: number;
  reason: string;
  status: ApprovalStatus;
  requested_by_id: string;
  approved_by_id: string | null;
  decided_at: string | null;
  created_at: string;
};

export type CashReconciliation = {
  id: string;
  business_date: string;
  expected_cash_minor: number;
  counted_cash_minor: number;
  variance_minor: number;
  status: CashReconciliationStatus;
  notes: string | null;
};

export type CashSummary = {
  business_date: string;
  methods: { method: PaymentMethod; amount_minor: number; count: number }[];
  cash_expected_minor: number;
};

export type ClaimStatus =
  "DRAFT" | "SUBMITTED" | "UNDER_REVIEW" | "APPROVED" | "REJECTED" | "PAID" | "CANCELLED";

export type ClaimHistory = {
  id: string;
  from_status: ClaimStatus | null;
  to_status: ClaimStatus;
  note: string | null;
  created_at: string;
};

export type Claim = {
  id: string;
  invoice_id: string;
  invoice_number: string | null;
  patient_name: string | null;
  patient_number: string | null;
  department_name: string | null;
  allocation_id: string | null;
  patient_id: string;
  eligibility_check_id: string | null;
  claimed_amount_minor: number;
  approved_amount_minor: number | null;
  currency: string;
  status: ClaimStatus;
  external_reference: string | null;
  submitted_at: string | null;
  decided_at: string | null;
  paid_at: string | null;
  rejection_reason: string | null;
  resubmission_of_id: string | null;
  age_days: number | null;
  history: ClaimHistory[];
};

export type ClaimAgingReport = {
  total_claims: number;
  by_status: Record<string, number>;
  aging_buckets: Record<string, number>;
  approval_rate: number | null;
  average_days_to_payment: number | null;
};

export type EligibilityStatus = "ACTIVE" | "INACTIVE" | "LIMIT_EXHAUSTED" | "UNKNOWN";

export type PayerSummary = {
  type: "SHA" | "INSURANCE" | "CASH";
  label: string;
  eligibility_status: EligibilityStatus | null;
  eligibility_check_id: string | null;
  remaining_coverage_minor: number | null;
  estimated_total_minor: number;
  copay_due_minor: number;
};

export type EligibilityCheck = {
  id: string;
  patient_id: string;
  invoice_id: string | null;
  appointment_id: string | null;
  status: EligibilityStatus;
  coverage_limit_minor: number | null;
  consumed_minor: number | null;
  remaining_coverage_minor: number | null;
  /** BIL-8: "choose_payment_method" when SHA cannot pay this invoice. */
  next_action: "create_claim" | "choose_payment_method";
  provider: string;
  provider_reference: string | null;
  checked_at: string;
};

export type AuditEntry = {
  id: string;
  actor_user_id: string | null;
  actor_name: string | null;
  actor_role: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  before: Record<string, unknown> | null;
  after: Record<string, unknown> | null;
  request_id: string | null;
  ip_address: string | null;
  user_agent: string | null;
  created_at: string | null;
};

export type PatientBrief = {
  id: string;
  patient_number: string;
  first_name: string;
  last_name: string;
  date_of_birth: string;
  sex: "MALE" | "FEMALE" | "OTHER" | "UNKNOWN";
  phone: string;
  allergies: string | null;
};

export type Patient = PatientBrief & {
  /** LAB-7: credit (account) patient, exempt from paying before lab collection. */
  is_credit_patient?: boolean;
  consents?: { channel: "WHATSAPP" | "EMAIL" | "SMS"; granted: boolean; created_at: string }[];
  user_id: string | null;
  middle_name: string | null;
  email: string | null;
  address: string | null;
  next_of_kin_name: string | null;
  next_of_kin_phone: string | null;
  next_of_kin_relationship: string | null;
  sha_number: string | null;
  insurance_provider: string | null;
  insurance_member_number: string | null;
  chronic_conditions: string | null;
  current_medications: string | null;
  blood_group: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

export type StaffUser = AuthUser & {
  created_at?: string;
  doctor_profile?: Doctor | null;
};

export type Department = {
  id: string;
  name: string;
  code: string;
  description: string | null;
  is_active: boolean;
  head_user_id?: string | null;
  head_name?: string | null;
};

export type Service = {
  id: string;
  department_id: string;
  name: string;
  code: string;
  description: string | null;
  is_active: boolean;
  current_price_minor: number | null;
  currency: string;
};

export type Doctor = {
  id: string;
  user_id: string;
  name: string | null;
  department_id: string;
  specialty: string | null;
  license_number: string;
  consultation_fee_minor: number;
  is_accepting_appointments: boolean;
  bio: string | null;
};

export type AppointmentStatus =
  "SCHEDULED" | "CHECKED_IN" | "IN_CONSULTATION" | "COMPLETED" | "NO_SHOW" | "CANCELLED";
export type AppointmentSource = "ONLINE" | "RECEPTION" | "WALK_IN" | "FOLLOW_UP";
export type Urgency = "ROUTINE" | "URGENT" | "EMERGENCY";

export type Appointment = {
  id: string;
  patient_id: string;
  patient_name: string | null;
  patient_number: string | null;
  doctor_id: string;
  doctor_name: string | null;
  service_id: string | null;
  service_name: string | null;
  department_id: string | null;
  department_name: string | null;
  scheduled_start: string | null;
  scheduled_end: string | null;
  arrived_at: string | null;
  status: AppointmentStatus;
  source: AppointmentSource;
  urgency: Urgency;
  no_show_score: number | null;
  checked_in_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  cancelled_at: string | null;
  cancellation_reason: string | null;
  notes: string | null;
  rescheduled_from_id: string | null;
  follow_up_of_visit_id: string | null;
  created_at: string;
  queue_position?: number | null;
  payer?: PayerSummary;
  copay_due_minor?: number;
  /** Present on queue rows and appointment detail: the visit opened for this appointment. */
  visit_id?: string | null;
  visit_completed_at?: string | null;
  /** Set when staff overrode an automatic no-show (APT-13). */
  no_show_overridden_at?: string | null;
  no_show_overridden_by_id?: string | null;
};

export type NoShowOverrideTarget = "CHECKED_IN" | "SCHEDULED";

/** One append-only status change (APT-12/13). actor_type "system" is the no-show job. */
export type AppointmentStatusChange = {
  id: string;
  appointment_id: string;
  from_status: AppointmentStatus | null;
  to_status: AppointmentStatus;
  actor_type: "system" | "user";
  actor_user_id: string | null;
  actor_name: string | null;
  actor_role: string | null;
  reason: string | null;
  created_at: string;
};

export type AppointmentSettings = {
  no_show_auto_enabled: boolean;
  no_show_grace_minutes: number;
};

export type Visit = {
  id: string;
  appointment_id: string | null;
  patient_id: string;
  patient_name: string | null;
  patient_number: string | null;
  doctor_id: string;
  doctor_name: string | null;
  department_id: string | null;
  department_name: string | null;
  vitals: Record<string, unknown>;
  follow_up_date: string | null;
  ai_summary_approved: boolean;
  started_at: string;
  completed_at: string | null;
  created_at: string;
  presenting_complaint?: string | null;
  notes?: string | null;
  diagnosis?: string | null;
  plan?: string | null;
  ai_summary?: string | null;
};

export type VisitVitals = {
  temperature?: number;
  pulse?: number;
  respiratory_rate?: number;
  systolic?: number;
  diastolic?: number;
  spo2?: number;
  weight_kg?: number;
  height_cm?: number;
};

export type VisitUpdateInput = {
  presenting_complaint?: string | null;
  vitals?: VisitVitals;
  notes?: string | null;
  diagnosis?: string | null;
  plan?: string | null;
};

export type PrescriptionItem = {
  id: string;
  drug_name: string;
  dose: string;
  frequency: string;
  duration: string;
  route: string | null;
  instructions: string | null;
  quantity: number | null;
  /** PHM-1: catalog reference and the copy kept at prescribing (null on legacy items). */
  drug_id?: string | null;
  drug_strength?: string | null;
  drug_form?: string | null;
  unit_price_minor?: number | null;
};

/** New items must name a catalog drug and a quantity (PHM-1). */
export type PrescriptionItemInput = {
  drug_id: string;
  dose: string;
  frequency: string;
  duration: string;
  quantity: number;
  route?: string | null;
  instructions?: string | null;
};

export type Attachment = {
  id: string;
  visit_id: string;
  patient_id: string;
  attachment_type: string;
  file_name: string;
  content_type: string;
  byte_size: number;
  checksum_sha256: string;
  scan_state: string;
  created_at: string | null;
};

export type Referral = {
  id: string;
  visit_id: string;
  destination: string;
  reason: string;
  created_at: string | null;
};

export type TimelineEvent = {
  type: "visit" | "prescription" | "attachment" | string;
  id: string;
  occurred_at: string;
  summary: Record<string, unknown>;
};

export type Prescription = {
  id: string;
  visit_id: string;
  doctor_id: string;
  status: string;
  notes: string | null;
  issued_at: string | null;
  items: PrescriptionItem[];
};

export type NotificationChannel = "WHATSAPP" | "EMAIL" | "SMS" | "IN_APP";
export type NotificationStatus =
  "QUEUED" | "SENDING" | "SENT" | "DELIVERED" | "FAILED" | "CANCELLED";

export type Notification = {
  id: string;
  channel: NotificationChannel;
  event_type: string | null;
  title: string | null;
  body: string | null;
  entity_type: string | null;
  entity_id: string | null;
  severity: string;
  read_at: string | null;
  resolved_at: string | null;
  is_read: boolean;
  template_key: string;
  status: NotificationStatus;
  attempts: number;
  scheduled_at: string | null;
  sent_at: string | null;
  last_error: string | null;
  created_at: string | null;
  attempts_log: {
    attempt_number: number;
    status: "SUCCESS" | "FAILED";
    error_class: string | null;
    attempted_at: string;
  }[];
};

export type NotificationRule = {
  id: string;
  event_type: string;
  name: string;
  description: string | null;
  recipient_roles: Role[];
  channels: NotificationChannel[];
  template_key: string | null;
  enabled: boolean;
  severity: string;
  threshold_minutes: number | null;
  escalation_minutes: number | null;
  aging_days: number[] | null;
  reminder_offsets: number[] | null;
  quiet_hours_exempt: boolean;
};

export type NotificationChannelConfig = {
  channel: NotificationChannel;
  provider: string;
  settings: Record<string, unknown>;
  enabled: boolean;
  configured: boolean;
  configured_secrets: string[];
  last_success_at: string | null;
  last_error: string | null;
};

export type NotificationDelivery = {
  id: string;
  notification_id: string | null;
  patient_id: string | null;
  channel: NotificationChannel;
  template_key: string;
  status: NotificationStatus;
  attempts: number;
  provider_reference: string | null;
  last_error: string | null;
  scheduled_at: string | null;
  next_attempt_at: string | null;
  sent_at: string | null;
  delivered_at: string | null;
  created_at: string | null;
};

export type NotificationSettings = {
  queue_warning_minutes: number;
  queue_escalation_minutes: number;
  reminder_offsets: number[];
  claim_aging_days: number[];
  quiet_hours_start: string;
  quiet_hours_end: string;
  retry_max_attempts: number;
  retry_backoff_seconds: number;
  retention_days: number;
  default_sender_name: string;
  default_sender_email: string;
};

export type NotificationTemplate = {
  id: string;
  key: string;
  channel: NotificationChannel;
  name: string;
  subject: string | null;
  body: string;
  whatsapp_template_name: string | null;
  version: number;
  is_active: boolean;
};

export type AIFeature =
  "TRIAGE" | "VISIT_SUMMARY" | "NO_SHOW_RISK" | "REPORT_QUERY" | "DOCTOR_SUGGESTION";
export type AIStatus = "DRAFT" | "COMPLETED" | "APPROVED" | "FAILED";

export type AIInteraction = {
  id: string;
  feature: AIFeature;
  input_summary: string;
  output: Record<string, unknown>;
  status: AIStatus;
  approved: boolean;
  provider: string;
  model: string | null;
  created_at: string | null;
};

export type ReportExport = {
  id: string;
  report_key: string;
  format: "CSV" | "PDF";
  status: "QUEUED" | "PROCESSING" | "COMPLETED" | "FAILED";
  parameters: Record<string, unknown>;
  error_message: string | null;
  created_at: string | null;
  completed_at: string | null;
};

export type RevenueReport = {
  group_by: string;
  start_date: string;
  end_date: string;
  total_minor: number;
  groups: { key: string; amount_minor: number; transaction_count: number }[];
};

export type AdminListMeta = {
  page: number;
  page_size: number;
  total: number;
  pages: number;
  range?: string | null;
  date_from?: string | null;
  date_to?: string | null;
  timezone?: string;
};

export type AdminList<T> = {
  data: T[];
  meta: AdminListMeta;
};

export type AdminAppointment = {
  id: string;
  patient: { id: string; name: string | null; number: string | null; phone: string | null };
  doctor: { id: string; name: string | null };
  department: { id: string | null; name: string | null };
  service: { id: string | null; name: string | null };
  source: AppointmentSource;
  status: AppointmentStatus;
  urgency: Urgency;
  notes: string | null;
  slot: string | null;
  scheduled_end: string | null;
  arrived_at: string | null;
  checked_in_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  no_show_overridden_at?: string | null;
  payer?: PayerSummary;
  copay_due_minor?: number;
};

export type AdminQueueEntry = {
  position: number;
  appointment_id: string;
  patient: { id: string; name: string | null; number: string | null };
  source: AppointmentSource;
  urgent: boolean;
  status: AppointmentStatus;
  arrived_at: string | null;
  waiting_minutes: number;
  slot: string | null;
  payer?: PayerSummary;
  copay_due_minor?: number;
};

export type AdminQueueDoctor = {
  doctor: { id: string; name: string | null };
  department: { id: string | null; name: string | null };
  counts: { waiting: number; in_consultation: number; completed_today: number };
  entries: AdminQueueEntry[];
};

export type AdminQueue = {
  date: string;
  timezone: string;
  generated_at: string;
  waiting_threshold_minutes: number;
  total_waiting: number;
  today_counts: TodayCounts;
  doctors: AdminQueueDoctor[];
};

export type StaffTodayStatus = "available" | "in_consultation" | "on_leave" | "off_today";

export type WorkingHours = { start: string; end: string };

export type AdminStaff = {
  id: string;
  user_id: string;
  full_name: string;
  email: string | null;
  phone: string | null;
  role: Role;
  status: UserStatus;
  doctor_id: string | null;
  department: { id: string | null; name: string | null };
  specialty: string | null;
  license_number: string | null;
  consultation_fee_minor: number | null;
  is_accepting_appointments: boolean | null;
  today_status: StaffTodayStatus;
  today_working_hours: WorkingHours[];
  next_available_slot: string | null;
};

export type AvailabilityRule = {
  id: string;
  doctor_id: string | null;
  user_id: string | null;
  owner_type: "doctor" | "staff";
  weekday: number;
  start_time: string;
  end_time: string;
  slot_minutes: number;
  timezone: string;
  effective_from: string | null;
  effective_to: string | null;
  is_active: boolean;
};

export type AvailabilityException = {
  id: string;
  doctor_id: string | null;
  user_id: string | null;
  owner_type: "doctor" | "staff";
  start_at: string;
  end_at: string;
  kind: "LEAVE" | "BLOCKED" | "EXTRA";
  reason: string | null;
};

export type AdminAvailabilitySlot = {
  start: string;
  end: string;
  available: boolean;
  blocked: boolean;
  appointment: {
    id: string;
    patient_name: string | null;
    status: AppointmentStatus;
    source: AppointmentSource;
  } | null;
};

export type AdminAvailabilityDay = {
  date: string;
  weekday: number;
  working_hours: WorkingHours[];
  on_leave: boolean;
  exceptions: AvailabilityException[];
  slots: AdminAvailabilitySlot[];
};

export type DoctorAvailability = {
  rules: AvailabilityRule[];
  exceptions: AvailabilityException[];
};

export type DoctorStats = {
  doctor_id: string;
  patients_seen: number;
  consultations: number;
  average_consultation_minutes: number | null;
  revenue_minor: number;
};

export type AdminStaffAvailability = {
  staff: {
    id: string;
    user_id: string;
    full_name: string;
    role: Role;
    doctor_id: string | null;
  };
  is_doctor: boolean;
  timezone: string;
  from: string;
  to: string;
  today_status: StaffTodayStatus;
  today_working_hours: WorkingHours[];
  next_available_slot: string | null;
  weekly_pattern: AvailabilityRule[];
  exceptions: AvailabilityException[];
  upcoming_exceptions: AvailabilityException[];
  days: AdminAvailabilityDay[];
};

export type WorkingToday = {
  date: string;
  timezone: string;
  items: {
    user_id: string;
    full_name: string;
    role: Role;
    is_doctor: boolean;
    department: { id: string | null; name: string | null };
    working_hours: WorkingHours[];
  }[];
};

export type ReadyToBillVisit = {
  visit_id: string;
  appointment_id: string | null;
  completed_at: string | null;
  patient: { id: string; name: string | null; number: string | null; has_sha_number: boolean };
  doctor_name: string | null;
  department_name: string | null;
  expected_line: { description: string; unit_price_minor: number } | null;
  voided_invoice: {
    id: string;
    invoice_number: string | null;
    total_minor: number;
    void_reason: string | null;
    voided_at: string | null;
  } | null;
} & BillingStateFields;

// --- Pharmacy (PHM-1..8, ADM-6, ADM-7) ---------------------------------------------

export type StockStatus = "IN_STOCK" | "LOW" | "OUT_OF_STOCK" | "EXPIRING_SOON";
export type BatchStatus = "ACTIVE" | "QUARANTINED" | "EXPIRED" | "DEPLETED";

export type DrugStock = {
  available: number;
  on_hand: number;
  nearest_expiry: string | null;
  status: StockStatus;
};

export type Drug = {
  id: string;
  generic_name: string;
  brand_name: string | null;
  strength: string;
  dosage_form: string;
  display_name: string;
  unit_of_measure: string;
  category: string | null;
  reorder_level: number;
  requires_prescription: boolean;
  is_active: boolean;
  price_minor: number | null;
  price_changed_at: string | null;
  identity_locked: boolean;
  created_at: string | null;
  stock?: DrugStock;
};

export type DrugPrice = {
  id: string;
  drug_id: string;
  price_minor: number;
  effective_from: string | null;
  effective_to: string | null;
  reason: string;
  changed_by: string | null;
};

export type StockBatch = {
  id: string;
  drug_id: string;
  drug_name: string | null;
  batch_number: string;
  supplier: string | null;
  received_date: string;
  expiry_date: string;
  days_to_expiry: number;
  quantity_received: number;
  quantity_on_hand: number;
  unit_cost_minor: number;
  status: BatchStatus;
  dispensable: boolean;
  created_at: string | null;
};

export type StockMovement = {
  id: string;
  batch_id: string;
  drug_id: string;
  movement_type: string;
  quantity_delta: number;
  reason: string | null;
  reference_type: string | null;
  reference_id: string | null;
  actor: string | null;
  created_at: string | null;
};

export type DrugDetail = Drug & {
  batches: StockBatch[];
  movements: StockMovement[];
  prices: DrugPrice[];
};

export type DrugAvailability = {
  id: string;
  display_name: string;
  generic_name: string;
  brand_name: string | null;
  strength: string;
  dosage_form: string;
  requires_prescription: boolean;
  availability: "IN_STOCK" | "LOW" | "OUT_OF_STOCK";
  price_minor: number | null;
};

export type DispensePlanRow = {
  batch_id: string;
  batch_number: string;
  expiry_date: string;
  quantity: number;
};

export type QueueItem = {
  id: string;
  drug_id: string | null;
  drug_name: string;
  strength: string | null;
  form: string | null;
  dose: string;
  frequency: string;
  duration: string;
  prescribed: number | null;
  dispensed: number;
  remaining: number;
  in_catalog: boolean;
  available: number | null;
  plan: DispensePlanRow[];
};

export type QueuePrescription = {
  prescription_id: string;
  issued_at: string | null;
  patient_id: string | null;
  patient_name: string | null;
  patient_number: string | null;
  allergies: string | null;
  items: QueueItem[];
};

export type DispenseResult = {
  prescription_id: string;
  prescription_item_id: string;
  drug_id: string;
  quantity: number;
  unit_price_minor: number;
  remaining: number;
  replayed: boolean;
  allocations: (DispensePlanRow & { dispensing_record_id: string })[];
};

export type DispensingLogRow = {
  id: string;
  drug_id: string;
  drug_name: string | null;
  batch_number: string;
  qty: number;
  patient_id: string;
  patient_name: string | null;
  prescription_id: string;
  prescription_item_id: string;
  dispensed_by: string;
  dispensed_by_name: string | null;
  timestamp: string | null;
  dispensing_record_id: string;
  unit_price_snapshot: number;
  reversal_of: string | null;
};

export type PharmacyAlert = {
  id: string;
  kind: "LOW_STOCK" | "EXPIRY_WARNING" | "EXPIRY_CRITICAL" | "EXPIRED" | "RECONCILIATION";
  drug_id: string;
  drug_name: string | null;
  batch_id: string | null;
  detail: {
    available?: number;
    reorder_level?: number;
    batch_number?: string;
    expiry_date?: string;
    days?: number;
    quantity?: number;
    cached_on_hand?: number;
    ledger_on_hand?: number;
    difference?: number;
  };
  opened_at: string | null;
  resolved_at: string | null;
};

export type ReconciliationReport = {
  checked_batches: number;
  generated_at: string | null;
  mismatches: {
    batch_id: string;
    drug_id: string;
    drug_name: string | null;
    batch_number: string;
    cached_on_hand: number;
    ledger_on_hand: number;
    difference: number;
  }[];
};

export type StorageSettings = {
  provider: string;
  endpoint: string | null;
  bucket: string | null;
  region: string | null;
  use_tls: boolean;
  enabled: boolean;
  access_key_configured: boolean;
  access_key_hint: string | null;
  secret_key_configured: boolean;
  configured: boolean;
  status: "NOT_CONFIGURED" | "UNTESTED" | "TESTED" | "CONNECTED" | "ERROR";
  last_tested_at: string | null;
  last_success_at: string | null;
  last_error: string | null;
};
