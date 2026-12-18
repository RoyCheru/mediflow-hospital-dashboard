import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Download, Plus, Search, ShieldAlert, Upload } from "lucide-react";
import { toast } from "sonner";
import {
  Badge,
  EmptyState,
  Field,
  Modal,
  PageHeader,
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
import { StatusBadges } from "@/components/lab/StatusBadges";
import { CatalogBulkImportDialog } from "@/components/lab/CatalogBulkImportDialog";
import { errorMessage } from "@/lib/api/client";
import {
  bulkApproveItems,
  createLabPanel,
  createLabTest,
  downloadCatalogExport,
  downloadCatalogTemplate,
  downloadPriceTemplate,
  getReferenceData,
  labKeys,
  listCatalog,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { saveBlob } from "@/lib/download";
import {
  canApproveCatalog,
  canEditCatalog,
  canExportCatalog,
  canImportPrices,
} from "@/lib/labAccess";
import { cn } from "@/lib/utils";
import type { BulkApproveResult, CatalogItem } from "@/types/lab";

export const Route = createFileRoute("/lab/catalog")({
  head: () => ({ meta: [{ title: "Test catalog — MediFlow" }] }),
  component: CatalogPage,
});

const STATUS_OPTIONS = [
  ["", "Any status"],
  ["draft", "Draft"],
  ["pending_approval", "Awaiting approval"],
  ["approved", "Approved"],
  ["range_required", "Range required"],
  ["needs_price", "Needs price"],
  ["validation_errors", "Validation errors"],
  ["validation_warnings", "Validation warnings"],
  ["needs_attention", "Needs attention"],
  ["inactive", "Inactive"],
] as const;

function minutes(value: number | null) {
  if (value === null) return "—";
  return value >= 60 && value % 60 === 0 ? `${value / 60} h` : `${value} min`;
}

function CatalogPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const editable = canEditCatalog(user?.role);
  const approver = canApproveCatalog(user?.role);
  const exporter = canExportCatalog(user?.role);
  const priceImporter = canImportPrices(user?.role);
  const [filters, setFilters] = useState({
    q: "",
    kind: "",
    department_id: "",
    status: "",
    sensitive: "",
    loinc_status: "",
  });
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState<"test" | "panel" | null>(null);
  const [importKind, setImportKind] = useState<"catalog" | "prices" | null>(null);
  const [exportScope, setExportScope] = useState<"approved" | "drafts">("approved");
  const [selected, setSelected] = useState<CatalogItem[]>([]);
  const [skipped, setSkipped] = useState<BulkApproveResult["skipped"]>([]);
  const params = {
    ...Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== "")),
    page,
    page_size: 50,
  };
  const catalog = useQuery({
    queryKey: labKeys.catalog(params),
    queryFn: () => listCatalog(params),
    placeholderData: keepPreviousData,
  });
  const reference = useQuery({ queryKey: labKeys.reference, queryFn: getReferenceData });
  const approveSelected = useMutation({
    mutationFn: () => bulkApproveItems(selected.map((item) => ({ kind: item.kind, id: item.id }))),
    onSuccess: (result) => {
      toast.success(`Approved ${result.approved.length}; skipped ${result.skipped.length}`, {
        description: result.skipped.length
          ? "Skipped items are listed below the table with the reason."
          : undefined,
      });
      setSkipped(result.skipped);
      setSelected([]);
      void queryClient.invalidateQueries({ queryKey: labKeys.all });
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const set = (key: keyof typeof filters) => (value: string) => {
    setFilters({ ...filters, [key]: value });
    setPage(1);
    setSelected([]);
  };
  const items = catalog.data?.items ?? [];
  const selectedIds = new Set(selected.map((item) => item.id));
  const allOnPageSelected = items.length > 0 && items.every((item) => selectedIds.has(item.id));
  const toggleItem = (item: CatalogItem) => {
    setSelected((current) =>
      current.some((row) => row.id === item.id)
        ? current.filter((row) => row.id !== item.id)
        : [...current, item],
    );
  };
  const togglePage = () => {
    if (allOnPageSelected) {
      setSelected((current) => current.filter((row) => !items.some((i) => i.id === row.id)));
    } else {
      setSelected((current) => [
        ...current,
        ...items.filter((item) => !current.some((row) => row.id === item.id)),
      ]);
    }
  };
  const download = async (save: () => Promise<Blob>, filename: string) => {
    try {
      saveBlob(await save(), filename);
    } catch (failure) {
      toast.error(errorMessage(failure));
    }
  };
  return (
    <div>
      <PageHeader
        title="Test catalog"
        subtitle={
          editable
            ? "Tests and panels. Edits are drafts until you approve them."
            : "Read-only: only the lab manager edits the catalog."
        }
        actions={
          <div className="flex flex-wrap items-center gap-2">
            {editable && (
              <>
                <Button
                  variant="outline"
                  onClick={() =>
                    void download(
                      () => downloadCatalogTemplate("xlsx"),
                      "lab-catalog-template.xlsx",
                    )
                  }
                >
                  <Download /> Template
                </Button>
                <Button variant="outline" onClick={() => setImportKind("catalog")}>
                  <Upload /> Import catalog
                </Button>
              </>
            )}
            {exporter && (
              <>
                <select
                  aria-label="Export scope"
                  className={cn(inputCls, "w-auto")}
                  value={exportScope}
                  onChange={(event) => setExportScope(event.target.value as "approved" | "drafts")}
                >
                  <option value="approved">Approved versions</option>
                  <option value="drafts">Working copies / drafts</option>
                </select>
                <Button
                  variant="outline"
                  onClick={() =>
                    void download(
                      () => downloadCatalogExport(exportScope, "xlsx"),
                      `lab-catalog-${exportScope}.xlsx`,
                    )
                  }
                >
                  <Download /> Export
                </Button>
              </>
            )}
            {priceImporter && (
              <>
                <Button
                  variant="outline"
                  onClick={() =>
                    void download(() => downloadPriceTemplate("xlsx"), "lab-price-template.xlsx")
                  }
                >
                  <Download /> Price template
                </Button>
                <Button variant="outline" onClick={() => setImportKind("prices")}>
                  <Upload /> Bulk prices
                </Button>
              </>
            )}
            {editable && (
              <>
                <Button variant="outline" onClick={() => setCreating("panel")}>
                  <Plus /> New panel
                </Button>
                <Button onClick={() => setCreating("test")}>
                  <Plus /> New test
                </Button>
              </>
            )}
          </div>
        }
      />
      <Panel>
        <div className="mb-4 grid gap-3 md:grid-cols-3 xl:grid-cols-6">
          <div className="relative md:col-span-2">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <input
              className={cn(inputCls, "pl-10")}
              placeholder="Search name or code"
              aria-label="Search catalog"
              value={filters.q}
              onChange={(event) => set("q")(event.target.value)}
            />
          </div>
          <select
            aria-label="Department"
            className={inputCls}
            value={filters.department_id}
            onChange={(event) => set("department_id")(event.target.value)}
          >
            <option value="">All departments</option>
            {reference.data?.departments.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
          <select
            aria-label="Kind"
            className={inputCls}
            value={filters.kind}
            onChange={(event) => set("kind")(event.target.value)}
          >
            <option value="">Tests and panels</option>
            <option value="test">Tests</option>
            <option value="panel">Panels</option>
          </select>
          <select
            aria-label="Status"
            className={inputCls}
            value={filters.status}
            onChange={(event) => set("status")(event.target.value)}
          >
            {STATUS_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <select
            aria-label="LOINC status"
            className={inputCls}
            value={filters.loinc_status}
            onChange={(event) => set("loinc_status")(event.target.value)}
          >
            <option value="">Any LOINC status</option>
            <option value="pending">LOINC pending</option>
            <option value="ambiguous">LOINC ambiguous</option>
            <option value="mapped">LOINC mapped</option>
            <option value="manual">LOINC manual</option>
          </select>
        </div>
        {approver && selected.length > 0 && (
          <div className="mb-3 flex flex-wrap items-center gap-2 rounded-xl bg-secondary/60 p-3 text-sm">
            <span className="font-semibold">{selected.length} selected</span>
            <Button
              size="sm"
              onClick={() => approveSelected.mutate()}
              disabled={approveSelected.isPending}
            >
              <CheckCircle2 /> Approve selected
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setSelected([])}>
              Clear
            </Button>
          </div>
        )}
        {skipped.length > 0 && (
          <div
            role="status"
            className="mb-3 rounded-xl border border-warning/40 bg-warning/10 p-3 text-xs"
          >
            <div className="flex items-center justify-between gap-2">
              <p className="font-semibold text-warning">Skipped items</p>
              <button type="button" className="underline" onClick={() => setSkipped([])}>
                Dismiss
              </button>
            </div>
            <ul className="mt-1 space-y-1" aria-label="Skipped approval reasons">
              {skipped.map((item, index) => (
                <li key={`${item.code ?? item.id}-${index}`}>
                  <span className="font-medium">{item.code ?? item.id ?? "Item"}:</span>{" "}
                  {item.reason}
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className={tableWrap}>
          <table className="w-full" aria-label="Lab catalog">
            <thead>
              <tr className={theadRow}>
                {approver && (
                  <th className={th}>
                    <input
                      type="checkbox"
                      aria-label="Select all catalog items"
                      checked={allOnPageSelected}
                      onChange={togglePage}
                    />
                  </th>
                )}
                <th className={th}>Name</th>
                <th className={th}>Department</th>
                <th className={th}>Specimen</th>
                <th className={th}>TAT (routine / STAT)</th>
                <th className={th}>Status</th>
              </tr>
            </thead>
            <tbody>
              {catalog.isLoading ? (
                <tr>
                  <td colSpan={approver ? 6 : 5} className="p-3">
                    <LoadingRows rows={6} />
                  </td>
                </tr>
              ) : catalog.error ? (
                <tr>
                  <td colSpan={approver ? 6 : 5} className="p-3">
                    <ErrorBlock error={catalog.error} onRetry={() => void catalog.refetch()} />
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <EmptyState
                  cols={approver ? 6 : 5}
                  message="No tests yet. A lab manager can load the seed library with `flask seed-lab-catalog`."
                />
              ) : (
                items.map((item) => (
                  <tr key={item.id} className={tbodyRow}>
                    {approver && (
                      <td className={td}>
                        <input
                          type="checkbox"
                          aria-label={`Select ${item.code}`}
                          checked={selectedIds.has(item.id)}
                          onChange={() => toggleItem(item)}
                        />
                      </td>
                    )}
                    <td className={cn(td, "font-medium")}>
                      <Link
                        to={item.kind === "test" ? "/lab/tests/$testId" : "/lab/panels/$panelId"}
                        params={item.kind === "test" ? { testId: item.id } : { panelId: item.id }}
                        className="hover:underline"
                      >
                        {item.name}
                      </Link>
                      <p className="text-xs text-muted-foreground">
                        {item.code} ·{" "}
                        {item.kind === "panel"
                          ? `Panel of ${item.members.length}`
                          : `${item.parameter_count} parameters`}
                        {item.is_sensitive && (
                          <ShieldAlert
                            className="ml-1 inline h-3.5 w-3.5 text-warning"
                            aria-label="Sensitive"
                          />
                        )}
                      </p>
                    </td>
                    <td className={td}>{item.department?.name ?? "—"}</td>
                    <td className={td}>
                      {item.kind === "test" ? (item.specimen_type?.name ?? "—") : "—"}
                    </td>
                    <td className={td}>
                      {item.kind === "test"
                        ? `${minutes(item.tat_routine_minutes)} / ${minutes(item.tat_stat_minutes)}`
                        : "—"}
                    </td>
                    <td className={cn(td, "whitespace-normal")}>
                      <StatusBadges item={item} />
                      {(item.validation?.errors.length ?? 0) > 0 && (
                        <span className="ml-1 inline-block">
                          <Badge tone="danger">
                            {`${item.validation?.errors.length} error${item.validation?.errors.length === 1 ? "" : "s"}`}
                          </Badge>
                        </span>
                      )}
                      {(item.validation?.warnings.length ?? 0) > 0 && (
                        <span className="ml-1 inline-block">
                          <Badge tone="warning">
                            {`${item.validation?.warnings.length} warning${item.validation?.warnings.length === 1 ? "" : "s"}`}
                          </Badge>
                        </span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
        {catalog.data && (
          <ListPagination
            page={page}
            pages={catalog.data.meta.pages}
            total={catalog.data.meta.total}
            noun="items"
            onPage={setPage}
          />
        )}
      </Panel>
      {creating && <CreateDialog kind={creating} onClose={() => setCreating(null)} />}
      {importKind && (
        <CatalogBulkImportDialog kind={importKind} onClose={() => setImportKind(null)} />
      )}
    </div>
  );
}

function CreateDialog({ kind, onClose }: { kind: "test" | "panel"; onClose: () => void }) {
  const navigate = useNavigate();
  const reference = useQuery({ queryKey: labKeys.reference, queryFn: getReferenceData });
  const [form, setForm] = useState({
    code: "",
    name: "",
    department_id: "",
    specimen_type_id: "",
    tat: "60",
    stat: "30",
  });
  const [error, setError] = useState<string | null>(null);
  const create = useMutation<{ id: string; name: string }, Error, void>({
    mutationFn: () =>
      kind === "test"
        ? createLabTest({
            code: form.code.trim(),
            name: form.name.trim(),
            department_id: form.department_id,
            specimen_type_id: form.specimen_type_id,
            tat_routine_minutes: Number(form.tat) || null,
            tat_stat_minutes: Number(form.stat) || null,
          })
        : createLabPanel({
            code: form.code.trim(),
            name: form.name.trim(),
            department_id: form.department_id,
          }),
    onSuccess: (item) => {
      toast.success(`${item.name} created as a draft`);
      if (kind === "test") void navigate({ to: "/lab/tests/$testId", params: { testId: item.id } });
      else void navigate({ to: "/lab/panels/$panelId", params: { panelId: item.id } });
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const submit = () => {
    if (!form.code.trim() || !form.name.trim() || !form.department_id)
      return setError("Code, name and department are required.");
    if (kind === "test" && !form.specimen_type_id) return setError("Choose a specimen type.");
    setError(null);
    create.mutate();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={kind === "test" ? "New test" : "New panel"}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={submit} disabled={create.isPending}>
            {create.isPending ? "Creating…" : "Create draft"}
          </Button>
        </>
      }
    >
      <form
        aria-label={kind === "test" ? "New test" : "New panel"}
        className="grid gap-3 sm:grid-cols-2"
        onSubmit={(event) => event.preventDefault()}
      >
        <Field label="Code">
          <input
            className={inputCls}
            value={form.code}
            onChange={(event) => setForm({ ...form, code: event.target.value })}
          />
        </Field>
        <Field label="Name">
          <input
            className={inputCls}
            value={form.name}
            onChange={(event) => setForm({ ...form, name: event.target.value })}
          />
        </Field>
        <Field label="Department">
          <select
            className={inputCls}
            value={form.department_id}
            onChange={(event) => setForm({ ...form, department_id: event.target.value })}
          >
            <option value="">Choose…</option>
            {reference.data?.departments.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </Field>
        {kind === "test" && (
          <>
            <Field label="Specimen type">
              <select
                className={inputCls}
                value={form.specimen_type_id}
                onChange={(event) => setForm({ ...form, specimen_type_id: event.target.value })}
              >
                <option value="">Choose…</option>
                {reference.data?.specimen_types.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Turnaround, routine (min)">
              <input
                type="number"
                className={inputCls}
                value={form.tat}
                onChange={(event) => setForm({ ...form, tat: event.target.value })}
              />
            </Field>
            <Field label="Turnaround, STAT (min)">
              <input
                type="number"
                className={inputCls}
                value={form.stat}
                onChange={(event) => setForm({ ...form, stat: event.target.value })}
              />
            </Field>
          </>
        )}
      </form>
      {error && (
        <p role="alert" className="mt-2 text-sm font-medium text-destructive">
          {error}
        </p>
      )}
    </Modal>
  );
}
