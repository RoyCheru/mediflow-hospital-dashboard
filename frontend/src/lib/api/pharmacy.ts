import { api, API_URL } from "@/lib/api/client";
import { getAccessToken } from "@/lib/auth-storage";
import type {
  DispenseResult,
  DispensingLogRow,
  Drug,
  DrugAvailability,
  DrugDetail,
  DrugPrice,
  ListParams,
  Paginated,
  PharmacyAlert,
  QueuePrescription,
  ReconciliationReport,
  StockBatch,
  StorageSettings,
} from "@/types/api";

/** PHM-1..8, ADM-6, ADM-7. The server enforces every role rule. */
export const pharmacyKeys = {
  all: ["pharmacy"] as const,
  drugs: (params?: ListParams) => ["pharmacy", "drugs", params] as const,
  drug: (id: string) => ["pharmacy", "drug", id] as const,
  queue: ["pharmacy", "queue"] as const,
  log: (params?: ListParams) => ["pharmacy", "log", params] as const,
  alerts: (params?: ListParams) => ["pharmacy", "alerts", params] as const,
  reconciliation: ["pharmacy", "reconciliation"] as const,
  availability: (q: string) => ["pharmacy", "availability", q] as const,
  storage: ["admin", "integrations", "storage"] as const,
};

export function listDrugs(params?: ListParams) {
  return api.get<{ items: Drug[] }>("/pharmacy/drugs", params);
}

export function getDrug(id: string) {
  return api.get<DrugDetail>(`/pharmacy/drugs/${id}`);
}

export function createDrug(body: Record<string, unknown>) {
  return api.post<Drug>("/pharmacy/drugs", body);
}

export function updateDrug(id: string, body: Record<string, unknown>) {
  return api.patch<Drug>(`/pharmacy/drugs/${id}`, body);
}

export function changeDrugPrice(id: string, body: { price_minor: number; reason: string }) {
  return api.post<DrugPrice>(`/pharmacy/drugs/${id}/prices`, body);
}

export function receiveBatch(body: Record<string, unknown>) {
  return api.post<StockBatch>("/pharmacy/batches", body);
}

export function adjustBatch(id: string, body: { quantity_delta: number; reason: string }) {
  return api.post<StockBatch>(`/pharmacy/batches/${id}/adjust`, body);
}

export function writeOffBatch(id: string, reason: string) {
  return api.post<StockBatch>(`/pharmacy/batches/${id}/write-off`, { reason });
}

export function getDispensingQueue() {
  return api.get<{ items: QueuePrescription[] }>("/pharmacy/queue");
}

export function dispense(
  body: { prescription_item_id: string; quantity: number },
  idempotencyKey: string,
) {
  return api.postIdempotent<DispenseResult>("/pharmacy/dispense", body, idempotencyKey);
}

export function reverseDispense(recordId: string, reason: string) {
  return api.post<Record<string, unknown>>(`/pharmacy/dispensing/${recordId}/reverse`, { reason });
}

export function listDispensingLog(params?: ListParams) {
  return api.get<Paginated<DispensingLogRow>>("/pharmacy/dispensing-log", params);
}

export function listPharmacyAlerts(params?: ListParams) {
  return api.get<{ items: PharmacyAlert[] }>("/pharmacy/alerts", params);
}

export function getReconciliation() {
  return api.get<ReconciliationReport>("/pharmacy/reconciliation");
}

export function searchAvailability(q: string) {
  return api.get<{ items: DrugAvailability[] }>("/pharmacy/availability", { q });
}

export function getStorageSettings() {
  return api.get<StorageSettings>("/admin/integrations/storage");
}

export function updateStorageSettings(body: Record<string, unknown>) {
  return api.patch<StorageSettings>("/admin/integrations/storage", body);
}

export function testStorageConnection() {
  return api.post<StorageSettings & { success: boolean }>("/admin/integrations/storage/test");
}

/** Download a CSV the API produces (auth header, so not a plain link). */
export async function downloadCsv(path: string, filename: string, params?: ListParams) {
  const url = new URL(`${API_URL}${path}`);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== "") url.searchParams.set(key, String(value));
  }
  const token = getAccessToken();
  const response = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) throw new Error(`Export failed (${response.status})`);
  const blob = await response.blob();
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}
