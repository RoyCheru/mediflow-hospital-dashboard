import { createFileRoute } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { AwaitingReviewWidget } from "@/components/doctor/AwaitingReviewWidget";
import { requireRole } from "@/lib/roleGuard";

export const Route = createFileRoute("/doctor/awaiting-review")({
  beforeLoad: requireRole(["DOCTOR"]),
  head: () => ({ meta: [{ title: "Results awaiting review — MediFlow" }] }),
  component: AwaitingReviewPage,
});

function AwaitingReviewPage() {
  return (
    <div>
      <PageHeader
        title="Results awaiting review"
        subtitle="Released ordinary results on your orders and those you are covering. Reviewing does not gate release, trends or billing."
      />
      <AwaitingReviewWidget full />
    </div>
  );
}
