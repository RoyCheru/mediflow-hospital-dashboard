import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { toast } from "sonner";
import { Badge, Field, Modal, Panel, inputCls, textareaCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import {
  ClearanceBadge,
  LabStatusBadge,
  PriorityBadge,
  ResultStateBadge,
} from "@/components/lab/orderUi";
import { LabReportReviewDialog } from "@/components/lab/LabReportReviewDialog";
import { ReleasedResults } from "@/components/lab/ReleasedResults";
import { elapsedSince } from "@/lib/elapsed";
import { errorMessage } from "@/lib/api/client";
import {
  cancelLabOrder,
  cancelLabOrderItem,
  changePregnancyStatus,
  createLabOrder,
  getLabOrderContext,
  labKeys,
  listLabOrders,
  overrideLabOrder,
  searchOrderable,
  signLabOrder,
  type LabItemRef,
} from "@/lib/api/lab";
import { formatDateTime, formatKshMinor, invoiceStatusLabel } from "@/lib/format";
import { pregnancyForm } from "@/lib/labPregnancy";
import type { LabOrder, OrderableItem, PregnancyStatus } from "@/types/lab";

const BEFORE_COLLECTION = ["ordered", "cleared_for_lab"];
const PREGNANCY_LABEL: Record<PregnancyStatus, string> = {
  yes: "Pregnant",
  no: "Not pregnant",
  unknown: "Unknown",
};

/**
 * LAB-6, LAB-12: the visit's lab orders with live status per item, released
 * results (from their release snapshots; nothing before release), and the
 * "Order lab tests" flow. The server enforces ownership and every rule.
 */
export function LabOrdersPanel({ visitId }: { visitId: string }) {
  const queryClient = useQueryClient();
  const key = labKeys.orders({ visit_id: visitId });
  const orders = useQuery({
    queryKey: key,
    queryFn: () => listLabOrders({ visit_id: visitId }),
    refetchInterval: 30_000,
  });
  const [ordering, setOrdering] = useState(false);
  const [action, setAction] = useState<
    | { kind: "cancel"; order: LabOrder; itemId?: string; name?: string }
    | { kind: "override"; order: LabOrder }
    | null
  >(null);
  const [pregnancyFor, setPregnancyFor] = useState<LabOrder | null>(null);
  const [reviewFor, setReviewFor] = useState<LabOrder | null>(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: labKeys.all });

  return (
    <Panel
      title="Lab orders"
      className="h-fit"
      action={
        <Button size="sm" onClick={() => setOrdering(true)}>
          <FlaskConical className="mr-1 h-4 w-4" /> Order lab tests
        </Button>
      }
    >
      {orders.isLoading ? (
        <LoadingRows rows={2} />
      ) : orders.error ? (
        <ErrorBlock error={orders.error} onRetry={() => void orders.refetch()} />
      ) : (orders.data?.items.length ?? 0) === 0 ? (
        <EmptyBlock title="No lab orders" message="Tests ordered for this visit appear here." />
      ) : (
        <ul className="space-y-3" aria-label="Lab orders">
          {orders.data?.items.map((order) => (
            <li
              key={order.id}
              id={`lab-order-${order.id}`}
              className="scroll-mt-20 rounded-xl border border-border p-3"
            >
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">Order {order.reference}</span>
                <PriorityBadge priority={order.priority} />
                <LabStatusBadge status={order.status} />
                {order.status !== "draft" && <ClearanceBadge clearance={order.clearance} />}
                {order.covering_for && (
                  <Badge tone="info">{`Covering for ${order.covering_for}`}</Badge>
                )}
                {order.reviewed_at && <Badge tone="success">Reviewed</Badge>}
                <span className="ml-auto text-xs text-muted-foreground">
                  {order.signed_at
                    ? `Signed ${formatDateTime(order.signed_at)} · ${elapsedSince(order.signed_at)} ago`
                    : "Not signed"}
                </span>
              </div>
              {order.locked && order.status !== "cancelled" && (
                <p className="mt-1 text-xs text-destructive">Locked: {order.lock_reason}</p>
              )}
              {order.pregnancy.applicable &&
                order.status !== "draft" &&
                order.pregnancy.status &&
                order.pregnancy.status !== "not_applicable" && (
                  <p className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                    <span aria-label={`Pregnancy status for order ${order.reference}`}>
                      Pregnancy status: {PREGNANCY_LABEL[order.pregnancy.status]}
                    </span>
                    {order.status !== "cancelled" && (
                      <button
                        type="button"
                        className="underline"
                        onClick={() => setPregnancyFor(order)}
                      >
                        Change
                      </button>
                    )}
                  </p>
                )}
              {order.invoice && (
                <p className="mt-1 text-xs text-muted-foreground">
                  Lab invoice {order.invoice.invoice_number} ·{" "}
                  {formatKshMinor(order.invoice.total_minor)} ·{" "}
                  {invoiceStatusLabel(order.invoice.status)}
                </p>
              )}
              <ul
                className="mt-2 space-y-1 text-sm"
                aria-label={`Tests in order ${order.reference}`}
              >
                {order.items.map((item) => (
                  <li key={item.id} className="flex flex-wrap items-center gap-2">
                    <span className="flex-1">
                      {item.name}
                      {item.is_sensitive && (
                        <span className="ml-1 text-xs text-muted-foreground">(sensitive)</span>
                      )}
                      <span className="ml-1 text-xs text-muted-foreground">
                        · {item.specimen_type} · v{item.version_number}
                      </span>
                    </span>
                    <ResultStateBadge state={item.result_state} />
                    {item.result_state !== "released" && <LabStatusBadge status={item.status} />}
                    {BEFORE_COLLECTION.includes(item.status) && order.status !== "draft" && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() =>
                          setAction({ kind: "cancel", order, itemId: item.id, name: item.name })
                        }
                      >
                        Cancel
                      </Button>
                    )}
                    {item.results.length > 0 && (
                      <ReleasedResults
                        item={item}
                        onAcknowledged={refresh}
                        coveringFor={order.covering_for}
                      />
                    )}
                  </li>
                ))}
              </ul>
              <div className="mt-2 flex flex-wrap gap-2">
                {order.items.some((item) =>
                  ["released", "amended"].includes(item.result_state),
                ) && (
                  <Button size="sm" variant="outline" onClick={() => setReviewFor(order)}>
                    Review & share
                  </Button>
                )}
                {order.clearance === "not_cleared" && order.status !== "cancelled" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setAction({ kind: "override", order })}
                  >
                    STAT override
                  </Button>
                )}
                {BEFORE_COLLECTION.includes(order.status) && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setAction({ kind: "cancel", order })}
                  >
                    Cancel order
                  </Button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {ordering && (
        <OrderDialog
          visitId={visitId}
          onClose={() => setOrdering(false)}
          onDone={() => {
            setOrdering(false);
            refresh();
          }}
        />
      )}
      {reviewFor && (
        <LabReportReviewDialog
          order={reviewFor}
          onClose={() => setReviewFor(null)}
          onChanged={refresh}
        />
      )}
      {pregnancyFor && (
        <PregnancyDialog
          order={pregnancyFor}
          onClose={() => setPregnancyFor(null)}
          onDone={() => {
            setPregnancyFor(null);
            refresh();
          }}
        />
      )}
      {action && (
        <ReasonDialog
          title={
            action.kind === "override"
              ? `STAT override for order ${action.order.reference}`
              : action.kind === "cancel" && action.itemId
                ? `Cancel ${action.name}`
                : `Cancel order ${action.order.reference}`
          }
          label={action.kind === "override" ? "Clinical justification" : "Reason"}
          help={
            action.kind === "override"
              ? "The lab may collect before payment. The invoice stays open and is billed afterwards. This is audit-logged and the admin and cashier are notified."
              : "Only tests not yet collected can be cancelled. This is audit-logged."
          }
          minimum={action.kind === "override" ? 10 : 5}
          confirm={action.kind === "override" ? "Use override" : "Cancel"}
          run={(text) =>
            action.kind === "override"
              ? overrideLabOrder(action.order.id, text)
              : action.itemId
                ? cancelLabOrderItem(action.order.id, action.itemId, text)
                : cancelLabOrder(action.order.id, text)
          }
          onClose={() => setAction(null)}
          onDone={() => {
            setAction(null);
            refresh();
          }}
        />
      )}
    </Panel>
  );
}

function OrderDialog({
  visitId,
  onClose,
  onDone,
}: {
  visitId: string;
  onClose: () => void;
  onDone: () => void;
}) {
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [selected, setSelected] = useState<OrderableItem[]>([]);
  const [stat, setStat] = useState(false);
  const [notes, setNotes] = useState("");
  const [pregnancy, setPregnancy] = useState<PregnancyStatus | "">("");
  const [error, setError] = useState<string | null>(null);
  const context = useQuery({
    queryKey: labKeys.orderContext(visitId),
    queryFn: () => getLabOrderContext(visitId),
  });
  const {
    asks: asksPregnancy,
    required: pregnancyRequired,
    choice: pregnancyChoice,
    missing: pregnancyMissing,
  } = pregnancyForm(
    context.data?.pregnancy_applicable ?? false,
    selected,
    pregnancy,
    context.data?.pregnancy_suggested_status === "yes",
  );
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(query.trim()), 250);
    return () => clearTimeout(timer);
  }, [query]);
  const results = useQuery({
    queryKey: labKeys.orderable(debounced),
    queryFn: () => searchOrderable(debounced),
  });
  const submit = useMutation({
    mutationFn: async () => {
      const items: LabItemRef[] = selected.map((item) => ({ kind: item.kind, id: item.id }));
      const draft = await createLabOrder({
        visit_id: visitId,
        priority: stat ? "stat" : "routine",
        clinical_notes: notes.trim() || null,
        ...(asksPregnancy && pregnancyChoice ? { pregnancy_status: pregnancyChoice } : {}),
        items,
      });
      return signLabOrder(draft.id);
    },
    onSuccess: (order) => {
      toast.success(`Lab order ${order.reference} signed`);
      onDone();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const chosen = new Set(selected.map((item) => item.id));
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title="Order lab tests"
      subtitle="Approved, active catalog tests and panels. Signing creates the lab order's own invoice."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button
            disabled={selected.length === 0 || submit.isPending || pregnancyMissing}
            onClick={() => {
              setError(null);
              submit.mutate();
            }}
          >
            {submit.isPending ? "Signing…" : `Sign order (${selected.length})`}
          </Button>
        </>
      }
    >
      <Field label="Search by name, code or LOINC">
        <input
          className={inputCls}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="e.g. potassium, CBC, 2823-3"
          aria-label="Search lab tests"
        />
      </Field>
      <ul className="mt-2 max-h-56 space-y-1 overflow-y-auto text-sm" aria-label="Orderable tests">
        {results.isLoading && <li className="text-muted-foreground">Searching…</li>}
        {results.data?.items.map((item) => (
          <li key={`${item.kind}-${item.id}`} className="flex items-center gap-2">
            <span className="flex-1">
              {item.name} <span className="text-xs text-muted-foreground">({item.code})</span>
              {item.kind === "panel" && (
                <span className="ml-1">
                  <Badge tone="info">panel</Badge>
                </span>
              )}
              <span className="block text-xs text-muted-foreground">
                {[
                  item.department,
                  item.specimen_type,
                  item.loinc_code && `LOINC ${item.loinc_code}`,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </span>
            <Button
              size="sm"
              variant="outline"
              disabled={chosen.has(item.id)}
              onClick={() => setSelected([...selected, item])}
              aria-label={`Add ${item.name}`}
            >
              {chosen.has(item.id) ? "Added" : "Add"}
            </Button>
          </li>
        ))}
        {results.data && results.data.items.length === 0 && (
          <li className="text-muted-foreground">No orderable tests match.</li>
        )}
      </ul>
      <p className="mt-4 text-xs font-semibold uppercase text-muted-foreground">Selected</p>
      <ul className="mt-1 space-y-1 text-sm" aria-label="Selected tests">
        {selected.map((item) => (
          <li key={item.id} className="flex items-center gap-2">
            <span className="flex-1">
              {item.name} {item.kind === "panel" && "(panel)"}
              {item.patient_preparation && (
                <span className="block text-xs text-muted-foreground">
                  Preparation: {item.patient_preparation}
                </span>
              )}
            </span>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => setSelected(selected.filter((row) => row.id !== item.id))}
            >
              Remove
            </Button>
          </li>
        ))}
        {selected.length === 0 && <li className="text-muted-foreground">Nothing selected.</li>}
      </ul>
      <label className="mt-4 flex items-center gap-2 text-sm">
        <input type="checkbox" checked={stat} onChange={(e) => setStat(e.target.checked)} />
        <span className="font-semibold">STAT</span>
        <span className="text-xs text-muted-foreground">(urgent: the lab is alerted)</span>
      </label>
      {asksPregnancy && (
        <fieldset className="mt-4 text-sm" aria-label="Pregnancy status">
          <legend className="font-semibold">
            Pregnancy status{pregnancyRequired ? " (required)" : ""}
          </legend>
          {context.data?.pregnancy_suggested_status === "yes" && (
            <p className="mt-1 text-xs text-warning" role="status">
              An active pregnancy record suggests “Pregnant”; confirm or change it to sign.
            </p>
          )}
          <div className="mt-1 flex flex-wrap gap-4">
            {(["yes", "no", "unknown"] as const).map((value) => (
              <label key={value} className="flex items-center gap-1">
                <input
                  type="radio"
                  name="pregnancy-status"
                  value={value}
                  checked={pregnancyChoice === value}
                  onChange={() => setPregnancy(value)}
                />
                {PREGNANCY_LABEL[value]}
              </label>
            ))}
          </div>
          {pregnancyMissing && (
            <p className="mt-1 text-xs text-warning" role="status">
              A selected test has pregnancy-specific ranges or calculations: choose a status
              (Unknown is allowed) before signing.
            </p>
          )}
        </fieldset>
      )}
      <Field label="Clinical notes (optional)">
        <textarea
          className={textareaCls}
          rows={2}
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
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

export function ReasonDialog({
  title,
  label,
  help,
  minimum,
  confirm,
  run,
  onClose,
  onDone,
}: {
  title: string;
  label: string;
  help: string;
  minimum: number;
  confirm: string;
  run: (text: string) => Promise<unknown>;
  onClose: () => void;
  onDone: () => void;
}) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => run(text.trim()),
    onSuccess: () => {
      toast.success("Saved");
      onDone();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const short = text.trim().length < minimum;
  return (
    <Modal
      open
      onClose={onClose}
      title={title}
      subtitle={help}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Back
          </Button>
          <Button disabled={short || mutation.isPending} onClick={() => mutation.mutate()}>
            {confirm}
          </Button>
        </>
      }
    >
      <Field label={label}>
        <textarea
          className={textareaCls}
          rows={3}
          value={text}
          onChange={(event) => setText(event.target.value)}
          aria-label={label}
        />
      </Field>
      <p className="mt-1 text-xs text-muted-foreground">At least {minimum} characters.</p>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}

/** UAT round 2: the ordering doctor changes the pregnancy status after signing. */
function PregnancyDialog({
  order,
  onClose,
  onDone,
}: {
  order: LabOrder;
  onClose: () => void;
  onDone: () => void;
}) {
  const current = order.pregnancy.status;
  const [status, setStatus] = useState<PregnancyStatus | "">("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: () => changePregnancyStatus(order.id, status as PregnancyStatus, reason.trim()),
    onSuccess: () => {
      toast.success("Pregnancy status changed");
      onDone();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const ready = status !== "" && status !== current && reason.trim().length >= 5;
  return (
    <Modal
      open
      onClose={onClose}
      title={`Pregnancy status for order ${order.reference}`}
      subtitle="Results already released keep the status they were reported with. This is audit-logged."
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Back
          </Button>
          <Button disabled={!ready || mutation.isPending} onClick={() => mutation.mutate()}>
            Change
          </Button>
        </>
      }
    >
      <Field label="New status">
        <select
          className={inputCls}
          value={status}
          onChange={(event) => setStatus(event.target.value as PregnancyStatus | "")}
        >
          <option value="">Choose…</option>
          {(["yes", "no", "unknown"] as const)
            .filter((value) => value !== current)
            .map((value) => (
              <option key={value} value={value}>
                {PREGNANCY_LABEL[value]}
              </option>
            ))}
        </select>
      </Field>
      <Field label="Reason">
        <textarea
          className={textareaCls}
          rows={2}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          aria-label="Reason"
        />
      </Field>
      <p className="mt-1 text-xs text-muted-foreground">At least 5 characters.</p>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}
