import { describe, expect, it } from "vitest";
import { flagSummaryText, latestLabResultNotification } from "./labResultsFeed";

describe("flagSummaryText", () => {
  it("lists critical first and leaves out empty groups", () => {
    expect(flagSummaryText({ normal: 3, critical: 2, abnormal: 1 })).toBe(
      "2 critical · 1 abnormal · 3 normal",
    );
    expect(flagSummaryText({ normal: 1 })).toBe("1 normal");
    expect(flagSummaryText({})).toBe("No flagged values");
  });
});

describe("latestLabResultNotification", () => {
  it("picks the newest lab-result notification only", () => {
    const items = [
      { id: "a", event_type: "attachment.uploaded" },
      { id: "b", event_type: "lab.results_released" },
      { id: "c", event_type: "lab.critical_result" },
    ];
    expect(latestLabResultNotification(items)).toBe("b");
    expect(latestLabResultNotification([{ id: "a", event_type: null }])).toBeNull();
    expect(latestLabResultNotification(undefined)).toBeNull();
  });
});
