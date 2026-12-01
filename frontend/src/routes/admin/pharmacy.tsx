import { createFileRoute, Link } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { AlertsPanel, ReconciliationPanel } from "@/components/pharmacy/AlertsPanel";
import { DispensingLog } from "@/components/pharmacy/DispensingLog";
import { InventoryPanel } from "@/components/pharmacy/InventoryPanel";
import { cn } from "@/lib/utils";

const TABS = [
  ["inventory", "Inventory"],
  ["alerts", "Alerts"],
  ["log", "Dispensing log"],
  ["reconciliation", "Reconciliation"],
] as const;
type Tab = (typeof TABS)[number][0];

/** Admin view of the pharmacy: everything except dispensing (separation of duties). */
export const Route = createFileRoute("/admin/pharmacy")({
  validateSearch: (search: Record<string, unknown>): { tab?: Tab } => ({
    tab: TABS.some(([id]) => id === search["tab"]) ? (search["tab"] as Tab) : "inventory",
  }),
  head: () => ({ meta: [{ title: "Pharmacy — MediFlow" }] }),
  component: Page,
});

function Page() {
  const { tab = "inventory" } = Route.useSearch();
  return (
    <div>
      <PageHeader
        title="Pharmacy"
        subtitle="Inventory, alerts, the dispensing log and stock reconciliation. Pharmacists dispense."
      />
      <div className="mb-6 flex flex-wrap gap-2">
        {TABS.map(([id, label]) => (
          <Link
            key={id}
            to="/admin/pharmacy"
            search={{ tab: id }}
            className={cn(
              "inline-flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors",
              tab === id
                ? "bg-primary text-primary-foreground shadow-glow"
                : "bg-secondary text-muted-foreground hover:text-foreground",
            )}
          >
            {label}
          </Link>
        ))}
      </div>
      {tab === "inventory" && <InventoryPanel />}
      {tab === "alerts" && <AlertsPanel />}
      {tab === "log" && <DispensingLog />}
      {tab === "reconciliation" && <ReconciliationPanel />}
    </div>
  );
}
