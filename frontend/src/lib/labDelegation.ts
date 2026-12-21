/** Covering-doctor delegation and critical-escalation display helpers. */
import type { CriticalAlert, DoctorDelegation } from "@/types/lab";

const RULE_LABELS: Record<string, string> = {
  ordering_doctor: "Ordering doctor",
  covering_doctor: "Covering doctor",
  department_head: "Department head",
  "role:admin": "Administrators",
  "role:doctor": "Doctors",
};

export function escalationRuleLabel(rule: string): string {
  if (RULE_LABELS[rule]) return RULE_LABELS[rule];
  const lowered = rule.toLowerCase();
  if (RULE_LABELS[lowered]) return RULE_LABELS[lowered];
  if (lowered.startsWith("role:")) return `Role: ${rule.slice(5)}`;
  if (lowered.startsWith("user:")) return `Doctor user ${rule.slice(5, 13)}…`;
  return rule;
}


export function escalationOutcomeLabel(outcome: string): string {
  switch (outcome) {
    case "closed_amended_normal":
    case "closed_amended_no_longer_critical":
      return "Closed — amended result no longer critical";
    case "notified":
      return "Notified";
    case "failed":
      return "Failed";
    case "skipped":
      return "Skipped";
    case "reassigned":
      return "Reassigned";
    case "not_reached":
      return "Not reached";
    case "acknowledged":
      return "Acknowledged";
    default:
      return outcome;
  }
}

export function reviewAgeLabel(minutes: number): string {
  if (minutes < 60) return `${Math.max(0, Math.round(minutes))} min`;
  const hours = minutes / 60;
  if (hours < 48) return `${hours.toFixed(1)} h`;
  return `${(hours / 24).toFixed(1)} d`;
}

export function deliveryStateLabel(state: string): string {
  switch (state) {
    case "not_reached":
      return "Not reached";
    case "delivered":
      return "Delivered";
    case "failed":
      return "Failed";
    case "pending":
      return "Pending";
    default:
      return state;
  }
}

export function deliveryStateTone(state: string): "success" | "danger" | "warning" | "muted" {
  if (state === "delivered") return "success";
  if (state === "not_reached" || state === "failed") return "danger";
  if (state === "pending") return "warning";
  return "muted";
}

export function delegationStatusTone(
  status: DoctorDelegation["status"],
): "success" | "info" | "warning" | "danger" | "muted" {
  if (status === "active") return "success";
  if (status === "scheduled") return "info";
  if (status === "revoked") return "danger";
  return "muted";
}

export function alertDeliverySummary(alert: CriticalAlert): string {
  const bits = [`Level ${alert.current_level}`];
  if (alert.current_recipient) bits.push(alert.current_recipient);
  if (alert.delivery_state) bits.push(deliveryStateLabel(alert.delivery_state));
  return bits.join(" · ");
}
