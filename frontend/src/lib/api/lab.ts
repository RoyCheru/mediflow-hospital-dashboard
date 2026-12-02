import { api } from "@/lib/api/client";
import type { ListParams } from "@/types/api";
import type {
  ApprovalItem,
  CatalogItem,
  CoagCalibration,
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
};

type Page<T> = {
  items: T[];
  meta: { page: number; page_size: number; total: number; pages: number };
};

export const getReferenceData = () => api.get<LabReferenceData>("/lab/reference-data");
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
