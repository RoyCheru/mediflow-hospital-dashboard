import { createFileRoute } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { MonitoringReviewSection } from "@/components/doctor/MonitoringReviewSection";

export const Route = createFileRoute("/doctor/monitoring-panels")({
  head: () => ({ meta: [{ title: "Monitoring panels — MediFlow" }] }),
  component: Page,
});

function Page() {
  return (
    <div>
      <PageHeader
        title="Monitoring panels"
        subtitle="Review and approve monitoring panels if you are the designated clinical reviewer."
      />
      <MonitoringReviewSection />
    </div>
  );
}
