import { api, apiBlob } from "@/lib/api/client";
import type { ListParams, Service } from "@/types/api";
import type {
  ApprovalItem,
  CatalogItem,
  CoagCalibration,
  BulkApproveResult,
  BulkImportPreview,
  BulkImportResult,
  LabFormula,
  LabPanelDetail,
  LabParameter,
  LabRange,
  LabReferenceData,
  LabRule,
  LabSettings,
  LabTestDetail,
  LabVersion,
  LoincStatusInfo,
  LoincTerm,
  PreviewResult,
  VersionHistory,
  Change,
  FormulaTestCase,
  LabOrder,
  LabSpecimen,
  OrderableItem,
  PregnancyStatus,
  ProcessingRow,
  RecentLabResult,
  SpecimenLabel,
  WorklistSummary,
  CompletedRow,
  CriticalAlert,
  CriticalCommunication,
  AmendmentReason,
  LabAmendment,
  LabReport,
  LabReportShare,
  PatientLabReport,
  ResultAttachment,
  ResultEntry,
  ResultVersion,
  VerificationRow,
  Worksheet,
  DoctorDelegation,
  DelegationCandidate,
  EscalationSettings,
  AwaitingReviewResponse,
  OverdueReviewItem,
  UnreviewedResult,
} from "@/types/lab";

type Kind = "test" | "panel";

export const labKeys = {
  all: ["lab"] as const,
  reference: ["lab", "reference"] as const,
  catalog: (params?: ListParams) => ["lab", "catalog", params] as const,
  test: (id: string) => ["lab", "test", id] as const,
  panel: (id: string) => ["lab", "panel", id] as const,
  versions: (kind: Kind, id: string) => ["lab", "versions", kind, id] as const,
  approvals: ["lab", "approvals"] as const,
  settings: ["lab", "settings"] as const,
  calibrations: ["lab", "calibrations"] as const,
  loincStatus: ["lab", "loinc-status"] as const,
  loincSearch: (q: string) => ["lab", "loinc", q] as const,
  orders: (params?: ListParams) => ["lab", "orders", params] as const,
  recentResults: ["lab", "results", "recent"] as const,
  orderContext: (visitId: string) => ["lab", "order-context", visitId] as const,
  order: (id: string) => ["lab", "order", id] as const,
  orderable: (q: string) => ["lab", "orderable", q] as const,
  worklist: ["lab", "worklist"] as const,
  summary: ["lab", "worklist", "summary"] as const,
  incoming: (filter?: string) => ["lab", "worklist", "incoming", filter ?? ""] as const,
  processing: (filter?: string) => ["lab", "worklist", "processing", filter ?? ""] as const,
  label: (id: string) => ["lab", "label", id] as const,
  worksheet: (itemId: string) => ["lab", "worksheet", itemId] as const,
  verification: (filter?: string) => ["lab", "worklist", "verification", filter ?? ""] as const,
  completed: ["lab", "worklist", "completed"] as const,
  criticalAlerts: ["lab", "critical-alerts"] as const,
  reports: (orderId: string) => ["lab", "order", orderId, "reports"] as const,
  amendments: (itemId: string) => ["lab", "item", itemId, "amendments"] as const,
  amendmentWorksheet: (amendmentId: string) =>
    ["lab", "amendment", amendmentId, "worksheet"] as const,
  amendmentReasons: ["lab", "amendment-reasons"] as const,
  resultVersions: (itemId: string) => ["lab", "item", itemId, "versions"] as const,
  delegations: (params?: Record<string, string | undefined>) =>
    ["lab", "delegations", params] as const,
  covering: ["lab", "delegations", "covering"] as const,
  delegationCandidates: ["lab", "delegation-candidates"] as const,
  escalationSettings: ["lab", "escalation-settings"] as const,
  awaitingReview: ["lab", "results", "awaiting-review"] as const,
  overdueReview: ["lab", "results", "overdue-review"] as const,
  adminClosures: ["lab", "critical-alerts", "admin-closures"] as const,
};

type Page<T> = {
  items: T[];
  meta: { page: number; page_size: number; total: number; pages: number };
};

export const getReferenceData = () => api.get<LabReferenceData>("/lab/reference-data");
/** UAT SETUP-1.3: add a unit to the managed list (lab manager or admin). */
export const createLabUnit = (body: {
  code: string;
  ucum?: string | null;
  description?: string | null;
}) => api.post<LabReferenceData["units"][number]>("/lab/units", body);
export const listCatalog = (params?: ListParams) =>
  api.get<Page<CatalogItem>>("/lab/catalog", params);
export const getLabTest = (id: string) => api.get<LabTestDetail>(`/lab/tests/${id}`);
export const getLabPanel = (id: string) => api.get<LabPanelDetail>(`/lab/panels/${id}`);
export const createLabTest = (body: Record<string, unknown>) =>
  api.post<LabTestDetail>("/lab/tests", body);
export const updateLabTest = (id: string, body: Record<string, unknown>) =>
  api.patch<LabTestDetail>(`/lab/tests/${id}`, body);
export const duplicateLabTest = (id: string, body: { code: string; name?: string }) =>
  api.post<LabTestDetail>(`/lab/tests/${id}/duplicate`, body);
export const setActive = (kind: Kind, id: string, active: boolean) =>
  api.post<CatalogItem>(`/lab/${kind}s/${id}/${active ? "activate" : "deactivate"}`);
export const addParameter = (testId: string, body: Record<string, unknown>) =>
  api.post<LabParameter>(`/lab/tests/${testId}/parameters`, body);
export const updateParameter = (id: string, body: Record<string, unknown>) =>
  api.patch<LabParameter>(`/lab/parameters/${id}`, body);
export const reorderParameters = (testId: string, parameterIds: string[]) =>
  api.post<LabTestDetail>(`/lab/tests/${testId}/parameters/order`, { parameter_ids: parameterIds });
export const addRange = (parameterId: string, body: Record<string, unknown>) =>
  api.post<LabRange>(`/lab/parameters/${parameterId}/ranges`, body);
export const updateRange = (id: string, body: Record<string, unknown>) =>
  api.patch<LabRange>(`/lab/ranges/${id}`, body);
export const saveFormula = (parameterId: string, body: Record<string, unknown>) =>
  api.put<LabFormula>(`/lab/parameters/${parameterId}/formula`, body);
export const addTestCase = (formulaId: string, body: Record<string, unknown>) =>
  api.post<FormulaRun>(`/lab/formulas/${formulaId}/test-cases`, body);
export const runFormulaTests = (formulaId: string) =>
  api.get<FormulaRun>(`/lab/formulas/${formulaId}/run-tests`);
export const addRule = (body: Record<string, unknown>) => api.post<LabRule>("/lab/rules", body);
export const updateRule = (id: string, body: Record<string, unknown>) =>
  api.patch<LabRule>(`/lab/rules/${id}`, body);
export const createLabPanel = (body: Record<string, unknown>) =>
  api.post<LabPanelDetail>("/lab/panels", body);
export const updateLabPanel = (id: string, body: Record<string, unknown>) =>
  api.patch<LabPanelDetail>(`/lab/panels/${id}`, body);
export const setLoinc = (kind: Kind | "parameter", id: string, loincNum: string | null) =>
  api.put<{ loinc_code: string | null; loinc_status: string }>(`/lab/${kind}s/${id}/loinc`, {
    loinc_num: loincNum,
  });
export const submitItem = (kind: Kind, id: string) =>
  api.post<{ workflow_status: string }>(`/lab/${kind}s/${id}/submit`);
export const approveItem = (kind: Kind, id: string) =>
  api.post<LabVersion>(`/lab/${kind}s/${id}/approve`);
export const discardItem = (kind: Kind, id: string) =>
  api.post<{ workflow_status: string }>(`/lab/${kind}s/${id}/discard`);
export const getVersions = (kind: Kind, id: string) =>
  api.get<VersionHistory>(`/lab/${kind}s/${id}/versions`);
export const getVersionDiff = (kind: Kind, id: string, from: number, to?: number) =>
  api.get<{ changes: Change[] }>(`/lab/${kind}s/${id}/diff`, { from, to });
export const previewTest = (id: string, body: Record<string, unknown>) =>
  api.post<PreviewResult>(`/lab/tests/${id}/preview`, body);
export const listApprovals = () => api.get<{ items: ApprovalItem[] }>("/lab/approvals");
export const bulkApprove = (departmentId: string, codes: string[]) =>
  api.post<{
    approved: { code: string; version: number }[];
    skipped: { code: string; reason: string }[];
  }>("/lab/approvals/bulk", { department_id: departmentId, codes });

// --- Catalog bulk import/export, approval and price linking --------------------------------

function uploadForm(files: File[], validOnly = false) {
  const form = new FormData();
  if (files.length === 1) form.append("file", files[0] as File);
  else for (const file of files) form.append("files", file);
  if (validOnly) form.append("valid_only", "true");
  return form;
}

export const catalogTemplateUrl = (format: "xlsx" | "csv" = "xlsx") =>
  `/lab/catalog/template${format === "csv" ? "?format=csv" : ""}`;
export const downloadCatalogTemplate = (format: "xlsx" | "csv" = "xlsx") =>
  apiBlob(catalogTemplateUrl(format));
export const downloadCatalogExport = (scope: "approved" | "drafts", format = "xlsx") =>
  apiBlob(`/lab/catalog/export?scope=${scope}&format=${format}`);
export const previewCatalogImport = (files: File[]) =>
  api.post<BulkImportPreview>("/lab/catalog/import/preview", uploadForm(files));
export const confirmCatalogImport = (files: File[], validOnly = false) =>
  api.post<BulkImportResult>("/lab/catalog/import/confirm", uploadForm(files, validOnly));
export const bulkApproveItems = (items: { kind: "test" | "panel"; id: string }[]) =>
  api.post<BulkApproveResult>("/lab/catalog/bulk-approve", { items });

export const priceTemplateUrl = (format: "xlsx" | "csv" = "xlsx") =>
  `/lab/catalog/prices/template${format === "csv" ? "?format=csv" : ""}`;
export const downloadPriceTemplate = (format: "xlsx" | "csv" = "xlsx") =>
  apiBlob(priceTemplateUrl(format));
export const previewPriceImport = (files: File[]) =>
  api.post<BulkImportPreview>("/lab/catalog/prices/import/preview", uploadForm(files));
export const confirmPriceImport = (files: File[], validOnly = false) =>
  api.post<BulkImportResult>("/lab/catalog/prices/import/confirm", uploadForm(files, validOnly));
export const getLabSettings = () => api.get<LabSettings>("/lab/settings");
export const updateLabSettings = (body: Partial<LabSettings>) =>
  api.patch<LabSettings>("/lab/settings", body);
export const listCalibrations = () =>
  api.get<{ items: CoagCalibration[] }>("/lab/coag-calibrations");
export const addCalibration = (body: Record<string, unknown>) =>
  api.post<CoagCalibration>("/lab/coag-calibrations", body);
export const setCalibrationActive = (id: string, active: boolean) =>
  api.post<CoagCalibration>(`/lab/coag-calibrations/${id}/${active ? "activate" : "deactivate"}`);
export const getLoincStatus = () => api.get<LoincStatusInfo>("/lab/loinc/status");
export const searchLoinc = (q: string) =>
  api.get<{ items: LoincTerm[] }>("/lab/loinc/search", { q });

export type FormulaRun = {
  passed: boolean;
  results: {
    case: FormulaTestCase;
    outcome: { status: string; value?: number; reason?: string };
    passed: boolean;
  }[];
};

// --- Phase 2: orders, specimens, worklist ------------------------------------------------

export type LabItemRef = { kind: "test" | "panel"; id: string };

export const searchOrderable = (q: string) =>
  api.get<{ items: OrderableItem[] }>("/lab/search", { q });
/** Doctor only: released results of their own orders, newest first. */
export const listRecentLabResults = () =>
  api.get<{ items: RecentLabResult[] }>("/lab/results/recent");
export const listLabOrders = (params: { visit_id?: string; patient_id?: string }) =>
  api.get<{ items: LabOrder[] }>("/lab/orders", params);
export const getLabOrder = (id: string) => api.get<LabOrder>(`/lab/orders/${id}`);
export const createLabOrder = (body: {
  visit_id: string;
  priority: "routine" | "stat";
  clinical_notes?: string | null;
  pregnancy_status?: PregnancyStatus;
  items: LabItemRef[];
}) => api.post<LabOrder>("/lab/orders", body);
/** Whether the order form asks for a pregnancy status (the visit's patient). */
export const getLabOrderContext = (visitId: string) =>
  api.get<{
    pregnancy_applicable: boolean;
    pregnancy_age_band: [number, number];
    pregnancy_suggested_status: PregnancyStatus | null;
  }>("/lab/order-context", { visit_id: visitId });
/** After signing: the ordering doctor changes it with a reason (audited). */
export const changePregnancyStatus = (id: string, status: PregnancyStatus, reason: string) =>
  api.post<LabOrder>(`/lab/orders/${id}/pregnancy-status`, { pregnancy_status: status, reason });
export const signLabOrder = (id: string) => api.post<LabOrder>(`/lab/orders/${id}/sign`);
export const cancelLabOrder = (id: string, reason: string) =>
  api.post<LabOrder>(`/lab/orders/${id}/cancel`, { reason });
export const cancelLabOrderItem = (id: string, itemId: string, reason: string) =>
  api.post<LabOrder>(`/lab/orders/${id}/items/${itemId}/cancel`, { reason });
export const overrideLabOrder = (id: string, justification: string) =>
  api.post<LabOrder>(`/lab/orders/${id}/override`, { justification });

export const collectSpecimen = (id: string) =>
  api.post<LabSpecimen>(`/lab/specimens/${id}/collect`);
export const receiveSpecimen = (id: string) =>
  api.post<LabSpecimen>(`/lab/specimens/${id}/receive`);
export const processSpecimen = (id: string) =>
  api.post<LabSpecimen>(`/lab/specimens/${id}/process`);
export const rejectSpecimen = (id: string, code: string, reason?: string) =>
  api.post<{ rejected: LabSpecimen; recollection: LabSpecimen }>(`/lab/specimens/${id}/reject`, {
    code,
    reason,
  });
export const getSpecimenLabel = (id: string) =>
  api.get<SpecimenLabel>(`/lab/specimens/${id}/label`);
export const listRejectionReasons = () =>
  api.get<{ items: { code: string; label: string }[] }>("/lab/rejection-reasons");

export const getWorklistSummary = () => api.get<WorklistSummary>("/lab/worklist/summary");
export const listIncoming = (filter?: string) =>
  api.get<{ items: LabOrder[] }>("/lab/worklist/incoming", filter ? { filter } : undefined);
export const listProcessing = (filter?: string) =>
  api.get<{ items: ProcessingRow[] }>("/lab/worklist/processing", filter ? { filter } : undefined);

/** Admin only: the priced service billing a test or a panel (a panel has its own price). */
export const linkBilling = (kind: "test" | "panel", id: string, serviceId: string | null) =>
  api.put<{ id: string; billing_service: Service | null }>(`/lab/${kind}s/${id}/billing`, {
    service_id: serviceId,
  });
export const linkBillingByCode = (kind: "test" | "panel", id: string, serviceCode: string) =>
  api.put<{ id: string; billing_service: Service | null }>(`/lab/${kind}s/${id}/billing`, {
    service_code: serviceCode,
  });

// --- Phase 3: results, verification, release, critical values ---------------------------

export const getWorksheet = (itemId: string) =>
  api.get<Worksheet>(`/lab/items/${itemId}/worksheet`);
export const saveResults = (
  itemId: string,
  body: {
    results?: ResultEntry[];
    technician_comment?: string | null;
    interpretation_text?: string | null;
  },
) => api.put<Worksheet>(`/lab/items/${itemId}/results`, body);
export const submitResults = (itemId: string) => api.post<Worksheet>(`/lab/items/${itemId}/submit`);
export const verifyItem = (itemId: string) => api.post<Worksheet>(`/lab/items/${itemId}/verify`);
export const verifyOrder = (orderId: string) => api.post<LabOrder>(`/lab/orders/${orderId}/verify`);
export const bulkVerify = (itemIds: string[]) =>
  api.post<{ verified: string[] }>("/lab/results/bulk-verify", { item_ids: itemIds });
export const returnToTechnician = (itemId: string, reason: string) =>
  api.post<Worksheet>(`/lab/items/${itemId}/return`, { reason });
export const recordCommunication = (
  itemId: string,
  body: {
    notified_name: string;
    notified_role: string;
    method: CriticalCommunication["method"];
    read_back_confirmed: boolean;
    notified_at?: string;
    note?: string;
  },
) => api.post<CriticalCommunication>(`/lab/items/${itemId}/communications`, body);
export const uploadResultAttachment = (itemId: string, file: File, resultCode?: string) => {
  const form = new FormData();
  form.append("file", file);
  if (resultCode) form.append("result_code", resultCode);
  return api.post<ResultAttachment>(`/lab/items/${itemId}/attachments`, form);
};
export const downloadResultAttachment = (id: string) => apiBlob(`/lab/attachments/${id}`);
export const listVerification = (filter?: string) =>
  api.get<{ items: VerificationRow[] }>(
    "/lab/worklist/verification",
    filter ? { filter } : undefined,
  );
export const listCompleted = () => api.get<{ items: CompletedRow[] }>("/lab/worklist/completed");
export const listCriticalAlerts = (params?: {
  include_acknowledged?: boolean;
  filter?: string;
  delivery_state?: string;
}) =>
  api.get<{ items: CriticalAlert[] }>(
    "/lab/critical-alerts",
    params
      ? {
          ...params,
          ...(params.include_acknowledged ? { include_acknowledged: "1" } : {}),
        }
      : undefined,
  );
export const acknowledgeCritical = (
  id: string,
  payload?:
    | string
    | {
        note?: string;
        action_taken?: string;
      },
) =>
  api.post<CriticalAlert>(
    `/lab/critical-alerts/${id}/acknowledge`,
    typeof payload === "string" ? { note: payload } : (payload ?? {}),
  );
export const listAdminClosures = () =>
  api.get<{ items: CriticalAlert[] }>("/lab/critical-alerts/admin-closures");

// --- Covering doctor delegation and critical escalation settings -------------------------

export const listDelegations = (params?: { delegator_id?: string; delegate_id?: string }) =>
  api.get<{ items: DoctorDelegation[] }>("/lab/delegations", params);
export const createDelegation = (body: {
  delegator_id?: string;
  delegate_id: string;
  start_at: string;
  end_at: string;
  reason: string;
  lab_results_and_alerts?: boolean;
  include_sensitive_results?: boolean;
}) => api.post<DoctorDelegation>("/lab/delegations", body);
export const revokeDelegation = (id: string, reason: string) =>
  api.post<DoctorDelegation>(`/lab/delegations/${id}/revoke`, { reason });
export const listCoveringDelegations = () =>
  api.get<{ items: DoctorDelegation[] }>("/lab/delegations/covering");
export const listDelegationCandidates = () =>
  api.get<{ items: DelegationCandidate[] }>("/lab/delegation-candidates");

export const getEscalationSettings = () => api.get<EscalationSettings>("/lab/escalation-settings");
export const updateEscalationSettings = (
  body: Partial<
    Pick<
      EscalationSettings,
      "levels" | "require_action_note" | "repeat_interval_minutes" | "unreviewed_overdue_minutes"
    >
  >,
) => api.patch<EscalationSettings>("/lab/escalation-settings", body);

// --- Ordinary result review (does not gate release, trends or billing) --------------------

export const listAwaitingReview = () =>
  api.get<AwaitingReviewResponse>("/lab/results/awaiting-review");
export const reviewLabOrder = (orderId: string, note?: string) =>
  api.post<LabOrder>(`/lab/orders/${orderId}/review`, note ? { note } : {});
export const listOverdueReview = () =>
  api.get<{ items: OverdueReviewItem[]; overdue_threshold_minutes: number | null }>(
    "/lab/results/overdue-review",
  );

export type { UnreviewedResult };

// --- Phase 4: official reports, sharing and amendments -----------------------------------

export const listOrderReports = (orderId: string) =>
  api.get<{ items: LabReport[] }>(`/lab/orders/${orderId}/reports`);
export const getLatestOrderReport = (orderId: string) =>
  api.get<LabReport>(`/lab/orders/${orderId}/report`);
export const getLabReport = (reportId: string) => api.get<LabReport>(`/lab/reports/${reportId}`);
export const downloadLabReport = (reportId: string) => apiBlob(`/lab/reports/${reportId}/pdf`);
export const downloadOrderReport = (orderId: string) =>
  apiBlob(`/lab/orders/${orderId}/report/pdf`);
export const verifyLabReportCode = (code: string) =>
  api.get<{ valid: boolean; report_id?: string; released_at?: string }>(
    `/lab/reports/verify/${encodeURIComponent(code)}`,
  );

export const shareLabReport = (
  orderId: string,
  body: {
    comment?: string | null;
    sensitive_item_ids?: string[];
    critical_contact_confirmed?: boolean;
    reason?: string;
  },
) => api.post<LabReportShare>(`/lab/orders/${orderId}/share`, body);
export const unshareLabReport = (orderId: string, reason: string) =>
  api.post<{ revoked: number }>(`/lab/orders/${orderId}/unshare`, { reason });
export const resendLabReportNotice = (orderId: string) =>
  api.post<LabReportShare>(`/lab/orders/${orderId}/report/resend`);

export const listAmendmentReasons = () =>
  api.get<{ items: AmendmentReason[] }>("/lab/amendment-reasons");
export const listAmendments = (itemId: string) =>
  api.get<{ items: LabAmendment[] }>(`/lab/items/${itemId}/amendments`);
export const startAmendment = (itemId: string, body: { reason_code: string; reason: string }) =>
  api.post<LabAmendment>(`/lab/items/${itemId}/amendments`, body);
export const getAmendmentWorksheet = (amendmentId: string) =>
  api.get<Worksheet>(`/lab/amendments/${amendmentId}/worksheet`);
export const saveAmendment = (
  amendmentId: string,
  body: {
    results?: ResultEntry[];
    technician_comment?: string | null;
    interpretation_text?: string | null;
  },
) => api.put<Worksheet>(`/lab/amendments/${amendmentId}/results`, body);
export const submitAmendment = (amendmentId: string) =>
  api.post<Worksheet>(`/lab/amendments/${amendmentId}/submit`);
export const verifyAmendment = (amendmentId: string) =>
  api.post<Worksheet>(`/lab/amendments/${amendmentId}/verify`);
export const cancelAmendment = (amendmentId: string, reason: string) =>
  api.post<LabAmendment>(`/lab/amendments/${amendmentId}/cancel`, { reason });
export const recordAmendmentCommunication = (
  amendmentId: string,
  body: {
    notified_name: string;
    notified_role: string;
    method: CriticalCommunication["method"];
    read_back_confirmed: boolean;
    notified_at?: string;
    note?: string;
  },
) => api.post<CriticalCommunication>(`/lab/amendments/${amendmentId}/communications`, body);
export const listResultVersions = (itemId: string) =>
  api.get<{ items: ResultVersion[] }>(`/lab/items/${itemId}/result-versions`);

export const listMyLabReports = () =>
  api.get<{ items: PatientLabReport[] }>("/patients/me/lab-reports");
export const downloadMyLabReport = (reportId: string) =>
  apiBlob(`/patients/me/lab-reports/${reportId}/pdf`);
