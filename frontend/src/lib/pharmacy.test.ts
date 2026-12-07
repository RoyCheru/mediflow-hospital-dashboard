import { describe, expect, it } from "vitest";
import { kesToMinor, newIdempotencyKey } from "./pharmacy";

describe("pharmacy helpers", () => {
  it("turns KES text into integer cents, never floats", () => {
    expect(kesToMinor("25")).toBe(2500);
    expect(kesToMinor("25.5")).toBe(2550);
    expect(kesToMinor("0.07")).toBe(7);
    expect(kesToMinor("12.345")).toBeNull();
    expect(kesToMinor("-3")).toBeNull();
    expect(kesToMinor("abc")).toBeNull();
  });

  it("makes a new idempotency key each time", () => {
    expect(newIdempotencyKey()).not.toBe(newIdempotencyKey());
  });
});
