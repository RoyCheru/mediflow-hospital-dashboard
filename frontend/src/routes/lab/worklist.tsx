import { createFileRoute, Link } from "@tanstack/react-router";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  DetailRow,
  Field,
  Modal,
  PageHeader,
  Panel,
  inputCls,
  textareaCls,
} from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { ReasonDialog } from "@/components/lab/LabOrdersPanel";
import {
  CompletedTab,
  CriticalAlertsView,
  OverdueReviewView,
  VerificationTab,
} from "@/components/lab/ResultQueues";
import {
  ClearanceBadge,
  LabStatusBadge,
  PriorityBadge,
  SpecimenBadge,
} from "@/components/lab/orderUi";
import { elapsedSince } from "@/lib/elapsed";
import { errorMessage } from "@/lib/api/client";
import {
  cancelLabOrder,
  collectSpecimen,
  getSpecimenLabel,
  getWorklistSummary,
  labKeys,
  listIncoming,
  listProcessing,
  listRejectionReasons,
  overrideLabOrder,
  processSpecimen,
  receiveSpecimen,
  rejectSpecimen,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { canCancelLabOrder, canHandleSpecimens, canOverrideClearance } from "@/lib/labAccess";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";
import type { LabOrder, LabSpecimen, ProcessingRow } from "@/types/lab";

/** LAB-18: the Laboratory Portal: alert bar and the four worklist tabs. */
export const Route = createFileRoute("/lab/worklist")({
  head: () => ({ meta: [{ title: "Lab worklist — MediFlow" }] }),
  component: WorklistPage,
});

type Tab = "incoming" | "processing" | "verification" | "completed" | "critical" | "overdue";
type Filter = "" | "stat" | "awaiting" | "in_processing" | "verification" | "critical";

const TABS: { id: Tab; label: string }[] = [
  { id: "incoming", label: "Incoming Orders" },
  { id: "processing", label: "Sample Processing" },
  { id: "verification", label: "Verification Queue" },
  { id: "completed", label: "Completed and Reports" },
];

function WorklistPage() {
  const { user } = useAuth();
  const [tab, setTab] = useState<Tab>("incoming");
  const [filter, setFilter] = useState<Filter>("");
  const summary = useQuery({
    queryKey: labKeys.summary,
    queryFn: getWorklistSummary,
    refetchInterval: 30_000,
  });
  const kpis: {
    id: Filter;
    label: string;
    value: number | undefined;
    tab?: Tab;
  }[] = [
    { id: "stat", label: "STAT orders", value: summary.data?.stat },
    {
      id: "awaiting",
      label: "Awaiting collection",
      value: summary.data?.awaiting_collection,
      tab: "incoming",
    },
    {
      id: "in_processing",
      label: "In processing",
      value: summary.data?.in_processing,
      tab: "processing",
    },
    {
      id: "verification",
      label: "Pending verification",
      value: summary.data?.pending_verification,
      tab: "verification",
    },
    {
      id: "critical",
      label: "Critical alerts",
      value: summary.data?.critical_alerts,
      tab: "critical",
    },
  ];
  return (
    <div>
      <PageHeader
        title="Lab worklist"
        subtitle="Incoming orders, sample processing, verification and released results."
      />
      <div className="mb-4 grid grid-cols-2 gap-3 md:grid-cols-5" aria-label="Lab alerts">
        {kpis.map((kpi) => {
          const active = filter === kpi.id;
          return (
            <button
              key={kpi.id}
              type="button"
              aria-pressed={active}
              title="Filter the worklist"
              onClick={() => {
                setFilter(active ? "" : kpi.id);
                if (kpi.tab) setTab(active && kpi.tab === "critical" ? "incoming" : kpi.tab);
              }}
              className={cn(
                "rounded-2xl bg-card p-4 text-left shadow-card transition-colors hover:bg-accent/40",
                active && "ring-2 ring-primary",
                (kpi.id === "stat" || kpi.id === "critical") &&
                  (kpi.value ?? 0) > 0 &&
                  "text-destructive",
              )}
            >
              <p className="text-xs font-semibold text-muted-foreground">{kpi.label}</p>
              <p className="mt-1 text-2xl font-bold">{kpi.value ?? "—"}</p>
            </button>
          );
        })}
      </div>
      <div className="mb-4 flex flex-wrap gap-2" role="tablist">
        {(user?.role === "ADMIN" || user?.role === "LAB_MANAGER"
          ? [...TABS, { id: "overdue" as const, label: "Overdue review" }]
          : TABS
        ).map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={tab === item.id}
            onClick={() => setTab(item.id)}
            className={cn(
              "rounded-xl px-3 py-1.5 text-sm font-semibold transition-colors",
              tab === item.id
                ? "bg-primary text-primary-foreground shadow-glow"
                : "bg-secondary text-muted-foreground hover:text-foreground",
            )}
          >
            {item.label}
          </button>
        ))}
      </div>
      {tab === "incoming" && <IncomingTab filter={filter === "stat" ? "stat" : undefined} />}
      {tab === "processing" && (
        <ProcessingTab
          filter={
            filter === "stat" ? "stat" : filter === "in_processing" ? "in_processing" : undefined
          }
        />
      )}
      {tab === "verification" && (
        <VerificationTab filter={filter === "stat" ? "stat" : undefined} />
      )}
      {tab === "completed" && <CompletedTab />}
      {tab === "critical" && <CriticalAlertsView />}
      {tab === "overdue" && <OverdueReviewView />}
    </div>
  );
}

function useRefresh() {
  const queryClient = useQueryClient();
  return () => void queryClient.invalidateQueries({ queryKey: labKeys.all });
}

function IncomingTab({ filter }: { filter?: string | undefined }) {
  const { user } = useAuth();
  const refresh = useRefresh();
  const list = useQuery({
    queryKey: labKeys.incoming(filter),
    queryFn: () => listIncoming(filter),
    refetchInterval: 30_000,
  });
  const [view, setView] = useState<LabOrder | null>(null);
  const [reject, setReject] = useState<LabSpecimen | null>(null);
  const [label, setLabel] = useState<string | null>(null);
  const [reason, setReason] = useState<{ kind: "override" | "cancel"; order: LabOrder } | null>(
    null,
  );
  const collect = useMutation({
    mutationFn: (id: string) => collectSpecimen(id),
    onSuccess: (specimen) => {
      toast.success(`Collected: ${specimen.accession_id}`);
      setLabel(specimen.id);
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const handler = canHandleSpecimens(user?.role);
  if (list.isLoading) return <LoadingRows rows={4} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const items = list.data?.items ?? [];
  return (
    <Panel>
      {items.length === 0 ? (
        <EmptyBlock
          title="No incoming orders"
          message="Signed orders awaiting collection appear here."
        />
      ) : (
        <ul className="space-y-3" aria-label="Incoming orders">
          {items.map((order) => (
            <li
              key={order.id}
              className={cn(
                "rounded-xl border p-3",
                order.priority === "stat" ? "border-destructive/50" : "border-border",
                order.locked && "bg-secondary/40",
              )}
            >
              <div className="flex flex-wrap items-center gap-2">
                <PriorityBadge priority={order.priority} />
                <span className="font-semibold">
                  {order.patient_name}{" "}
                  <span className="text-xs text-muted-foreground">{order.patient_number}</span>
                </span>
                <span className="text-xs text-muted-foreground">
                  Order {order.reference} · {order.ordering_doctor}
                </span>
                <ClearanceBadge clearance={order.clearance} />
                <span className="ml-auto text-xs text-muted-foreground">
                  Ordered {elapsedSince(order.signed_at)} ago
                </span>
              </div>
              {order.locked && (
                <p className="mt-1 text-xs font-medium text-destructive">🔒 {order.lock_reason}</p>
              )}
              <ul className="mt-2 space-y-1 text-sm">
                {order.specimens
                  .filter((specimen) => specimen.status === "awaiting_collection")
                  .map((specimen) => (
                    <li key={specimen.id} className="flex flex-wrap items-center gap-2">
                      <span className="flex-1">
                        <span className="font-medium">{specimen.specimen_type}</span>
                        {specimen.container && (
                          <span className="text-xs text-muted-foreground">
                            {" "}
                            · {specimen.container}
                          </span>
                        )}
                        <span className="block text-xs text-muted-foreground">
                          {specimen.tests.join(", ")}
                        </span>
                        {specimen.recollection_of && (
                          <span className="text-xs text-warning">Recollection requested</span>
                        )}
                      </span>
                      <SpecimenBadge status={specimen.status} />
                      {handler && (
                        <Button
                          size="sm"
                          disabled={order.locked || collect.isPending}
                          title={order.locked ? (order.lock_reason ?? "Locked") : undefined}
                          onClick={() => collect.mutate(specimen.id)}
                        >
                          Collect sample
                        </Button>
                      )}
                    </li>
                  ))}
              </ul>
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" onClick={() => setView(order)}>
                  View order
                </Button>
                {order.locked && canOverrideClearance(user?.role) && user?.role !== "DOCTOR" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setReason({ kind: "override", order })}
                  >
                    STAT override
                  </Button>
                )}
                {canCancelLabOrder(user?.role) && user?.role !== "DOCTOR" && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() => setReason({ kind: "cancel", order })}
                  >
                    Cancel order
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {view && (
        <OrderDialog
          order={view}
          onClose={() => setView(null)}
          onReject={setReject}
          onLabel={setLabel}
        />
      )}
      {reject && (
        <RejectDialog specimen={reject} onClose={() => setReject(null)} onDone={refresh} />
      )}
      {label && <LabelDialog specimenId={label} onClose={() => setLabel(null)} />}
      {reason && (
        <ReasonDialog
          title={
            reason.kind === "override"
              ? `STAT override for order ${reason.order.reference}`
              : `Cancel order ${reason.order.reference}`
          }
          label={reason.kind === "override" ? "Clinical justification" : "Reason"}
          help={
            reason.kind === "override"
              ? "Collection may start before payment. The invoice stays open and is billed afterwards. Audit-logged; the admin, cashier and ordering doctor are notified."
              : "Only orders with nothing collected can be cancelled. Audit-logged."
          }
          minimum={reason.kind === "override" ? 10 : 5}
          confirm={reason.kind === "override" ? "Use override" : "Cancel order"}
          run={(text) =>
            reason.kind === "override"
              ? overrideLabOrder(reason.order.id, text)
              : cancelLabOrder(reason.order.id, text)
          }
          onClose={() => setReason(null)}
          onDone={() => {
            setReason(null);
            refresh();
          }}
        />
      )}
    </Panel>
  );
}

function ProcessingTab({ filter }: { filter?: string | undefined }) {
  const { user } = useAuth();
  const refresh = useRefresh();
  const list = useQuery({
    queryKey: labKeys.processing(filter),
    queryFn: () => listProcessing(filter),
    refetchInterval: 30_000,
  });
  const [reject, setReject] = useState<LabSpecimen | null>(null);
  const [label, setLabel] = useState<string | null>(null);
  const step = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "receive" | "process" }) =>
      action === "receive" ? receiveSpecimen(id) : processSpecimen(id),
    onSuccess: (_, variables) => {
      toast.success(variables.action === "receive" ? "Marked received" : "Marked in processing");
      refresh();
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const handler = canHandleSpecimens(user?.role);
  if (list.isLoading) return <LoadingRows rows={4} />;
  if (list.error) return <ErrorBlock error={list.error} onRetry={() => void list.refetch()} />;
  const rows: ProcessingRow[] = list.data?.items ?? [];
  return (
    <Panel>
      {rows.length === 0 ? (
        <EmptyBlock title="No samples in processing" message="Collected samples appear here." />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-sm" aria-label="Sample processing">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="p-2">Accession</th>
                <th className="p-2">Patient</th>
                <th className="p-2">Specimen</th>
                <th className="p-2">Status</th>
                <th className="p-2">Since order</th>
                <th className="p-2">Since collection</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="border-t border-border align-top">
                  <td className="p-2 font-mono">
                    {row.accession_id}
                    <div className="mt-1">
                      <PriorityBadge priority={row.priority} />
                    </div>
                  </td>
                  <td className="p-2">
                    {row.patient_name}
                    <div className="text-xs text-muted-foreground">{row.patient_number}</div>
                  </td>
                  <td className="p-2">
                    {row.specimen_type}
                    <ul className="text-xs text-muted-foreground">
                      {row.items.map((item) => (
                        <li key={item.id}>
                          {item.name}
                          {item.status === "results_entered" && " · submitted"}
                          {item.return_reason && (
                            <span className="block text-warning">
                              Returned: {item.return_reason}
                            </span>
                          )}
                          {row.status === "in_processing" && item.status === "in_processing" && (
                            <Link
                              to="/lab/results/$itemId"
                              params={{ itemId: item.id }}
                              className="ml-2 font-semibold text-primary underline"
                              aria-label={`Enter results for ${item.name}`}
                            >
                              {handler ? "Enter results" : "View"}
                            </Link>
                          )}
                        </li>
                      ))}
                    </ul>
                  </td>
                  <td className="p-2">
                    <SpecimenBadge status={row.status} />
                  </td>
                  <td className="p-2 whitespace-nowrap">{elapsedSince(row.signed_at)}</td>
                  <td className="p-2 whitespace-nowrap">{elapsedSince(row.collected_at)}</td>
                  <td className="p-2">
                    <div className="flex flex-wrap justify-end gap-1">
                      <Button size="sm" variant="ghost" onClick={() => setLabel(row.id)}>
                        Label
                      </Button>
                      {handler && row.status === "collected" && (
                        <Button
                          size="sm"
                          onClick={() => step.mutate({ id: row.id, action: "receive" })}
                        >
                          Mark received
                        </Button>
                      )}
                      {handler && row.status === "received" && (
                        <Button
                          size="sm"
                          onClick={() => step.mutate({ id: row.id, action: "process" })}
                        >
                          Mark in processing
                        </Button>
                      )}
                      {handler && (
                        <Button size="sm" variant="outline" onClick={() => setReject(row)}>
                          Reject
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {reject && (
        <RejectDialog specimen={reject} onClose={() => setReject(null)} onDone={refresh} />
      )}
      {label && <LabelDialog specimenId={label} onClose={() => setLabel(null)} />}
    </Panel>
  );
}

function OrderDialog({
  order,
  onClose,
  onReject,
  onLabel,
}: {
  order: LabOrder;
  onClose: () => void;
  onReject: (specimen: LabSpecimen) => void;
  onLabel: (id: string) => void;
}) {
  const { user } = useAuth();
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={`Lab order ${order.reference}`}
      subtitle={order.patient_name ?? undefined}
    >
      <div className="grid gap-2 sm:grid-cols-3">
        <DetailRow label="Priority" value={order.priority.toUpperCase()} />
        <DetailRow label="Ordered by" value={order.ordering_doctor ?? "—"} />
        <DetailRow label="Signed" value={formatDateTime(order.signed_at)} />
        <DetailRow label="Clearance" value={<ClearanceBadge clearance={order.clearance} />} />
        <DetailRow label="Invoice" value={order.invoice?.invoice_number ?? "—"} />
        <DetailRow label="Status" value={<LabStatusBadge status={order.status} />} />
      </div>
      {order.override_justification && (
        <p className="mt-3 text-sm">
          <span className="font-semibold">Override by {order.override_by}:</span>{" "}
          {order.override_justification}
        </p>
      )}
      {order.clinical_notes && (
        <p className="mt-3 text-sm">
          <span className="font-semibold">Clinical notes:</span> {order.clinical_notes}
        </p>
      )}
      <p className="mt-4 text-xs font-semibold uppercase text-muted-foreground">Tests</p>
      <ul className="mt-1 space-y-1 text-sm">
        {order.items.map((item) => (
          <li key={item.id} className="flex items-center gap-2">
            <span className="flex-1">
              {item.name}{" "}
              <span className="text-xs text-muted-foreground">
                v{item.version_number} · {item.specimen_type}
              </span>
            </span>
            <LabStatusBadge status={item.status} />
          </li>
        ))}
      </ul>
      <p className="mt-4 text-xs font-semibold uppercase text-muted-foreground">Specimens</p>
      <ul className="mt-1 space-y-1 text-sm">
        {order.specimens.map((specimen) => (
          <li key={specimen.id} className="flex flex-wrap items-center gap-2">
            <span className="flex-1">
              {specimen.specimen_type}{" "}
              {specimen.accession_id && <span className="font-mono">{specimen.accession_id}</span>}
              {specimen.rejection_reason && (
                <span className="block text-xs text-destructive">
                  Rejected: {specimen.rejection_reason}
                </span>
              )}
            </span>
            <SpecimenBadge status={specimen.status} />
            {specimen.accession_id && (
              <Button size="sm" variant="ghost" onClick={() => onLabel(specimen.id)}>
                Label
              </Button>
            )}
            {canHandleSpecimens(user?.role) &&
              ["collected", "received", "in_processing"].includes(specimen.status) && (
                <Button size="sm" variant="outline" onClick={() => onReject(specimen)}>
                  Reject
                </Button>
              )}
          </li>
        ))}
      </ul>
    </Modal>
  );
}

function RejectDialog({
  specimen,
  onClose,
  onDone,
}: {
  specimen: LabSpecimen;
  onClose: () => void;
  onDone: () => void;
}) {
  const reasons = useQuery({
    queryKey: ["lab", "rejection-reasons"],
    queryFn: listRejectionReasons,
  });
  const [code, setCode] = useState("");
  const [detail, setDetail] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () => rejectSpecimen(specimen.id, code, detail.trim() || undefined),
    onSuccess: () => {
      toast.success("Sample rejected; recollection requested and the doctor notified");
      onDone();
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const invalid = !code || (code === "other" && detail.trim().length < 5);
  return (
    <Modal
      open
      onClose={onClose}
      title={`Reject ${specimen.accession_id ?? "sample"}`}
      subtitle="A recollection request is created and the ordering doctor is notified."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Back
          </Button>
          <Button disabled={invalid || run.isPending} onClick={() => run.mutate()}>
            Reject sample
          </Button>
        </>
      }
    >
      <Field label="Reason">
        <select
          className={inputCls}
          value={code}
          onChange={(e) => setCode(e.target.value)}
          aria-label="Rejection reason"
        >
          <option value="">Choose…</option>
          {reasons.data?.items.map((item) => (
            <option key={item.code} value={item.code}>
              {item.label}
            </option>
          ))}
        </select>
      </Field>
      <Field label={code === "other" ? "Describe the reason" : "Details (optional)"}>
        <textarea
          className={textareaCls}
          rows={2}
          value={detail}
          onChange={(e) => setDetail(e.target.value)}
        />
      </Field>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}

/**
 * A printable specimen label. The barcode value is the accession ID; the label
 * printer encodes it (no bars are drawn here, so nothing unscannable is printed).
 */
function LabelDialog({ specimenId, onClose }: { specimenId: string; onClose: () => void }) {
  const label = useQuery({
    queryKey: labKeys.label(specimenId),
    queryFn: () => getSpecimenLabel(specimenId),
  });
  const data = label.data;
  return (
    <Modal
      open
      onClose={onClose}
      title="Specimen label"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button onClick={() => window.print()} disabled={!data}>
            Print
          </Button>
        </>
      }
    >
      {label.error ? (
        <ErrorBlock error={label.error} />
      ) : !data ? (
        <LoadingRows rows={3} />
      ) : (
        <div
          className="mx-auto w-full max-w-xs rounded-lg border-2 border-foreground bg-white p-3 font-mono text-xs text-black"
          aria-label="Label"
        >
          <p className="text-sm font-bold">{data.patient_name}</p>
          <p>
            {data.patient_number} · DOB {data.date_of_birth ?? "—"} · {data.sex ?? "—"}
          </p>
          <p>
            {data.specimen_type}
            {data.container ? ` · ${data.container}` : ""}
          </p>
          <p>Collected {data.collected_at_local ?? "—"}</p>
          <p className="mt-2 border-y border-black py-2 text-center text-base font-bold tracking-widest">
            {data.accession_id}
          </p>
          <p className="mt-1 text-[10px]">Barcode value: {data.barcode}</p>
        </div>
      )}
    </Modal>
  );
}
