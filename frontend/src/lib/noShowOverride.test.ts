import { describe, expect, it } from "vitest";
import { isHospitalToday, overrideTargets } from "./noShowOverride";

const now = new Date().toISOString();
const lastWeek = new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString();

describe("no-show override targets mirror the server rules", () => {
  it("knows today's hospital date", () => {
    expect(isHospitalToday(now)).toBe(true);
    expect(isHospitalToday(lastWeek)).toBe(false);
    expect(isHospitalToday(null)).toBe(false);
  });

  it("lets reception check in today's no-shows only", () => {
    expect(overrideTargets("RECEPTIONIST", now)).toEqual(["CHECKED_IN"]);
    expect(overrideTargets("RECEPTIONIST", lastWeek)).toEqual([]);
  });

  it("lets admin restore any date and check in today's only", () => {
    expect(overrideTargets("ADMIN", now)).toEqual(["CHECKED_IN", "SCHEDULED"]);
    expect(overrideTargets("ADMIN", lastWeek)).toEqual(["SCHEDULED"]);
  });

  it("gives other roles nothing", () => {
    for (const role of ["DOCTOR", "CASHIER", "PATIENT", undefined]) {
      expect(overrideTargets(role, now)).toEqual([]);
    }
  });
});
