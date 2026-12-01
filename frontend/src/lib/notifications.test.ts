import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

function read(relativePath: string) {
  return readFileSync(fileURLToPath(new URL(relativePath, import.meta.url)), "utf8");
}

describe("notification data sources", () => {
  it("ships no sample data modules (notifications or otherwise)", () => {
    for (const module of ["data.ts", "doctor-data.ts"]) {
      expect(existsSync(fileURLToPath(new URL(module, import.meta.url)))).toBe(false);
    }
  });

  it("reads the bell and inbox from the server notification API", () => {
    const api = read("api/notifications.ts");
    expect(api).toContain('"/notifications"');
    expect(api).toContain('"/notifications/unread-count"');
    expect(api).toContain('"/admin/notification-channels"');
    expect(api).toContain('"/admin/notification-rules"');
    expect(api).toContain('"/admin/notification-deliveries"');
  });
});
