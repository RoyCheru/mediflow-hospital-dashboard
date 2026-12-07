import { describe, expect, it } from "vitest";
import { pregnancyForm } from "./labPregnancy";

const plain = { pregnancy_sensitive: false };
const sensitive = { pregnancy_sensitive: true };

describe("pregnancyForm", () => {
  it("does not ask outside the pregnancy group", () => {
    expect(pregnancyForm(false, [sensitive], "")).toEqual({
      asks: false,
      required: false,
      choice: "",
      missing: false,
    });
  });

  it("defaults to unknown when no selected test depends on it", () => {
    expect(pregnancyForm(true, [plain], "")).toMatchObject({
      required: false,
      choice: "unknown",
      missing: false,
    });
  });

  it("needs a deliberate choice when a selected test depends on it", () => {
    expect(pregnancyForm(true, [plain, sensitive], "")).toMatchObject({
      required: true,
      choice: "",
      missing: true,
    });
    for (const chosen of ["yes", "no", "unknown"] as const) {
      expect(pregnancyForm(true, [sensitive], chosen)).toMatchObject({
        choice: chosen,
        missing: false,
      });
    }
  });
});
