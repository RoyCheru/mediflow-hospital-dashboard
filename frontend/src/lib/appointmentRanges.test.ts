import { describe, expect, it } from "vitest";
import { DEFAULT_RANGE, parseRange, rangeSummary } from "./appointmentRanges";

describe("appointment ranges", () => {
  it("defaults to today and rejects unknown values", () => {
    expect(DEFAULT_RANGE).toBe("today");
    expect(parseRange(undefined)).toBe("today");
    expect(parseRange("someday")).toBe("today");
    expect(parseRange(3)).toBe("today");
    expect(parseRange("this_week")).toBe("this_week");
    expect(parseRange("all")).toBe("all");
  });

  it("summarises the active range with a count", () => {
    expect(rangeSummary("today", 1)).toBe("Today · 1 appointment");
    expect(rangeSummary("all", 12)).toBe("All dates · 12 appointments");
    expect(rangeSummary("past", undefined)).toBe("Past");
  });
});
