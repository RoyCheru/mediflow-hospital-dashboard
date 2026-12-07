import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Field, Modal, PageHeader, Panel, inputCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { PreviewPanel } from "@/components/lab/PreviewPanel";
import { StatusBadges } from "@/components/lab/StatusBadges";
import {
  BasicsTab,
  FormulasTab,
  LoincTab,
  ParametersTab,
  RangesTab,
  RulesTab,
  SourceNote,
  ValidationBox,
} from "@/components/lab/TestEditor";
import { VersionsView } from "@/components/lab/VersionsView";
import { errorMessage } from "@/lib/api/client";
import {
  approveItem,
  discardItem,
  duplicateLabTest,
  getLabTest,
  labKeys,
  setActive,
  submitItem,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { BillingLinkCard } from "@/components/lab/BillingLinkCard";
import { canApproveCatalog, canEditCatalog } from "@/lib/labAccess";
import { cn } from "@/lib/utils";

const TABS = [
  ["basics", "Basics"],
  ["parameters", "Parameters"],
  ["ranges", "Reference ranges"],
  ["rules", "Interpretation rules"],
  ["formulas", "Calculated fields"],
  ["loinc", "LOINC"],
  ["versions", "Versions"],
] as const;
type Tab = (typeof TABS)[number][0];

export const Route = createFileRoute("/lab/tests/$testId")({
  validateSearch: (search: Record<string, unknown>): { tab?: Tab } => ({
    tab: TABS.some(([id]) => id === search["tab"]) ? (search["tab"] as Tab) : "basics",
  }),
  head: () => ({ meta: [{ title: "Lab test — MediFlow" }] }),
  component: TestPage,
});

function TestPage() {
  const { testId } = Route.useParams();
  const { tab = "basics" } = Route.useSearch();
  const navigate = useNavigate({ from: "/lab/tests/$testId" });
  const { user } = useAuth();
  const editable = canEditCatalog(user?.role);
  const approver = canApproveCatalog(user?.role);
  const queryClient = useQueryClient();
  const test = useQuery({ queryKey: labKeys.test(testId), queryFn: () => getLabTest(testId) });
  const [error, setError] = useState<string | null>(null);
  const [duplicating, setDuplicating] = useState(false);
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: labKeys.all });
  };
  const action = useMutation({
    mutationFn: async (kind: "submit" | "approve" | "discard" | "activate" | "deactivate") => {
      if (kind === "submit") return submitItem("test", testId);
      if (kind === "approve") return approveItem("test", testId);
      if (kind === "discard") return discardItem("test", testId);
      return setActive("test", testId, kind === "activate");
    },
    onSuccess: (_, kind) => {
      setError(null);
      toast.success(
        {
          submit: "Submitted for approval",
          approve: "Approved: a new immutable version was created",
          discard: "Draft discarded; the approved version is restored",
          activate: "Test activated",
          deactivate: "Test deactivated",
        }[kind],
      );
      refresh();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });

  if (test.isLoading) return <LoadingRows rows={6} />;
  if (test.error || !test.data)
    return <ErrorBlock error={test.error} onRetry={() => void test.refetch()} />;
  const data = test.data;

  return (
    <div>
      <PageHeader
        title={data.name}
        subtitle={`${data.code} · ${data.department?.name ?? ""} · ${data.specimen_type?.name ?? ""}`}
        actions={
          <div className="flex flex-wrap gap-2">
            {editable && data.workflow_status === "draft" && (
              <Button onClick={() => action.mutate("submit")} disabled={action.isPending}>
                Submit for approval
              </Button>
            )}
            {approver && data.workflow_status === "pending_approval" && (
              <Button onClick={() => action.mutate("approve")} disabled={action.isPending}>
                Approve
              </Button>
            )}
            {approver && data.workflow_status !== "approved" && data.has_approved_version && (
              <Button variant="outline" onClick={() => action.mutate("discard")}>
                Discard draft
              </Button>
            )}
            {editable && (
              <>
                <Button variant="outline" onClick={() => setDuplicating(true)}>
                  Duplicate
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => action.mutate(data.is_active ? "deactivate" : "activate")}
                >
                  {data.is_active ? "Deactivate" : "Activate"}
                </Button>
              </>
            )}
          </div>
        }
      />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <StatusBadges item={data} explain />
        {!editable && (
          <span className="text-xs text-muted-foreground">Read-only for your role</span>
        )}
        <Link to="/lab/catalog" className="ml-auto text-sm text-primary hover:underline">
          Back to catalog
        </Link>
      </div>
      {error && (
        <p role="alert" className="mb-3 text-sm font-medium text-destructive">
          {error}
        </p>
      )}
      <SourceNote test={data} />
      <ValidationBox test={data} />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0">
          <div className="mb-4 flex flex-wrap gap-2" role="tablist">
            {TABS.map(([id, label]) => (
              <button
                key={id}
                role="tab"
                aria-selected={tab === id}
                onClick={() => void navigate({ search: { tab: id }, replace: true })}
                className={cn(
                  "rounded-xl px-3 py-1.5 text-sm font-semibold transition-colors",
                  tab === id
                    ? "bg-primary text-primary-foreground shadow-glow"
                    : "bg-secondary text-muted-foreground hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
          <Panel>
            {tab === "basics" && <BasicsTab test={data} editable={editable} />}
            {tab === "parameters" && <ParametersTab test={data} editable={editable} />}
            {tab === "ranges" && <RangesTab test={data} editable={editable} />}
            {tab === "rules" && <RulesTab test={data} editable={editable} />}
            {tab === "formulas" && <FormulasTab test={data} editable={editable} />}
            {tab === "loinc" && <LoincTab test={data} editable={editable} />}
            {tab === "versions" && <VersionsView kind="test" id={data.id} />}
          </Panel>
        </div>
        <div className="space-y-6">
          <PreviewPanel test={data} />
          <BillingLinkCard
            key={data.billing_service?.id ?? "none"}
            kind="test"
            id={data.id}
            current={data.billing_service}
            canEdit={user?.role === "ADMIN"}
          />
        </div>
      </div>
      {duplicating && <DuplicateDialog testId={data.id} onClose={() => setDuplicating(false)} />}
    </div>
  );
}

function DuplicateDialog({ testId, onClose }: { testId: string; onClose: () => void }) {
  const navigate = useNavigate();
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () => duplicateLabTest(testId, { code: code.trim() }),
    onSuccess: (copy) => {
      toast.success("Duplicated as a new draft");
      onClose();
      void navigate({ to: "/lab/tests/$testId", params: { testId: copy.id } });
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      title="Duplicate test"
      footer={
        <Button onClick={() => run.mutate()} disabled={!code.trim() || run.isPending}>
          Duplicate
        </Button>
      }
    >
      <Field label="New code">
        <input
          className={inputCls}
          value={code}
          onChange={(event) => setCode(event.target.value)}
        />
      </Field>
      {error && <p className="mt-2 text-sm text-destructive">{error}</p>}
    </Modal>
  );
}
