import { Badge } from "@/components/kit";
import type { CatalogItem } from "@/types/lab";

const WORKFLOW = {
  draft: { label: "Draft", tone: "muted" },
  pending_approval: { label: "Awaiting approval", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
} as const;

/** Draft / approved / inactive, range required, LOINC pending, seed default. */
export function StatusBadges({ item }: { item: CatalogItem }) {
  const workflow = WORKFLOW[item.workflow_status];
  return (
    <span className="flex flex-wrap gap-1">
      {!item.is_active ? (
        <Badge tone="muted">Inactive</Badge>
      ) : (
        <Badge tone={workflow.tone}>{workflow.label}</Badge>
      )}
      {item.current_version_number !== null && item.workflow_status !== "approved" && (
        <Badge tone="info">{`v${item.current_version_number} approved`}</Badge>
      )}
      {item.range_required && <Badge tone="warning">Range required</Badge>}
      {item.loinc_pending && <Badge tone="muted">LOINC pending</Badge>}
      {item.is_sensitive && <Badge tone="danger">Sensitive</Badge>}
      {item.seed_untouched && <Badge tone="info">Seed default</Badge>}
    </span>
  );
}
