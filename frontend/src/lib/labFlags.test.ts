import { describe, expect, it } from "vitest";
import { provisionalFlag } from "@/lib/labFlags";

const range = {
  low: 3.5,
  high: 5.1,
  critical_low: 2.5,
  critical_high: 6.5,
  normal_text: null,
  text: "3.5 – 5.1",
};

describe("provisionalFlag", () => {
  it("matches the server's boundaries", () => {
    expect(provisionalFlag(2.5, range)).toBe("critical_low");
    expect(provisionalFlag(2.6, range)).toBe("low");
    expect(provisionalFlag(3.5, range)).toBe("normal");
    expect(provisionalFlag(5.1, range)).toBe("normal");
    expect(provisionalFlag(5.2, range)).toBe("high");
    expect(provisionalFlag(6.5, range)).toBe("critical_high");
  });

  it("never flags without a range", () => {
    expect(provisionalFlag(99, null)).toBe("none");
    expect(
      provisionalFlag(1, {
        ...range,
        low: null,
        high: null,
        critical_low: null,
        critical_high: null,
      }),
    ).toBe("none");
  });
});
