import { useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { toast } from "sonner";
import {
  Badge,
  EmptyState,
  Field,
  Panel,
  inputCls,
  tableWrap,
  td,
  th,
  tbodyRow,
  theadRow,
} from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { ListPagination } from "@/components/billing/ListPagination";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { downloadCsv, listDispensingLog, listDrugs, pharmacyKeys } from "@/lib/api/pharmacy";
import { formatDateTime, formatKshMinor } from "@/lib/format";
import { cn } from "@/lib/utils";

/** PHM-4: the append-only dispensing audit log, read-only, with CSV export. */
export function DispensingLog() {
  const [drugId, setDrugId] = useState("");
  const [batch, setBatch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const filters = {
    drug_id: drugId || undefined,
    batch_number: batch.trim() || undefined,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
  };
  const params = { ...filters, page, page_size: 25 };
  const log = useQuery({
    queryKey: pharmacyKeys.log(params),
    queryFn: () => listDispensingLog(params),
    placeholderData: keepPreviousData,
  });
  const drugs = useQuery({
    queryKey: pharmacyKeys.drugs({ include_inactive: "true" }),
    queryFn: () => listDrugs({ include_inactive: "true" }),
    staleTime: 60_000,
  });
  const rows = log.data?.items ?? [];
  const reset = (fn: () => void) => {
    fn();
    setPage(1);
  };

  return (
    <Panel
      title="Dispensing log"
      action={
        <Button
          variant="outline"
          onClick={() =>
            downloadCsv("/pharmacy/dispensing-log", "dispensing-log.csv", {
              ...filters,
              format: "csv",
            }).catch((error: unknown) => toast.error(errorMessage(error)))
          }
        >
          <Download /> Export CSV
        </Button>
      }
    >
      <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Field label="Drug">
          <select
            className={inputCls}
            value={drugId}
            onChange={(event) => reset(() => setDrugId(event.target.value))}
          >
            <option value="">All drugs</option>
            {(drugs.data?.items ?? []).map((drug) => (
              <option key={drug.id} value={drug.id}>
                {drug.display_name}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Batch number">
          <input
            className={inputCls}
            value={batch}
            onChange={(event) => reset(() => setBatch(event.target.value))}
          />
        </Field>
        <Field label="From">
          <input
            type="date"
            className={inputCls}
            value={dateFrom}
            onChange={(event) => reset(() => setDateFrom(event.target.value))}
          />
        </Field>
        <Field label="To">
          <input
            type="date"
            className={inputCls}
            value={dateTo}
            onChange={(event) => reset(() => setDateTo(event.target.value))}
          />
        </Field>
      </div>
      <div className={tableWrap}>
        <table className="w-full" aria-label="Dispensing log">
          <thead>
            <tr className={theadRow}>
              <th className={th}>Time</th>
              <th className={th}>Drug</th>
              <th className={th}>Batch</th>
              <th className={th}>Qty</th>
              <th className={th}>Patient</th>
              <th className={th}>Dispensed by</th>
              <th className={th}>Unit price</th>
            </tr>
          </thead>
          <tbody>
            {log.isLoading ? (
              <tr>
                <td colSpan={7} className="p-3">
                  <LoadingRows rows={4} />
                </td>
              </tr>
            ) : log.error ? (
              <tr>
                <td colSpan={7} className="p-3">
                  <ErrorBlock error={log.error} onRetry={() => void log.refetch()} />
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <EmptyState cols={7} message="No dispensing recorded for these filters." />
            ) : (
              rows.map((row) => (
                <tr key={row.id} className={tbodyRow}>
                  <td className={td}>{formatDateTime(row.timestamp)}</td>
                  <td className={cn(td, "font-medium")}>{row.drug_name}</td>
                  <td className={td}>{row.batch_number}</td>
                  <td className={td}>
                    {row.qty}
                    {row.reversal_of && <Badge tone="warning">Reversal</Badge>}
                  </td>
                  <td className={td}>{row.patient_name ?? "—"}</td>
                  <td className={td}>{row.dispensed_by_name ?? "—"}</td>
                  <td className={td}>{formatKshMinor(row.unit_price_snapshot)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      {log.data && (
        <ListPagination
          page={page}
          pages={log.data.meta.pages}
          total={log.data.meta.total}
          noun="entries"
          onPage={setPage}
        />
      )}
    </Panel>
  );
}
