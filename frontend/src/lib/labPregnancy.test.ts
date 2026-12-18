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

  it("requires explicit confirmation of a suggested active pregnancy", () => {
    expect(pregnancyForm(true, [plain], "", true)).toEqual({
      asks: true,
      required: false,
      choice: "",
      missing: true,
    });
    expect(pregnancyForm(true, [plain], "yes", true)).toMatchObject({
      choice: "yes",
      missing: false,
    });
    expect(pregnancyForm(true, [plain], "no", true)).toMatchObject({
      choice: "no",
      missing: false,
    });
    expect(pregnancyForm(false, [plain], "", true).missing).toBe(false);
  });
});
