import type { BatchStatus, PharmacyAlert, StockStatus } from "@/types/api";

type Tone = "success" | "warning" | "danger" | "info" | "muted";

export const STOCK_STATUS: Record<StockStatus, { label: string; tone: Tone }> = {
  IN_STOCK: { label: "In stock", tone: "success" },
  LOW: { label: "Low stock", tone: "warning" },
  OUT_OF_STOCK: { label: "Out of stock", tone: "danger" },
  EXPIRING_SOON: { label: "Expiring soon", tone: "info" },
};

export const BATCH_STATUS: Record<BatchStatus, { label: string; tone: Tone }> = {
  ACTIVE: { label: "Active", tone: "success" },
  QUARANTINED: { label: "Quarantined", tone: "warning" },
  EXPIRED: { label: "Expired", tone: "danger" },
  DEPLETED: { label: "Depleted", tone: "muted" },
};

export const ALERT_KIND: Record<PharmacyAlert["kind"], { label: string; tone: Tone }> = {
  LOW_STOCK: { label: "Low stock", tone: "warning" },
  EXPIRY_WARNING: { label: "Expiring soon", tone: "info" },
  EXPIRY_CRITICAL: { label: "Expiring (critical)", tone: "danger" },
  EXPIRED: { label: "Expired", tone: "danger" },
  RECONCILIATION: { label: "Stock mismatch", tone: "danger" },
};

export const REASON_MIN = 5;

/** KES text (e.g. "25.50") to integer cents; null when not a valid amount. */
export function kesToMinor(value: string): number | null {
  const trimmed = value.trim();
  if (!/^\d+(\.\d{1,2})?$/.test(trimmed)) return null;
  return Math.round(Number(trimmed) * 100);
}

/** A fresh idempotency key for one dispense attempt. */
export function newIdempotencyKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
}
