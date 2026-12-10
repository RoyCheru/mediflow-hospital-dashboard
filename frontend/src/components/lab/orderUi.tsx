import { Badge } from "@/components/kit";
import type {
  LabClearance,
  LabItemStatus,
  LabOrderStatus,
  ResultState,
  SpecimenStatus,
} from "@/types/lab";

/** Labels and badges for lab orders and specimens (LAB-6..9). */

const ITEM_LABEL: Record<LabOrderStatus, string> = {
  draft: "Draft",
  ordered: "Ordered",
  cleared_for_lab: "Awaiting collection",
  sample_collected: "Sample collected",
  sample_received: "Sample received",
  in_processing: "In processing",
  results_entered: "Awaiting verification",
  verified: "Verified and released",
  amended: "Amended",
  cancelled: "Cancelled",
};
const ITEM_TONE: Record<LabOrderStatus, "success" | "warning" | "info" | "muted" | "danger"> = {
  draft: "muted",
  ordered: "warning",
  cleared_for_lab: "info",
  sample_collected: "info",
  sample_received: "info",
  in_processing: "warning",
  results_entered: "info",
  verified: "success",
  amended: "warning",
  cancelled: "danger",
};

export function LabStatusBadge({ status }: { status: LabOrderStatus | LabItemStatus }) {
  return <Badge tone={ITEM_TONE[status]}>{ITEM_LABEL[status]}</Badge>;
}

const CLEARANCE_LABEL: Record<LabClearance, string> = {
  not_cleared: "Not cleared",
  cleared: "Cleared (paid)",
  exempt: "Exempt",
  override: "STAT override",
};

export function ClearanceBadge({ clearance }: { clearance: LabClearance }) {
  const tone =
    clearance === "not_cleared" ? "danger" : clearance === "override" ? "warning" : "success";
  return <Badge tone={tone}>{CLEARANCE_LABEL[clearance]}</Badge>;
}

const SPECIMEN_LABEL: Record<SpecimenStatus, string> = {
  awaiting_collection: "Awaiting collection",
  collected: "Collected",
  received: "Received",
  in_processing: "In processing",
  rejected: "Rejected",
  cancelled: "Cancelled",
};

export function SpecimenBadge({ status }: { status: SpecimenStatus }) {
  const tone =
    status === "rejected" || status === "cancelled"
      ? "danger"
      : status === "awaiting_collection"
        ? "warning"
        : "info";
  return <Badge tone={tone}>{SPECIMEN_LABEL[status]}</Badge>;
}

export function PriorityBadge({ priority }: { priority: "routine" | "stat" }) {
  return priority === "stat" ? <Badge tone="danger">STAT</Badge> : <Badge>routine</Badge>;
}

const RESULT_STATE: Record<
  ResultState,
  [string, "success" | "warning" | "info" | "muted" | "danger"]
> = {
  pending: ["Pending", "muted"],
  in_lab: ["In lab", "info"],
  awaiting_verification: ["Awaiting verification", "warning"],
  released: ["Results released", "success"],
  amended: ["Amended report", "warning"],
  cancelled: ["Cancelled", "danger"],
};

/** LAB-12: what a clinician may know before release: the state, never values. */
export function ResultStateBadge({ state }: { state: ResultState }) {
  const [label, tone] = RESULT_STATE[state];
  return <Badge tone={tone}>{label}</Badge>;
}
