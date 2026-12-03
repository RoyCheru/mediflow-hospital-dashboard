import { Badge } from "@/components/kit";
import type { LabClearance, LabItemStatus, LabOrderStatus, SpecimenStatus } from "@/types/lab";

/** Labels and badges for lab orders and specimens (LAB-6..9). */

const ITEM_LABEL: Record<LabOrderStatus, string> = {
  draft: "Draft",
  ordered: "Ordered",
  cleared_for_lab: "Awaiting collection",
  sample_collected: "Sample collected",
  sample_received: "Sample received",
  in_processing: "In processing",
  results_entered: "Results entered",
  verified: "Verified",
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
