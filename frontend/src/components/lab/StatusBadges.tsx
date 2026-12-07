import { Badge } from "@/components/kit";
import { useAuth } from "@/lib/auth";
import { canSeePricing, needsPriceMessage } from "@/lib/labAccess";
import type { CatalogItem } from "@/types/lab";

const WORKFLOW = {
  draft: { label: "Draft", tone: "muted" },
  pending_approval: { label: "Awaiting approval", tone: "warning" },
  approved: { label: "Approved", tone: "success" },
} as const;

/**
 * Draft / approved / inactive, range required, needs price (lab manager and
 * admin only), LOINC pending, seed default. ``explain`` adds the needs-price
 * message next to the badges (the test and panel pages).
 */
export function StatusBadges({ item, explain = false }: { item: CatalogItem; explain?: boolean }) {
  const { user } = useAuth();
  const workflow = WORKFLOW[item.workflow_status];
  const needsPrice = item.needs_price && canSeePricing(user?.role);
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
      {needsPrice && (
        <span title={needsPriceMessage(item.kind)}>
          <Badge tone="warning">Needs price</Badge>
        </span>
      )}
      {needsPrice && explain && (
        <span className="text-xs text-muted-foreground">{needsPriceMessage(item.kind)}</span>
      )}
      {item.loinc_pending && <Badge tone="muted">LOINC pending</Badge>}
      {item.is_sensitive && <Badge tone="danger">Sensitive</Badge>}
      {item.seed_untouched && <Badge tone="info">Seed default</Badge>}
    </span>
  );
}
