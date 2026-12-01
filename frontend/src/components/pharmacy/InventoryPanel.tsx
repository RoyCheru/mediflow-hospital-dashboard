import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { PackagePlus, Plus, Search } from "lucide-react";
import { toast } from "sonner";
import {
  Badge,
  DetailRow,
  EmptyState,
  Field,
  FilterSelect,
  Modal,
  Panel,
  inputCls,
  tableWrap,
  td,
  th,
  tbodyRow,
  theadRow,
} from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  adjustBatch,
  createDrug,
  getDrug,
  listDrugs,
  pharmacyKeys,
  receiveBatch,
  writeOffBatch,
} from "@/lib/api/pharmacy";
import {
  formatDate,
  formatDateTime,
  formatKshMinor,
  hospitalTodayIso,
  titleize,
} from "@/lib/format";
import { BATCH_STATUS, REASON_MIN, STOCK_STATUS, kesToMinor } from "@/lib/pharmacy";
import { cn } from "@/lib/utils";
import type { Drug, StockBatch, StockStatus } from "@/types/api";

const statusOptions: StockStatus[] = ["IN_STOCK", "LOW", "OUT_OF_STOCK", "EXPIRING_SOON"];

/** PHM-1/2: drug list with stock status, detail, receipts, adjustments, write-offs. */
export function InventoryPanel() {
  const queryClient = useQueryClient();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("All");
  const [detailId, setDetailId] = useState<string | null>(null);
  const [newDrug, setNewDrug] = useState(false);
  const [receiving, setReceiving] = useState<Drug | null>(null);
  const params = { q: q.trim() || undefined, status: status === "All" ? undefined : status };
  const drugs = useQuery({
    queryKey: pharmacyKeys.drugs(params),
    queryFn: () => listDrugs(params),
    staleTime: 15_000,
  });
  const invalidate = () => void queryClient.invalidateQueries({ queryKey: pharmacyKeys.all });
  const items = drugs.data?.items ?? [];

  return (
    <>
      <Panel
        title={`Inventory · ${items.length} drug${items.length === 1 ? "" : "s"}`}
        action={
          <Button onClick={() => setNewDrug(true)}>
            <Plus /> Add drug
          </Button>
        }
      >
        <div className="mb-4 flex flex-wrap gap-3">
          <div className="relative min-w-60 flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              className={cn(inputCls, "pl-10")}
              value={q}
              onChange={(event) => setQ(event.target.value)}
              placeholder="Search drug, brand or category"
              aria-label="Search drugs"
            />
          </div>
          <FilterSelect
            label="Stock status"
            value={status}
            onChange={setStatus}
            options={statusOptions}
          />
        </div>
        <div className={tableWrap}>
          <table className="w-full">
            <thead>
              <tr className={theadRow}>
                <th className={th}>Drug</th>
                <th className={th}>Category</th>
                <th className={th}>Available</th>
                <th className={th}>Status</th>
                <th className={th}>Nearest expiry</th>
                <th className={th}>Price</th>
                <th className={th}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {drugs.isLoading ? (
                <tr>
                  <td colSpan={7} className="p-3">
                    <LoadingRows rows={4} />
                  </td>
                </tr>
              ) : drugs.error ? (
                <tr>
                  <td colSpan={7} className="p-3">
                    <ErrorBlock error={drugs.error} onRetry={() => void drugs.refetch()} />
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <EmptyState cols={7} message="No drugs match these filters." />
              ) : (
                items.map((drug) => {
                  const stock = drug.stock;
                  const tone = stock ? STOCK_STATUS[stock.status] : null;
                  return (
                    <tr key={drug.id} className={tbodyRow}>
                      <td className={cn(td, "font-medium")}>
                        {drug.display_name}
                        {drug.brand_name && (
                          <p className="text-xs text-muted-foreground">{drug.brand_name}</p>
                        )}
                        {!drug.is_active && <Badge tone="muted">Inactive</Badge>}
                      </td>
                      <td className={td}>{drug.category ?? "—"}</td>
                      <td className={td} aria-label={`${drug.display_name} available`}>
                        {stock?.available ?? 0}
                        <span className="text-xs text-muted-foreground">
                          {` / reorder ${drug.reorder_level}`}
                        </span>
                      </td>
                      <td className={td}>{tone && <Badge tone={tone.tone}>{tone.label}</Badge>}</td>
                      <td className={td}>{formatDate(stock?.nearest_expiry ?? null)}</td>
                      <td className={td}>
                        {drug.price_minor === null ? "—" : formatKshMinor(drug.price_minor)}
                      </td>
                      <td className={cn(td, "space-x-2")}>
                        <Button size="sm" variant="outline" onClick={() => setDetailId(drug.id)}>
                          View
                        </Button>
                        {drug.is_active && (
                          <Button size="sm" onClick={() => setReceiving(drug)}>
                            <PackagePlus /> Receive
                          </Button>
                        )}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Panel>

      {detailId && (
        <DrugDetailDialog
          drugId={detailId}
          onClose={() => setDetailId(null)}
          onChanged={invalidate}
        />
      )}
      {receiving && (
        <ReceiveStockDialog
          drug={receiving}
          onClose={() => setReceiving(null)}
          onDone={invalidate}
        />
      )}
      {newDrug && <NewDrugDialog onClose={() => setNewDrug(false)} onDone={invalidate} />}
    </>
  );
}

function NewDrugDialog({ onClose, onDone }: { onClose: () => void; onDone: () => void }) {
  const [form, setForm] = useState({
    generic_name: "",
    brand_name: "",
    strength: "",
    dosage_form: "",
    category: "",
    unit_of_measure: "unit",
    reorder_level: "0",
    price: "",
  });
  const [error, setError] = useState<string | null>(null);
  const set = (key: keyof typeof form) => (value: string) => setForm({ ...form, [key]: value });
  const save = useMutation({
    mutationFn: () =>
      createDrug({
        generic_name: form.generic_name,
        brand_name: form.brand_name || null,
        strength: form.strength,
        dosage_form: form.dosage_form,
        category: form.category || null,
        unit_of_measure: form.unit_of_measure || "unit",
        reorder_level: Number(form.reorder_level) || 0,
        price_minor: kesToMinor(form.price),
      }),
    onSuccess: (drug) => {
      toast.success(`${drug.display_name} added`);
      onDone();
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const submit = () => {
    if (kesToMinor(form.price) === null) {
      setError("Enter the selling price in KES, for example 25 or 25.50.");
      return;
    }
    setError(null);
    save.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title="Add drug"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Add drug"}
          </Button>
        </>
      }
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Generic name">
          <input
            className={inputCls}
            value={form.generic_name}
            onChange={(e) => set("generic_name")(e.target.value)}
          />
        </Field>
        <Field label="Brand name (optional)">
          <input
            className={inputCls}
            value={form.brand_name}
            onChange={(e) => set("brand_name")(e.target.value)}
          />
        </Field>
        <Field label="Strength">
          <input
            className={inputCls}
            placeholder="500 mg"
            value={form.strength}
            onChange={(e) => set("strength")(e.target.value)}
          />
        </Field>
        <Field label="Dosage form">
          <input
            className={inputCls}
            placeholder="tablet"
            value={form.dosage_form}
            onChange={(e) => set("dosage_form")(e.target.value)}
          />
        </Field>
        <Field label="Category">
          <input
            className={inputCls}
            value={form.category}
            onChange={(e) => set("category")(e.target.value)}
          />
        </Field>
        <Field label="Unit of measure">
          <input
            className={inputCls}
            value={form.unit_of_measure}
            onChange={(e) => set("unit_of_measure")(e.target.value)}
          />
        </Field>
        <Field label="Reorder level">
          <input
            type="number"
            min={0}
            className={inputCls}
            value={form.reorder_level}
            onChange={(e) => set("reorder_level")(e.target.value)}
          />
        </Field>
        <Field label="Selling price (KES)">
          <input
            className={inputCls}
            inputMode="decimal"
            value={form.price}
            onChange={(e) => set("price")(e.target.value)}
          />
        </Field>
      </div>
      <p className="mt-3 text-xs text-muted-foreground">
        Name, strength and form cannot change once the drug is prescribed or stocked; create a new
        drug and deactivate this one instead.
      </p>
      {error && (
        <p role="alert" className="mt-2 text-sm font-medium text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}

function ReceiveStockDialog({
  drug,
  onClose,
  onDone,
}: {
  drug: Drug;
  onClose: () => void;
  onDone: () => void;
}) {
  const [form, setForm] = useState({
    batch_number: "",
    quantity: "",
    expiry_date: "",
    received_date: hospitalTodayIso(),
    supplier: "",
    unit_cost: "",
  });
  const [error, setError] = useState<string | null>(null);
  const set = (key: keyof typeof form) => (value: string) => setForm({ ...form, [key]: value });
  const save = useMutation({
    mutationFn: () =>
      receiveBatch({
        drug_id: drug.id,
        batch_number: form.batch_number,
        quantity: Number(form.quantity),
        expiry_date: form.expiry_date,
        received_date: form.received_date,
        supplier: form.supplier || null,
        unit_cost_minor: kesToMinor(form.unit_cost || "0") ?? 0,
      }),
    onSuccess: (batch) => {
      toast.success(`Received ${batch.quantity_received} into batch ${batch.batch_number}`);
      onDone();
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const submit = () => {
    if (!form.batch_number.trim()) return setError("Enter the batch number.");
    if (!(Number(form.quantity) > 0) || !Number.isInteger(Number(form.quantity)))
      return setError("Quantity must be a whole number above zero.");
    if (!form.expiry_date || form.expiry_date <= hospitalTodayIso())
      return setError("The expiry date must be in the future.");
    setError(null);
    save.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title="Receive stock"
      subtitle={drug.display_name}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Receive"}
          </Button>
        </>
      }
    >
      <form
        aria-label="Receive stock"
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(e) => e.preventDefault()}
      >
        <Field label="Batch number">
          <input
            className={inputCls}
            value={form.batch_number}
            onChange={(e) => set("batch_number")(e.target.value)}
          />
        </Field>
        <Field label="Quantity">
          <input
            type="number"
            min={1}
            className={inputCls}
            value={form.quantity}
            onChange={(e) => set("quantity")(e.target.value)}
          />
        </Field>
        <Field label="Expiry date">
          <input
            type="date"
            className={inputCls}
            value={form.expiry_date}
            onChange={(e) => set("expiry_date")(e.target.value)}
          />
        </Field>
        <Field label="Received date">
          <input
            type="date"
            className={inputCls}
            value={form.received_date}
            onChange={(e) => set("received_date")(e.target.value)}
          />
        </Field>
        <Field label="Supplier">
          <input
            className={inputCls}
            value={form.supplier}
            onChange={(e) => set("supplier")(e.target.value)}
          />
        </Field>
        <Field label="Unit cost (KES)">
          <input
            className={inputCls}
            inputMode="decimal"
            value={form.unit_cost}
            onChange={(e) => set("unit_cost")(e.target.value)}
          />
        </Field>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-sm font-medium text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}

function DrugDetailDialog({
  drugId,
  onClose,
  onChanged,
}: {
  drugId: string;
  onClose: () => void;
  onChanged: () => void;
}) {
  const detail = useQuery({ queryKey: pharmacyKeys.drug(drugId), queryFn: () => getDrug(drugId) });
  const [action, setAction] = useState<{ batch: StockBatch; kind: "adjust" | "write-off" } | null>(
    null,
  );
  const data = detail.data;
  return (
    <Modal
      open
      onClose={onClose}
      title={data?.display_name ?? "Drug"}
      subtitle={data?.category ?? undefined}
      wide
    >
      {detail.isLoading || !data ? (
        <LoadingRows rows={4} />
      ) : (
        <div className="space-y-5">
          <div className="grid gap-3 sm:grid-cols-3">
            <DetailRow label="Available" value={String(data.stock?.available ?? 0)} />
            <DetailRow label="Reorder level" value={String(data.reorder_level)} />
            <DetailRow
              label="Current price"
              value={data.price_minor === null ? "—" : formatKshMinor(data.price_minor)}
            />
          </div>
          <section aria-label="Batches">
            <h3 className="mb-2 text-sm font-semibold">Batches (first expiry first)</h3>
            <div className={tableWrap}>
              <table className="w-full">
                <thead>
                  <tr className={theadRow}>
                    <th className={th}>Batch</th>
                    <th className={th}>Expiry</th>
                    <th className={th}>On hand</th>
                    <th className={th}>Status</th>
                    <th className={th}>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {data.batches.length === 0 ? (
                    <EmptyState cols={5} message="No stock received yet." />
                  ) : (
                    data.batches.map((batch) => (
                      <tr key={batch.id} className={tbodyRow}>
                        <td className={td}>
                          {batch.batch_number}
                          <p className="text-xs text-muted-foreground">{batch.supplier ?? ""}</p>
                        </td>
                        <td className={td}>
                          {formatDate(batch.expiry_date)}
                          <p className="text-xs text-muted-foreground">{`${batch.days_to_expiry} days`}</p>
                        </td>
                        <td className={td}>{batch.quantity_on_hand}</td>
                        <td className={td}>
                          <Badge tone={BATCH_STATUS[batch.status].tone}>
                            {BATCH_STATUS[batch.status].label}
                          </Badge>
                        </td>
                        <td className={cn(td, "space-x-2")}>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => setAction({ batch, kind: "adjust" })}
                          >
                            Adjust
                          </Button>
                          {(batch.status === "EXPIRED" || batch.days_to_expiry <= 0) &&
                            batch.quantity_on_hand > 0 && (
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() => setAction({ batch, kind: "write-off" })}
                              >
                                Write off
                              </Button>
                            )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </section>
          <section aria-label="Movement history">
            <h3 className="mb-2 text-sm font-semibold">Movement history</h3>
            <ul className="max-h-48 space-y-1 overflow-y-auto text-xs">
              {data.movements.map((movement) => (
                <li
                  key={movement.id}
                  className="flex flex-wrap gap-2 rounded-lg bg-secondary/50 px-3 py-2"
                >
                  <span className="font-semibold">{titleize(movement.movement_type)}</span>
                  <span>
                    {movement.quantity_delta > 0
                      ? `+${movement.quantity_delta}`
                      : movement.quantity_delta}
                  </span>
                  <span className="text-muted-foreground">{movement.actor ?? "System"}</span>
                  {movement.reason && (
                    <span className="text-muted-foreground">· {movement.reason}</span>
                  )}
                  <span className="ml-auto text-muted-foreground">
                    {formatDateTime(movement.created_at)}
                  </span>
                </li>
              ))}
            </ul>
          </section>
          <section aria-label="Price history">
            <h3 className="mb-2 text-sm font-semibold">Price history</h3>
            <ul className="space-y-1 text-xs">
              {data.prices.map((price) => (
                <li
                  key={price.id}
                  className="flex flex-wrap gap-2 rounded-lg bg-secondary/50 px-3 py-2"
                >
                  <span className="font-semibold">{formatKshMinor(price.price_minor)}</span>
                  <span className="text-muted-foreground">
                    {formatDateTime(price.effective_from)} –{" "}
                    {price.effective_to ? formatDateTime(price.effective_to) : "current"}
                  </span>
                  <span>· {price.reason}</span>
                  {price.changed_by && (
                    <span className="text-muted-foreground">· {price.changed_by}</span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        </div>
      )}
      {action && (
        <BatchActionDialog
          batch={action.batch}
          kind={action.kind}
          onClose={() => setAction(null)}
          onDone={() => {
            void detail.refetch();
            onChanged();
          }}
        />
      )}
    </Modal>
  );
}

function BatchActionDialog({
  batch,
  kind,
  onClose,
  onDone,
}: {
  batch: StockBatch;
  kind: "adjust" | "write-off";
  onClose: () => void;
  onDone: () => void;
}) {
  const [delta, setDelta] = useState("");
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      kind === "adjust"
        ? adjustBatch(batch.id, { quantity_delta: Number(delta), reason: reason.trim() })
        : writeOffBatch(batch.id, reason.trim()),
    onSuccess: () => {
      toast.success(kind === "adjust" ? "Stock adjusted" : "Batch written off");
      onDone();
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const submit = () => {
    if (kind === "adjust") {
      const value = Number(delta);
      if (!Number.isInteger(value) || value === 0)
        return setError("Enter a whole number other than zero (negative to remove).");
      if (value < 0 && -value > batch.quantity_on_hand)
        return setError(`Only ${batch.quantity_on_hand} on hand in this batch.`);
    }
    if (reason.trim().length < REASON_MIN)
      return setError(`Give a reason of at least ${REASON_MIN} characters.`);
    setError(null);
    save.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={kind === "adjust" ? "Adjust stock" : "Write off expired batch"}
      subtitle={`Batch ${batch.batch_number} · ${batch.quantity_on_hand} on hand`}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={save.isPending}>
            {save.isPending ? "Saving…" : kind === "adjust" ? "Adjust" : "Write off"}
          </Button>
        </>
      }
    >
      <form
        aria-label={kind === "adjust" ? "Adjust stock" : "Write off"}
        className="space-y-3"
        onSubmit={(e) => e.preventDefault()}
      >
        {kind === "adjust" && (
          <Field label="Change in quantity">
            <input
              type="number"
              className={inputCls}
              placeholder="-2"
              value={delta}
              onChange={(e) => setDelta(e.target.value)}
            />
          </Field>
        )}
        <Field label="Reason (required)">
          <input className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} />
        </Field>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-sm font-medium text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}
