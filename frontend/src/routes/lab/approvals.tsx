import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Field, Modal, PageHeader, Panel, inputCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { StatusBadges } from "@/components/lab/StatusBadges";
import { ChangeList } from "@/components/lab/VersionsView";
import { errorMessage } from "@/lib/api/client";
import {
  approveItem,
  bulkApprove,
  discardItem,
  getReferenceData,
  labKeys,
  listApprovals,
  listCatalog,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { canApproveCatalog } from "@/lib/labAccess";

export const Route = createFileRoute("/lab/approvals")({
  head: () => ({ meta: [{ title: "Lab approvals — MediFlow" }] }),
  component: ApprovalsPage,
});

function ApprovalsPage() {
  const { user } = useAuth();
  const approver = canApproveCatalog(user?.role);
  const queryClient = useQueryClient();
  const queue = useQuery({ queryKey: labKeys.approvals, queryFn: listApprovals });
  const [error, setError] = useState<string | null>(null);
  const [bulk, setBulk] = useState(false);
  const act = useMutation<unknown, Error, { kind: "test" | "panel"; id: string; approve: boolean }>(
    {
      mutationFn: ({
        kind,
        id,
        approve,
      }: {
        kind: "test" | "panel";
        id: string;
        approve: boolean;
      }) => (approve ? approveItem(kind, id) : discardItem(kind, id)),
      onSuccess: (_, variables) => {
        toast.success(variables.approve ? "Approved" : "Draft discarded");
        setError(null);
        void queryClient.invalidateQueries({ queryKey: labKeys.all });
      },
      onError: (failure: unknown) => setError(errorMessage(failure)),
    },
  );
  return (
    <div>
      <PageHeader
        title="Approvals"
        subtitle="Drafts submitted for approval, with what changed against the approved version."
        actions={
          approver && (
            <Button variant="outline" onClick={() => setBulk(true)}>
              Approve seeded drafts by department
            </Button>
          )
        }
      />
      {error && (
        <p role="alert" className="mb-3 text-sm text-destructive">
          {error}
        </p>
      )}
      {queue.isLoading ? (
        <LoadingRows rows={3} />
      ) : queue.error ? (
        <ErrorBlock error={queue.error} onRetry={() => void queue.refetch()} />
      ) : (queue.data?.items.length ?? 0) === 0 ? (
        <EmptyBlock title="Nothing waiting" message="Submitted drafts appear here." />
      ) : (
        <div className="space-y-4">
          {queue.data?.items.map((item) => (
            <Panel
              key={item.id}
              title={
                <Link
                  to={item.kind === "test" ? "/lab/tests/$testId" : "/lab/panels/$panelId"}
                  params={item.kind === "test" ? { testId: item.id } : { panelId: item.id }}
                  className="hover:underline"
                >
                  {item.name} ({item.code})
                </Link>
              }
              action={
                approver && (
                  <div className="flex gap-2">
                    <Button
                      size="sm"
                      disabled={act.isPending || item.validation.errors.length > 0}
                      onClick={() => act.mutate({ kind: item.kind, id: item.id, approve: true })}
                    >
                      Approve
                    </Button>
                    {item.has_approved_version && (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => act.mutate({ kind: item.kind, id: item.id, approve: false })}
                      >
                        Discard
                      </Button>
                    )}
                  </div>
                )
              }
            >
              <StatusBadges item={item} />
              <div className="mt-2 grid gap-3 md:grid-cols-2">
                <div>
                  <p className="text-xs font-semibold uppercase text-muted-foreground">
                    {item.changes === null ? "First version" : "Changes since the approved version"}
                  </p>
                  {item.changes === null ? (
                    <p className="text-xs text-muted-foreground">
                      Never approved: the whole definition is new.
                    </p>
                  ) : (
                    <ChangeList changes={item.changes} />
                  )}
                </div>
                <ul className="text-xs" aria-label="Checks">
                  {item.validation.errors.map((message) => (
                    <li key={message} className="text-destructive">
                      ✕ {message}
                    </li>
                  ))}
                  {item.validation.warnings.map((message) => (
                    <li key={message} className="text-warning">
                      ! {message}
                    </li>
                  ))}
                </ul>
              </div>
            </Panel>
          ))}
        </div>
      )}
      {bulk && <BulkDialog onClose={() => setBulk(false)} />}
    </div>
  );
}

/** Bulk approval of untouched seeded drafts in one department, after an explicit list. */
function BulkDialog({ onClose }: { onClose: () => void }) {
  const queryClient = useQueryClient();
  const reference = useQuery({ queryKey: labKeys.reference, queryFn: getReferenceData });
  const [department, setDepartment] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const drafts = useQuery({
    queryKey: labKeys.catalog({
      kind: "test",
      department_id: department,
      status: "draft",
      page_size: 200,
    }),
    queryFn: () =>
      listCatalog({ kind: "test", department_id: department, status: "draft", page_size: 200 }),
    enabled: Boolean(department),
  });
  const candidates = (drafts.data?.items ?? []).filter(
    (item) => item.seed_untouched && item.is_active,
  );
  const run = useMutation({
    mutationFn: () =>
      bulkApprove(
        department,
        candidates.map((item) => item.code),
      ),
    onSuccess: (result) => {
      toast.success(`Approved ${result.approved.length}; skipped ${result.skipped.length}`);
      void queryClient.invalidateQueries({ queryKey: labKeys.all });
      onClose();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  return (
    <Modal
      open
      onClose={onClose}
      wide
      title="Approve seeded drafts"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button
            disabled={!confirmed || candidates.length === 0 || run.isPending}
            onClick={() => run.mutate()}
          >
            {`Approve ${candidates.length} test${candidates.length === 1 ? "" : "s"}`}
          </Button>
        </>
      }
    >
      <Field label="Department">
        <select
          className={inputCls}
          value={department}
          onChange={(event) => {
            setDepartment(event.target.value);
            setConfirmed(false);
          }}
        >
          <option value="">Choose…</option>
          {reference.data?.departments.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </Field>
      {department && (
        <>
          <p className="mt-3 text-sm font-semibold">
            These unedited seed defaults will be approved, each audited:
          </p>
          <ul className="mt-1 list-disc pl-5 text-sm" aria-label="Will be approved">
            {candidates.map((item) => (
              <li key={item.id}>
                {item.name} ({item.code})
                {item.range_required ? " · has parameters without a range" : ""}
              </li>
            ))}
            {candidates.length === 0 && (
              <li className="list-none text-muted-foreground">No untouched seeded drafts here.</li>
            )}
          </ul>
          <label className="mt-3 flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={confirmed}
              onChange={(event) => setConfirmed(event.target.checked)}
            />
            I have reviewed these against the seed review checklist and our laboratory's validated
            methods, ranges and critical limits.
          </label>
        </>
      )}
    </Modal>
  );
}
