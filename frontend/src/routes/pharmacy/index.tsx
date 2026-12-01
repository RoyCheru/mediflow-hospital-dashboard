import { createFileRoute } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { InventoryPanel } from "@/components/pharmacy/InventoryPanel";

export const Route = createFileRoute("/pharmacy/")({
  head: () => ({ meta: [{ title: "Inventory — MediFlow" }] }),
  component: Page,
});

function Page() {
  return (
    <div>
      <PageHeader title="Inventory" subtitle="Drugs, batches, expiry and prices." />
      <InventoryPanel />
    </div>
  );
}
