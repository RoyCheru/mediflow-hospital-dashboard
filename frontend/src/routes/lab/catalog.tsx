import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { keepPreviousData, useMutation, useQuery } from "@tanstack/react-query";
import { Plus, Search, ShieldAlert } from "lucide-react";
import { toast } from "sonner";
import {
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
import { errorMessage } from "@/lib/api/client";
import {
  createLabPanel,
  createLabTest,
  getReferenceData,
  labKeys,
  listCatalog,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { canEditCatalog } from "@/lib/labAccess";
import { cn } from "@/lib/utils";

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
  ["inactive", "Inactive"],
] as const;

function minutes(value: number | null) {
  if (value === null) return "—";
  return value >= 60 && value % 60 === 0 ? `${value / 60} h` : `${value} min`;
}

function CatalogPage() {
  const { user } = useAuth();
  const editable = canEditCatalog(user?.role);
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
  const set = (key: keyof typeof filters) => (value: string) => {
    setFilters({ ...filters, [key]: value });
    setPage(1);
  };
  const items = catalog.data?.items ?? [];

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
          editable && (
            <>
              <Button variant="outline" onClick={() => setCreating("panel")}>
                <Plus /> New panel
              </Button>
              <Button onClick={() => setCreating("test")}>
                <Plus /> New test
              </Button>
            </>
          )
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
        <div className={tableWrap}>
          <table className="w-full" aria-label="Lab catalog">
            <thead>
              <tr className={theadRow}>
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
                  <td colSpan={5} className="p-3">
                    <LoadingRows rows={6} />
                  </td>
                </tr>
              ) : catalog.error ? (
                <tr>
                  <td colSpan={5} className="p-3">
                    <ErrorBlock error={catalog.error} onRetry={() => void catalog.refetch()} />
                  </td>
                </tr>
              ) : items.length === 0 ? (
                <EmptyState
                  cols={5}
                  message="No tests yet. A lab manager can load the seed library with `flask seed-lab-catalog`."
                />
              ) : (
                items.map((item) => (
                  <tr key={item.id} className={tbodyRow}>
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
