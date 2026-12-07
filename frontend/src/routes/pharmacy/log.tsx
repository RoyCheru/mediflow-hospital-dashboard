import { createFileRoute } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { DispensingLog } from "@/components/pharmacy/DispensingLog";

export const Route = createFileRoute("/pharmacy/log")({
  head: () => ({ meta: [{ title: "Dispensing Log — MediFlow" }] }),
  component: Page,
});

function Page() {
  return (
    <div>
      <PageHeader
        title="Dispensing Log"
        subtitle="Every batch dispensed or returned, append-only."
      />
      <DispensingLog />
    </div>
  );
}
