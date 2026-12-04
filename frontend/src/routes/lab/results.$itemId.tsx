import { createFileRoute, Link } from "@tanstack/react-router";
import { PageHeader } from "@/components/kit";
import { ResultWorkspace } from "@/components/lab/ResultWorkspace";

/** LAB-10 to LAB-13: result entry and verification for one ordered test. */
export const Route = createFileRoute("/lab/results/$itemId")({
  head: () => ({ meta: [{ title: "Lab results — MediFlow" }] }),
  component: ResultsPage,
});

function ResultsPage() {
  const { itemId } = Route.useParams();
  return (
    <div>
      <PageHeader
        title="Lab results"
        subtitle="Values save as drafts while you type. Submitting locks entry for verification."
        actions={
          <Link to="/lab/worklist" className="text-sm font-semibold text-primary underline">
            Back to the worklist
          </Link>
        }
      />
      <ResultWorkspace itemId={itemId} />
    </div>
  );
}
