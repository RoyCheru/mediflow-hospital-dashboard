import { createFileRoute, Link } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, X } from "lucide-react";
import { toast } from "sonner";
import { Badge, Field, PageHeader, Panel, inputCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { BillingLinkCard } from "@/components/lab/BillingLinkCard";
import { StatusBadges } from "@/components/lab/StatusBadges";
import { ValidationBox } from "@/components/lab/TestEditor";
import { VersionsView } from "@/components/lab/VersionsView";
import { errorMessage } from "@/lib/api/client";
import {
  approveItem,
  discardItem,
  getLabPanel,
  labKeys,
  listCatalog,
  submitItem,
  updateLabPanel,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { canApproveCatalog, canEditCatalog } from "@/lib/labAccess";

export const Route = createFileRoute("/lab/panels/$panelId")({
  head: () => ({ meta: [{ title: "Lab panel — MediFlow" }] }),
  component: PanelPage,
});

/** Panel builder: compose and order tests into a panel (LAB-2). */
function PanelPage() {
  const { panelId } = Route.useParams();
  const { user } = useAuth();
  const editable = canEditCatalog(user?.role);
  const approver = canApproveCatalog(user?.role);
  const queryClient = useQueryClient();
  const panel = useQuery({ queryKey: labKeys.panel(panelId), queryFn: () => getLabPanel(panelId) });
  const tests = useQuery({
    queryKey: labKeys.catalog({ kind: "test", page_size: 200 }),
    queryFn: () => listCatalog({ kind: "test", page_size: 200 }),
  });
  const [members, setMembers] = useState<string[]>([]);
  const [adding, setAdding] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (panel.data) setMembers(panel.data.members.map((member) => member.test_id));
  }, [panel.data]);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: labKeys.all });
  const save = useMutation({
    mutationFn: () => updateLabPanel(panelId, { test_ids: members }),
    onSuccess: () => {
      toast.success("Panel saved as draft");
      setError(null);
      refresh();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const action = useMutation<unknown, Error, "submit" | "approve" | "discard">({
    mutationFn: (kind: "submit" | "approve" | "discard") =>
      kind === "submit"
        ? submitItem("panel", panelId)
        : kind === "approve"
          ? approveItem("panel", panelId)
          : discardItem("panel", panelId),
    onSuccess: () => {
      setError(null);
      toast.success("Done");
      refresh();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  if (panel.isLoading) return <LoadingRows rows={4} />;
  if (panel.error || !panel.data)
    return <ErrorBlock error={panel.error} onRetry={() => void panel.refetch()} />;
  const data = panel.data;
  const byId = new Map((tests.data?.items ?? []).map((item) => [item.id, item]));
  const move = (index: number, to: number) => {
    if (to < 0 || to >= members.length) return;
    const next = [...members];
    const [item] = next.splice(index, 1);
    next.splice(to, 0, item as string);
    setMembers(next);
  };
  const dirty = JSON.stringify(members) !== JSON.stringify(data.members.map((m) => m.test_id));
  return (
    <div>
      <PageHeader
        title={data.name}
        subtitle={`${data.code} · panel · ${data.department?.name ?? ""}`}
        actions={
          <div className="flex gap-2">
            {editable && data.workflow_status === "draft" && !dirty && (
              <Button onClick={() => action.mutate("submit")}>Submit for approval</Button>
            )}
            {approver && data.workflow_status === "pending_approval" && (
              <Button onClick={() => action.mutate("approve")}>Approve</Button>
            )}
            {approver && data.workflow_status !== "approved" && data.has_approved_version && (
              <Button variant="outline" onClick={() => action.mutate("discard")}>
                Discard draft
              </Button>
            )}
          </div>
        }
      />
      <div className="mb-3 flex items-center gap-2">
        <StatusBadges item={data} explain />
        <Link to="/lab/catalog" className="ml-auto text-sm text-primary hover:underline">
          Back to catalog
        </Link>
      </div>
      {error && (
        <p role="alert" className="mb-3 text-sm text-destructive">
          {error}
        </p>
      )}
      <ValidationBox test={data} />
      <div className="grid gap-6 xl:grid-cols-2">
        <Panel title="Tests in this panel">
          <ol className="space-y-2" aria-label="Panel tests">
            {members.map((testId, index) => {
              const item = byId.get(testId);
              return (
                <li
                  key={testId}
                  className="flex items-center gap-2 rounded-xl border border-border p-2 text-sm"
                >
                  <span className="w-6 text-muted-foreground">{index + 1}</span>
                  <span className="min-w-0 flex-1">
                    {item?.name ?? testId}
                    {item && !item.has_approved_version && (
                      <Badge tone="warning">Not approved yet</Badge>
                    )}
                  </span>
                  {editable && (
                    <>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="Up"
                        onClick={() => move(index, index - 1)}
                      >
                        <ArrowUp />
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="Down"
                        onClick={() => move(index, index + 1)}
                      >
                        <ArrowDown />
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        aria-label="Remove"
                        onClick={() => setMembers(members.filter((id) => id !== testId))}
                      >
                        <X />
                      </Button>
                    </>
                  )}
                </li>
              );
            })}
          </ol>
          {editable && (
            <div className="mt-3 flex items-end gap-2">
              <Field label="Add a test">
                <select
                  className={inputCls}
                  value={adding}
                  onChange={(event) => setAdding(event.target.value)}
                  aria-label="Add a test"
                >
                  <option value="">Choose…</option>
                  {(tests.data?.items ?? [])
                    .filter((item) => !members.includes(item.id) && item.is_active)
                    .map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name} ({item.code})
                      </option>
                    ))}
                </select>
              </Field>
              <Button
                variant="outline"
                disabled={!adding}
                onClick={() => {
                  setMembers([...members, adding]);
                  setAdding("");
                }}
              >
                Add
              </Button>
              <Button disabled={!dirty || save.isPending} onClick={() => save.mutate()}>
                Save panel
              </Button>
            </div>
          )}
        </Panel>
        <Panel title="Versions">
          <VersionsView kind="panel" id={data.id} />
        </Panel>
        <BillingLinkCard
          key={data.billing_service?.id ?? "none"}
          kind="panel"
          id={data.id}
          current={data.billing_service}
          canEdit={user?.role === "ADMIN"}
        />
      </div>
    </div>
  );
}
