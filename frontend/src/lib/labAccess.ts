import type { Role } from "@/types/api";

/**
 * LAB-1, mirrors backend/app/lab/permissions.py. The server enforces these;
 * the UI only hides what the server would refuse.
 */
export const LAB_ROLES: Role[] = ["LAB_TECHNICIAN", "SENIOR_LAB_TECHNOLOGIST", "LAB_MANAGER"];
export const LAB_AREA_ROLES: Role[] = [...LAB_ROLES, "ADMIN"];

export const canEditCatalog = (role: Role | undefined) => role === "LAB_MANAGER";
export const canApproveCatalog = (role: Role | undefined) => role === "LAB_MANAGER";
export const canViewLabSettings = (role: Role | undefined) =>
  role === "LAB_MANAGER" || role === "ADMIN";
export const canEditLabSettings = (role: Role | undefined) => role === "LAB_MANAGER";
/** LAB-1: the admin may change only the self-verification setting. */
export const canEditSelfVerifySetting = (role: Role | undefined) =>
  role === "LAB_MANAGER" || role === "ADMIN";
/** Covering-doctor escalation settings are shared by the lab manager and admin. */
export const canEditEscalationSettings = (role: Role | undefined) =>
  role === "LAB_MANAGER" || role === "ADMIN";
/** UAT POT-1: who is shown the "Needs price" badge (only the admin links a price). */
export const canSeePricing = (role: Role | undefined) => role === "LAB_MANAGER" || role === "ADMIN";
export const canExportCatalog = (role: Role | undefined) =>
  role === "LAB_MANAGER" || role === "ADMIN";
export const canImportPrices = (role: Role | undefined) => role === "ADMIN";
/** Why a test or panel is not offered to doctors. */
export const needsPriceMessage = (kind: "test" | "panel") =>
  `An administrator must link this ${kind} to a priced service`;
/** Add units to the managed unit list (reference data). */
export const canManageUnits = (role: Role | undefined) =>
  role === "LAB_MANAGER" || role === "ADMIN";
export const isLabRole = (role: Role | undefined) => !!role && LAB_ROLES.includes(role);

// Phase 2 (mirrors the order and specimen sets in permissions.py).
export const canHandleSpecimens = (role: Role | undefined) =>
  role === "LAB_TECHNICIAN" || role === "SENIOR_LAB_TECHNOLOGIST";
export const canOverrideClearance = (role: Role | undefined) =>
  role === "DOCTOR" ||
  role === "LAB_TECHNICIAN" ||
  role === "SENIOR_LAB_TECHNOLOGIST" ||
  role === "ADMIN";
export const canCancelLabOrder = (role: Role | undefined) =>
  role === "DOCTOR" ||
  role === "SENIOR_LAB_TECHNOLOGIST" ||
  role === "LAB_MANAGER" ||
  role === "ADMIN";

// Phase 3 (mirrors the result sets in permissions.py).
export const canEnterResults = (role: Role | undefined) =>
  role === "LAB_TECHNICIAN" || role === "SENIOR_LAB_TECHNOLOGIST";
export const canVerifyResults = (role: Role | undefined) => role === "SENIOR_LAB_TECHNOLOGIST";
export const canRecordCommunication = canEnterResults;
export const canAcknowledgeCritical = (role: Role | undefined) =>
  role === "DOCTOR" || role === "ADMIN";
