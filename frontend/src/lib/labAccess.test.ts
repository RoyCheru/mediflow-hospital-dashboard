import { describe, expect, it } from "vitest";
import {
  canApproveCatalog,
  canEditCatalog,
  canEditEscalationSettings,
  canEditLabSettings,
  canExportCatalog,
  canImportPrices,
  canManageUnits,
  canSeePricing,
  needsPriceMessage,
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
    expect(canEditEscalationSettings("ADMIN")).toBe(true);
    expect(canEditEscalationSettings("LAB_MANAGER")).toBe(true);
    expect(canEditEscalationSettings("DOCTOR")).toBe(false);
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

describe("canSeePricing", () => {
  it("shows the Needs price badge to the lab manager and the admin only", () => {
    expect(canSeePricing("LAB_MANAGER")).toBe(true);
    expect(canSeePricing("ADMIN")).toBe(true);
    for (const role of ["SENIOR_LAB_TECHNOLOGIST", "LAB_TECHNICIAN", "DOCTOR"] as const) {
      expect(canSeePricing(role)).toBe(false);
    }
  });

  it("says who can price a test or a panel", () => {
    expect(needsPriceMessage("test")).toBe(
      "An administrator must link this test to a priced service",
    );
    expect(needsPriceMessage("panel")).toBe(
      "An administrator must link this panel to a priced service",
    );
  });
});

describe("bulk catalog access", () => {
  it("lets the lab manager and admin export, and only the admin import prices", () => {
    expect(canExportCatalog("LAB_MANAGER")).toBe(true);
    expect(canExportCatalog("ADMIN")).toBe(true);
    expect(canExportCatalog("LAB_TECHNICIAN")).toBe(false);
    expect(canImportPrices("ADMIN")).toBe(true);
    expect(canImportPrices("LAB_MANAGER")).toBe(false);
    expect(canImportPrices("DOCTOR")).toBe(false);
  });
});
