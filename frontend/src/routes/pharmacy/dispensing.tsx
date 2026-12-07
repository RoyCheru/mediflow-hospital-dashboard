import { createFileRoute } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { DispensingQueue } from "@/components/pharmacy/DispensingQueue";

export const Route = createFileRoute("/pharmacy/dispensing")({
  head: () => ({ meta: [{ title: "Dispensing Queue — MediFlow" }] }),
  component: Page,
});

function Page() {
  return (
    <div>
      <PageHeader
        title="Dispensing Queue"
        subtitle="Prescriptions awaiting dispensing, first expiry first out."
      />
      <DispensingQueue />
    </div>
  );
}
