import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AuditPayload } from "./AuditPayload";

describe("audit modal payload rendering", () => {
  it("audit modal hides sensitive sentinels and shows redaction label", () => {
    const redacted = {
      redacted: true,
      status: "released",
      item_id: "11111111-2222-3333-4444-555555555555",
      results: {
        zzs: { redacted: true, field_names: ["value_numeric"], value_present: true },
      },
    };
    const { container } = render(<AuditPayload payload={redacted} label="After" />);
    expect(screen.getByText("Sensitive result details redacted")).toBeInTheDocument();
    expect(container.textContent).toContain("released");
    expect(container.textContent).toContain("zzs");
    expect(container.textContent).not.toContain("ZZ-SENTINEL-TEST");
    expect(container.textContent).not.toContain("7.7777");
  });

  it("keeps non-sensitive before/after values visible per AUD-1", () => {
    const payload = {
      status: "released",
      value_numeric: 7.7777,
      parameter: "k",
    };
    const { container } = render(<AuditPayload payload={payload} label="After" />);
    expect(screen.queryByText("Sensitive result details redacted")).not.toBeInTheDocument();
    expect(container.textContent).toContain("7.7777");
  });
});
