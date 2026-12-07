import { createFileRoute } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { AlertsPanel } from "@/components/pharmacy/AlertsPanel";

export const Route = createFileRoute("/pharmacy/alerts")({
  head: () => ({ meta: [{ title: "Stock Alerts — MediFlow" }] }),
  component: Page,
});

function Page() {
  return (
    <div>
      <PageHeader title="Stock Alerts" subtitle="Low stock, expiring and expired batches." />
      <AlertsPanel />
    </div>
  );
}
