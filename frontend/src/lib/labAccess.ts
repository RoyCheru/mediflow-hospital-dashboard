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
export const isLabRole = (role: Role | undefined) => !!role && LAB_ROLES.includes(role);
