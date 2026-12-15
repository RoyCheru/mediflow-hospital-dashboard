import { api } from "@/lib/api/client";
import type { ListParams } from "@/types/api";
import type {
  ClinicalEvent,
  MonitoringDue,
  MonitoringPanel,
  PatientCondition,
  PregnancyRecord,
  TrendSettings,
  TrendsResponse,
} from "@/types/trends";

export const trendKeys = {
  all: ["trends"] as const,
  patient: (patientId: string, params?: ListParams) =>
    ["trends", "patient", patientId, params] as const,
  conditions: (patientId: string) => ["trends", "conditions", patientId] as const,
  pregnancies: (patientId: string) => ["trends", "pregnancies", patientId] as const,
  due: ["trends", "monitoring-due"] as const,
  panels: ["admin", "monitoring-panels"] as const,
  settings: ["admin", "trend-settings"] as const,
};

export function getTrends(
  patientId: string,
  params?: {
    panels?: string | undefined;
    from?: string | undefined;
    to?: string | undefined;
    history?: boolean | undefined;
  },
) {
  return api.get<TrendsResponse>(`/patients/${patientId}/trends`, params);
}

export function listMonitoringDue() {
  return api.get<{ items: MonitoringDue[] }>("/doctor/monitoring-due");
}

export function listConditions(patientId: string) {
  return api.get<{ items: PatientCondition[] }>(`/patients/${patientId}/conditions`);
}

export function createCondition(patientId: string, body: Record<string, unknown>) {
  return api.post<PatientCondition>(`/patients/${patientId}/conditions`, body);
}

export function updateCondition(conditionId: string, body: Record<string, unknown>) {
  return api.patch<PatientCondition>(`/patients/conditions/${conditionId}`, body);
}

export function listPregnancies(patientId: string) {
  return api.get<{ items: PregnancyRecord[] }>(`/patients/${patientId}/pregnancies`);
}

export function createPregnancy(patientId: string, body: Record<string, unknown>) {
  return api.post<PregnancyRecord>(`/patients/${patientId}/pregnancies`, body);
}

export function updatePregnancy(pregnancyId: string, body: Record<string, unknown>) {
  return api.patch<PregnancyRecord>(`/patients/pregnancies/${pregnancyId}`, body);
}

export function listClinicalEvents(patientId: string, params?: ListParams) {
  return api.get<{ items: ClinicalEvent[] }>(`/patients/${patientId}/clinical-events`, params);
}

export function createClinicalEvent(patientId: string, body: Record<string, unknown>) {
  return api.post<ClinicalEvent>(`/patients/${patientId}/clinical-events`, body);
}

export function setPatientTarget(patientId: string, body: Record<string, unknown>) {
  return api.post<Record<string, unknown>>(`/patients/${patientId}/targets`, body);
}

export function createExternalObservation(patientId: string, body: Record<string, unknown>) {
  return api.post<Record<string, unknown>>(`/patients/${patientId}/observations`, body);
}

export function listPanels(params?: ListParams) {
  return api.get<{ items: MonitoringPanel[] }>("/admin/monitoring-panels", params);
}

export function createPanel(body: Record<string, unknown>) {
  return api.post<MonitoringPanel>("/admin/monitoring-panels", body);
}

export function updatePanel(panelId: string, body: Record<string, unknown>) {
  return api.patch<MonitoringPanel>(`/admin/monitoring-panels/${panelId}`, body);
}

export function approvePanel(panelId: string, body: Record<string, unknown>) {
  return api.post<MonitoringPanel>(`/admin/monitoring-panels/${panelId}/approve`, body);
}

export function getTrendSettings() {
  return api.get<TrendSettings>("/admin/trend-settings");
}

export function updateTrendSettings(
  body: Partial<TrendSettings> & { clinical_reviewer_id?: string | null },
) {
  return api.patch<TrendSettings>("/admin/trend-settings", body);
}
