import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, History, Search } from "lucide-react";
import { toast } from "sonner";
import {
  EmptyState,
  Field,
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
import { changeDrugPrice, downloadCsv, getDrug, listDrugs, pharmacyKeys } from "@/lib/api/pharmacy";
import { formatDateTime, formatKshMinor } from "@/lib/format";
import { REASON_MIN, kesToMinor } from "@/lib/pharmacy";
import { cn } from "@/lib/utils";
import type { Drug } from "@/types/api";

/** ADM-6: current drug prices, history and reasoned edits (admin Settings). */
export function DrugPricesSection() {
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<Drug | null>(null);
  const [history, setHistory] = useState<Drug | null>(null);
  const params = { q: q.trim() || undefined, include_inactive: "true" };
  const drugs = useQuery({
    queryKey: pharmacyKeys.drugs(params),
    queryFn: () => listDrugs(params),
  });
  const items = drugs.data?.items ?? [];

  return (
    <Panel
      title="Drug prices"
      action={
        <Button
          variant="outline"
          onClick={() =>
            downloadCsv("/pharmacy/prices/export", "drug-prices.csv").catch((error: unknown) =>
              toast.error(errorMessage(error)),
            )
          }
        >
          <Download /> Export CSV
        </Button>
      }
    >
      <p className="mb-3 text-sm text-muted-foreground">
        A new price applies to prescriptions and invoices from now on. Earlier invoices and
        prescriptions keep the price they were written with.
      </p>
      <div className="relative mb-4 max-w-md">
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <input
          className={cn(inputCls, "pl-10")}
          value={q}
          onChange={(event) => setQ(event.target.value)}
          placeholder="Search drugs"
          aria-label="Search drug prices"
        />
      </div>
      <div className={tableWrap}>
        <table className="w-full" aria-label="Drug prices">
          <thead>
            <tr className={theadRow}>
              <th className={th}>Drug</th>
              <th className={th}>Current price</th>
              <th className={th}>Last changed</th>
              <th className={th}>Actions</th>
            </tr>
          </thead>
          <tbody>
            {drugs.isLoading ? (
              <tr>
                <td colSpan={4} className="p-3">
                  <LoadingRows rows={4} />
                </td>
              </tr>
            ) : drugs.error ? (
              <tr>
                <td colSpan={4} className="p-3">
                  <ErrorBlock error={drugs.error} onRetry={() => void drugs.refetch()} />
                </td>
              </tr>
            ) : items.length === 0 ? (
              <EmptyState cols={4} message="No drugs in the catalog yet." />
            ) : (
              items.map((drug) => (
                <tr key={drug.id} className={tbodyRow}>
                  <td className={cn(td, "font-medium")}>{drug.display_name}</td>
                  <td className={td}>
                    {drug.price_minor === null ? "—" : formatKshMinor(drug.price_minor)}
                  </td>
                  <td className={td}>{formatDateTime(drug.price_changed_at)}</td>
                  <td className={cn(td, "space-x-2")}>
                    <Button size="sm" onClick={() => setEditing(drug)}>
                      Change price
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => setHistory(drug)}>
                      <History /> History
                    </Button>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {editing && <PriceDialog drug={editing} onClose={() => setEditing(null)} />}
      {history && <HistoryDialog drug={history} onClose={() => setHistory(null)} />}
    </Panel>
  );
}

function PriceDialog({ drug, onClose }: { drug: Drug; onClose: () => void }) {
  const queryClient = useQueryClient();
  const [price, setPrice] = useState(
    drug.price_minor === null ? "" : (drug.price_minor / 100).toFixed(2),
  );
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      changeDrugPrice(drug.id, { price_minor: kesToMinor(price) ?? 0, reason: reason.trim() }),
    onSuccess: () => {
      toast.success(`${drug.display_name} price updated`);
      void queryClient.invalidateQueries({ queryKey: pharmacyKeys.all });
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const submit = () => {
    if (kesToMinor(price) === null) return setError("Enter a price in KES, for example 25.50.");
    if (reason.trim().length < REASON_MIN)
      return setError(`Give a reason of at least ${REASON_MIN} characters.`);
    setError(null);
    save.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title="Change price"
      subtitle={drug.display_name}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save price"}
          </Button>
        </>
      }
    >
      <form
        aria-label="Change price"
        className="space-y-3"
        onSubmit={(event) => event.preventDefault()}
      >
        <Field label="New price (KES)">
          <input
            className={inputCls}
            inputMode="decimal"
            value={price}
            onChange={(event) => setPrice(event.target.value)}
          />
        </Field>
        <Field label="Reason (required)">
          <input
            className={inputCls}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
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

function HistoryDialog({ drug, onClose }: { drug: Drug; onClose: () => void }) {
  const detail = useQuery({
    queryKey: pharmacyKeys.drug(drug.id),
    queryFn: () => getDrug(drug.id),
  });
  return (
    <Modal open onClose={onClose} title="Price history" subtitle={drug.display_name}>
      {detail.isLoading ? (
        <LoadingRows rows={3} />
      ) : (
        <ol className="space-y-2" aria-label="Price history">
          {detail.data?.prices.map((price) => (
            <li key={price.id} className="rounded-xl bg-secondary/50 p-3 text-sm">
              <p className="font-semibold">{formatKshMinor(price.price_minor)}</p>
              <p className="text-xs text-muted-foreground">
                {formatDateTime(price.effective_from)} –{" "}
                {price.effective_to ? formatDateTime(price.effective_to) : "current"}
                {price.changed_by ? ` · ${price.changed_by}` : ""}
              </p>
              <p className="mt-1 text-xs">{price.reason}</p>
            </li>
          ))}
        </ol>
      )}
    </Modal>
  );
}
