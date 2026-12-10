import { createFileRoute, Link } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { ResultWorkspace } from "@/components/lab/ResultWorkspace";

/** LAB-16: a senior technologist's amendment of a released result. */
export const Route = createFileRoute("/lab/amendments/$amendmentId")({
  head: () => ({ meta: [{ title: "Amend lab result — MediFlow" }] }),
  component: AmendmentPage,
});

function AmendmentPage() {
  const { amendmentId } = Route.useParams();
  return (
    <div>
      <PageHeader
        title="Amend lab result"
        subtitle="The original released version is kept. A different senior technologist must verify the amendment."
        actions={
          <Link to="/lab/worklist" className="text-sm font-semibold text-primary underline">
            Back to the worklist
          </Link>
        }
      />
      <ResultWorkspace amendmentId={amendmentId} />
    </div>
  );
}
