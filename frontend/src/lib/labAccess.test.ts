import { describe, expect, it } from "vitest";
import {
  canApproveCatalog,
  canEditCatalog,
  canEditLabSettings,
  canManageUnits,
  canViewLabSettings,
} from "./labAccess";

describe("lab access mirrors the server", () => {
  it("lets only the lab manager edit and approve", () => {
    for (const role of ["ADMIN", "LAB_TECHNICIAN", "SENIOR_LAB_TECHNOLOGIST", "DOCTOR"] as const) {
      expect(canEditCatalog(role)).toBe(false);
      expect(canApproveCatalog(role)).toBe(false);
    }
    expect(canEditCatalog("LAB_MANAGER")).toBe(true);
    expect(canApproveCatalog("LAB_MANAGER")).toBe(true);
  });

  it("shows settings to the lab manager and admin; only the manager edits", () => {
    expect(canViewLabSettings("ADMIN")).toBe(true);
    expect(canEditLabSettings("ADMIN")).toBe(false);
    expect(canViewLabSettings("LAB_TECHNICIAN")).toBe(false);
    expect(canEditLabSettings("LAB_MANAGER")).toBe(true);
  });
});

describe("canManageUnits", () => {
  it("lets the lab manager and the admin add units, nobody else", () => {
    expect(canManageUnits("LAB_MANAGER")).toBe(true);
    expect(canManageUnits("ADMIN")).toBe(true);
    for (const role of [
      "SENIOR_LAB_TECHNOLOGIST",
      "LAB_TECHNICIAN",
      "DOCTOR",
      "CASHIER",
    ] as const) {
      expect(canManageUnits(role)).toBe(false);
    }
  });
});
