import { describe, expect, it } from "vitest";
import {
  alertDeliverySummary,
  delegationStatusTone,
  deliveryStateLabel,
  deliveryStateTone,
  escalationOutcomeLabel,
  escalationRuleLabel,
  reviewAgeLabel,
} from "./labDelegation";
import type { CriticalAlert } from "@/types/lab";

describe("covering doctor and escalation display helpers", () => {
  it("labels recipient rules without inventing values", () => {
    expect(escalationRuleLabel("ordering_doctor")).toBe("Ordering doctor");
    expect(escalationRuleLabel("covering_doctor")).toBe("Covering doctor");
    expect(escalationRuleLabel("department_head")).toBe("Department head");
    expect(escalationRuleLabel("role:admin")).toBe("Administrators");
    expect(escalationRuleLabel("role:doctor")).toBe("Doctors");
    expect(escalationRuleLabel("user:12345678-aaaa")).toContain("12345678");
  });

  it("formats review age at minute, hour and day scale", () => {
    expect(reviewAgeLabel(0)).toBe("0 min");
    expect(reviewAgeLabel(45)).toBe("45 min");
    expect(reviewAgeLabel(90)).toBe("1.5 h");
    expect(reviewAgeLabel(72 * 60)).toBe("3.0 d");
  });

  it("maps alert delivery states to readable badges", () => {
    expect(deliveryStateLabel("not_reached")).toBe("Not reached");
    expect(deliveryStateTone("not_reached")).toBe("danger");
    expect(deliveryStateTone("delivered")).toBe("success");
    expect(deliveryStateTone("pending")).toBe("warning");
  });

  it("maps delegation statuses to tones", () => {
    expect(delegationStatusTone("active")).toBe("success");
    expect(delegationStatusTone("scheduled")).toBe("info");
    expect(delegationStatusTone("revoked")).toBe("danger");
    expect(delegationStatusTone("ended")).toBe("muted");
  });

  it("labels closed-amended alert history outcomes readably", () => {
    expect(escalationOutcomeLabel("closed_amended_normal")).toBe(
      "Closed — amended result no longer critical",
    );
    expect(escalationOutcomeLabel("closed_amended_no_longer_critical")).toBe(
      "Closed — amended result no longer critical",
    );
    expect(escalationOutcomeLabel("notified")).toBe("Notified");
    expect(escalationOutcomeLabel("reassigned")).toBe("Reassigned");
    expect(escalationOutcomeLabel("custom")).toBe("custom");
  });

  it("summarizes the current alert level, recipient and delivery state", () => {
    const alert = {
      current_level: 2,
      current_recipient: "Dr Cover",
      delivery_state: "not_reached",
    } as CriticalAlert;
    expect(alertDeliverySummary(alert)).toBe("Level 2 · Dr Cover · Not reached");
  });
});
