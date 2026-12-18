import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, GripVertical, Plus } from "lucide-react";
import { toast } from "sonner";
import { Badge, Field, Modal, Panel, inputCls, textareaCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { LoincPicker } from "@/components/lab/LoincPicker";
import { errorMessage } from "@/lib/api/client";
import {
  addParameter,
  addRange,
  addRule,
  addTestCase,
  getReferenceData,
  labKeys,
  reorderParameters,
  saveFormula,
  updateLabTest,
  updateParameter,
  updateRange,
  updateRule,
} from "@/lib/api/lab";
import { cn } from "@/lib/utils";
import type {
  LabParameter,
  LabRange,
  LabResultType,
  LabTestDetail,
  ValueOption,
} from "@/types/lab";

const RESULT_TYPES: LabResultType[] = [
  "numeric",
  "coded",
  "semi_quantitative",
  "titre",
  "text",
  "calculated",
];

function useSave<T>(fn: () => Promise<T>, message: string, testId: string, onDone?: () => void) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: fn,
    onSuccess: () => {
      toast.success(message);
      setError(null);
      void queryClient.invalidateQueries({ queryKey: labKeys.test(testId) });
      void queryClient.invalidateQueries({ queryKey: ["lab", "catalog"] });
      void queryClient.invalidateQueries({ queryKey: labKeys.approvals });
      onDone?.();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  return { mutation, error, setError };
}

function ErrorLine({ error }: { error: string | null }) {
  if (!error) return null;
  return (
    <p role="alert" className="mt-2 text-sm font-medium text-destructive">
      {error}
    </p>
  );
}

const num = (value: string) => (value.trim() === "" ? null : Number(value));
const show = (value: number | null | undefined) =>
  value === null || value === undefined ? "" : String(value);

// --- Basics -------------------------------------------------------------------------------

export function BasicsTab({ test, editable }: { test: LabTestDetail; editable: boolean }) {
  const reference = useQuery({ queryKey: labKeys.reference, queryFn: getReferenceData });
  const [form, setForm] = useState(() => toForm(test));
  useEffect(() => setForm(toForm(test)), [test]);
  const save = useSave(
    () =>
      updateLabTest(test.id, {
        name: form.name,
        short_code: form.short_code || null,
        department_id: form.department_id,
        specimen_type_id: form.specimen_type_id,
        tat_routine_minutes: num(form.tat),
        tat_stat_minutes: num(form.stat),
        is_sensitive: form.is_sensitive,
        description: form.description || null,
        patient_preparation: form.patient_preparation || null,
        differential: differentialBody(form),
      }),
    "Saved as draft",
    test.id,
  );
  return (
    <form
      aria-label="Basics"
      className="grid gap-3 sm:grid-cols-2"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutation.mutate();
      }}
    >
      <Field label="Name">
        <input
          className={inputCls}
          disabled={!editable}
          value={form.name}
          onChange={(e) => setForm({ ...form, name: e.target.value })}
        />
      </Field>
      <Field label="Short code">
        <input
          className={inputCls}
          disabled={!editable}
          value={form.short_code}
          onChange={(e) => setForm({ ...form, short_code: e.target.value })}
        />
      </Field>
      <Field label="Department">
        <select
          className={inputCls}
          disabled={!editable}
          value={form.department_id}
          onChange={(e) => setForm({ ...form, department_id: e.target.value })}
        >
          {reference.data?.departments.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </Field>
      <Field label="Specimen type">
        <select
          className={inputCls}
          disabled={!editable}
          value={form.specimen_type_id}
          onChange={(e) => setForm({ ...form, specimen_type_id: e.target.value })}
        >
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
          disabled={!editable}
          value={form.tat}
          onChange={(e) => setForm({ ...form, tat: e.target.value })}
        />
      </Field>
      <Field label="Turnaround, STAT (min)">
        <input
          type="number"
          className={inputCls}
          disabled={!editable}
          value={form.stat}
          onChange={(e) => setForm({ ...form, stat: e.target.value })}
        />
      </Field>
      <Field label="Description">
        <textarea
          className={textareaCls}
          disabled={!editable}
          value={form.description}
          onChange={(e) => setForm({ ...form, description: e.target.value })}
        />
      </Field>
      <Field label="Patient preparation">
        <textarea
          className={textareaCls}
          disabled={!editable}
          value={form.patient_preparation}
          onChange={(e) => setForm({ ...form, patient_preparation: e.target.value })}
        />
      </Field>
      <Field label="Differential: parameter codes that must add up (comma-separated)">
        <input
          className={inputCls}
          disabled={!editable}
          placeholder="neut_pct, lymph_pct, mono_pct, eos_pct, baso_pct"
          value={form.diff_codes}
          onChange={(e) => setForm({ ...form, diff_codes: e.target.value })}
        />
      </Field>
      <div className="grid grid-cols-2 gap-2">
        <Field label="Differential total">
          <input
            className={inputCls}
            disabled={!editable}
            value={form.diff_total}
            onChange={(e) => setForm({ ...form, diff_total: e.target.value })}
          />
        </Field>
        <Field label="Tolerance (±)">
          <input
            className={inputCls}
            disabled={!editable}
            value={form.diff_tolerance}
            onChange={(e) => setForm({ ...form, diff_tolerance: e.target.value })}
          />
        </Field>
      </div>
      <label className="flex items-start gap-2 text-sm sm:col-span-2">
        <input
          type="checkbox"
          className="mt-1"
          disabled={!editable}
          checked={form.is_sensitive}
          onChange={(e) => setForm({ ...form, is_sensitive: e.target.checked })}
        />
        <span>
          <span className="font-semibold">Sensitive test (delivery restricted)</span>
          <span className="block text-xs text-muted-foreground">
            Results of sensitive tests are never sent by WhatsApp or email; patients get only a
            report-ready notice (LAB-17).
          </span>
        </span>
      </label>
      {editable && (
        <div className="sm:col-span-2">
          <Button type="submit" disabled={save.mutation.isPending}>
            {save.mutation.isPending ? "Saving…" : "Save basics"}
          </Button>
          <ErrorLine error={save.error} />
        </div>
      )}
    </form>
  );
}

function toForm(test: LabTestDetail) {
  return {
    name: test.name,
    short_code: test.short_code ?? "",
    department_id: test.department?.id ?? "",
    specimen_type_id: test.specimen_type?.id ?? "",
    tat: show(test.tat_routine_minutes),
    stat: show(test.tat_stat_minutes),
    is_sensitive: test.is_sensitive,
    description: test.description ?? "",
    patient_preparation: test.patient_preparation ?? "",
    diff_codes: test.differential?.codes.join(", ") ?? "",
    diff_total: show(test.differential?.total ?? 100),
    diff_tolerance: show(test.differential?.tolerance ?? 2),
  };
}

/** LAB-11: the differential check (versioned with the test). Empty codes: none. */
function differentialBody(form: ReturnType<typeof toForm>) {
  const codes = form.diff_codes
    .split(",")
    .map((code) => code.trim())
    .filter(Boolean);
  if (codes.length === 0) return null;
  return { codes, total: num(form.diff_total) ?? 100, tolerance: num(form.diff_tolerance) ?? 2 };
}

/** "mg/dL 88.4" or "mg/dL 88.4 0" per line: value in the parameter unit = typed x factor + offset. */
function parseAlternateUnits(text: string) {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)
    .map((line) => {
      const [unit = "", factor = "", offset = "0"] = line.split(/\s+/);
      return { unit, factor: Number(factor), offset: Number(offset) };
    });
}

// --- Parameters -----------------------------------------------------------------------------

export function ParametersTab({ test, editable }: { test: LabTestDetail; editable: boolean }) {
  const active = test.parameters.filter((item) => item.is_active);
  const [editing, setEditing] = useState<LabParameter | "new" | null>(null);
  const [dragId, setDragId] = useState<string | null>(null);
  const [orderError, setOrderError] = useState<string | null>(null);
  const queryClient = useQueryClient();
  const move = useMutation({
    mutationFn: (ids: string[]) => reorderParameters(test.id, ids),
    onSuccess: () => {
      toast.success("Display order saved");
      setOrderError(null);
      void queryClient.invalidateQueries({ queryKey: labKeys.test(test.id) });
    },
    onError: (failure: unknown) => setOrderError(errorMessage(failure)),
  });
  const order = (from: number, to: number) => {
    if (to < 0 || to >= active.length) return;
    const ids = active.map((item) => item.id);
    const [moved] = ids.splice(from, 1);
    ids.splice(to, 0, moved as string);
    move.mutate(ids);
  };
  return (
    <div>
      <ol className="space-y-2" aria-label="Parameters">
        {active.map((parameter, index) => (
          <li
            key={parameter.id}
            draggable={editable}
            onDragStart={() => setDragId(parameter.id)}
            onDragOver={(event) => event.preventDefault()}
            onDrop={() => {
              const from = active.findIndex((item) => item.id === dragId);
              if (from >= 0 && from !== index) order(from, index);
              setDragId(null);
            }}
            className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-secondary/40 p-3"
          >
            {editable && (
              <GripVertical className="h-4 w-4 cursor-grab text-muted-foreground" aria-hidden />
            )}
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold">
                {parameter.name}{" "}
                <span className="text-xs font-normal text-muted-foreground">
                  ({parameter.code})
                </span>
              </p>
              <p className="text-xs text-muted-foreground">
                {[
                  parameter.result_type.replace("_", "-"),
                  parameter.unit,
                  parameter.visibility === "hidden" ? "hidden helper" : null,
                  parameter.plausibility_low !== null
                    ? `plausible ${parameter.plausibility_low}–${parameter.plausibility_high}`
                    : null,
                  parameter.delta_mode
                    ? `delta ${parameter.delta_value}${parameter.delta_mode === "percent" ? "%" : ""} in ${parameter.delta_window_hours} h`
                    : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>
            {parameter.needs_formula && <Badge tone="warning">Needs formula</Badge>}
            {parameter.result_type !== "text" &&
              parameter.result_type !== "coded" &&
              parameter.ranges.length === 0 && <Badge tone="warning">Range required</Badge>}
            {editable && (
              <span className="flex gap-1">
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Move ${parameter.code} up`}
                  onClick={() => order(index, index - 1)}
                >
                  <ArrowUp />
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Move ${parameter.code} down`}
                  onClick={() => order(index, index + 1)}
                >
                  <ArrowDown />
                </Button>
                <Button size="sm" variant="outline" onClick={() => setEditing(parameter)}>
                  Edit
                </Button>
              </span>
            )}
          </li>
        ))}
      </ol>
      {editable && (
        <Button className="mt-3" variant="outline" onClick={() => setEditing("new")}>
          <Plus /> Add parameter
        </Button>
      )}
      <ErrorLine error={orderError} />
      {editing && (
        <ParameterDialog
          test={test}
          parameter={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

function ParameterDialog({
  test,
  parameter,
  onClose,
}: {
  test: LabTestDetail;
  parameter: LabParameter | null;
  onClose: () => void;
}) {
  const [form, setForm] = useState({
    code: parameter?.code ?? "",
    name: parameter?.name ?? "",
    unit: parameter?.unit ?? "",
    ucum: parameter?.ucum ?? "",
    decimals: show(parameter?.decimals ?? 1),
    result_type: parameter?.result_type ?? ("numeric" as LabResultType),
    value_set: (parameter?.value_set ?? [])
      .map((item) => `${item.value}${item.normal ? " *" : ""}`)
      .join("\n"),
    plausibility_low: show(parameter?.plausibility_low),
    plausibility_high: show(parameter?.plausibility_high),
    delta_mode: parameter?.delta_mode ?? "",
    delta_value: show(parameter?.delta_value),
    delta_window_hours: show(parameter?.delta_window_hours),
    better_direction: parameter?.better_direction ?? "none",
    visibility: parameter?.visibility ?? "printed",
    alternate_units: (parameter?.alternate_units ?? [])
      .map((item) => `${item.unit} ${item.factor}${item.offset ? ` ${item.offset}` : ""}`)
      .join("\n"),
  });
  const coded =
    form.result_type === "coded" ||
    form.result_type === "semi_quantitative" ||
    form.result_type === "titre";
  const valueSet = (): ValueOption[] =>
    form.value_set
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean)
      .map((line) => ({ value: line.replace(/\s*\*$/, ""), normal: line.endsWith("*") }));
  const body = () => ({
    name: form.name,
    unit: form.unit || null,
    ucum: form.ucum || null,
    decimals: Number(form.decimals) || 0,
    result_type: form.result_type,
    value_set: coded ? valueSet() : null,
    plausibility_low: num(form.plausibility_low),
    plausibility_high: num(form.plausibility_high),
    delta_mode: form.delta_mode || null,
    delta_value: num(form.delta_value),
    delta_window_hours: num(form.delta_window_hours),
    better_direction: form.better_direction,
    visibility: form.visibility,
    ...(form.result_type === "numeric"
      ? { alternate_units: parseAlternateUnits(form.alternate_units) }
      : {}),
  });
  const save = useSave(
    () =>
      parameter
        ? updateParameter(parameter.id, body())
        : addParameter(test.id, { code: form.code, ...body() }),
    parameter ? "Parameter saved" : "Parameter added",
    test.id,
    onClose,
  );
  const deactivate = useSave(
    () => updateParameter(parameter?.id ?? "", { is_active: false }),
    "Parameter removed from the draft",
    test.id,
    onClose,
  );
  const set = (key: keyof typeof form) => (value: string) => setForm({ ...form, [key]: value });
  // UAT SETUP-1.3: units are chosen from the managed list, never typed.
  const reference = useQuery({ queryKey: labKeys.reference, queryFn: getReferenceData });
  const units = reference.data?.units ?? [];
  const unmanaged =
    Boolean(reference.data) && form.unit !== "" && !units.some((item) => item.code === form.unit);
  return (
    <Modal
      open
      onClose={onClose}
      wide
      title={parameter ? `Parameter ${parameter.code}` : "Add parameter"}
      footer={
        <>
          {parameter && (
            <Button variant="ghost" onClick={() => deactivate.mutation.mutate()}>
              Deactivate
            </Button>
          )}
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => save.mutation.mutate()} disabled={save.mutation.isPending}>
            {save.mutation.isPending ? "Saving…" : "Save"}
          </Button>
        </>
      }
    >
      <form
        aria-label="Parameter"
        className="grid gap-3 sm:grid-cols-3"
        onSubmit={(e) => e.preventDefault()}
      >
        <Field label="Code (formula variable)">
          <input
            className={inputCls}
            disabled={!!parameter}
            value={form.code}
            onChange={(e) => set("code")(e.target.value)}
          />
        </Field>
        <Field label="Name">
          <input
            className={inputCls}
            value={form.name}
            onChange={(e) => set("name")(e.target.value)}
          />
        </Field>
        <Field label="Result type">
          <select
            className={inputCls}
            value={form.result_type}
            onChange={(e) => set("result_type")(e.target.value)}
          >
            {RESULT_TYPES.map((type) => (
              <option key={type} value={type}>
                {type.replace("_", "-")}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Unit">
          <select
            className={inputCls}
            value={form.unit}
            onChange={(e) => {
              const unit = units.find((item) => item.code === e.target.value);
              setForm({
                ...form,
                unit: e.target.value,
                ucum: form.ucum || unit?.ucum || "",
              });
            }}
          >
            <option value="">No unit</option>
            {unmanaged && (
              <option value={form.unit}>
                {form.unit} (not in the managed list: choose another)
              </option>
            )}
            {units.map((item) => (
              <option key={item.code} value={item.code}>
                {item.code}
              </option>
            ))}
          </select>
          <span className="mt-1 block text-[11px] text-muted-foreground">
            Units come from the managed list. A missing unit is added in Lab settings.
          </span>
        </Field>
        <Field label="UCUM code">
          <input
            className={inputCls}
            value={form.ucum}
            onChange={(e) => set("ucum")(e.target.value)}
          />
        </Field>
        <Field label="Decimals">
          <input
            type="number"
            min={0}
            max={6}
            className={inputCls}
            value={form.decimals}
            onChange={(e) => set("decimals")(e.target.value)}
          />
        </Field>
        {coded && (
          <Field label="Values, one per line (lowest first; mark normal ones with *)">
            <textarea
              className={textareaCls}
              value={form.value_set}
              onChange={(e) => set("value_set")(e.target.value)}
            />
          </Field>
        )}
        <Field label="Plausibility low">
          <input
            className={inputCls}
            value={form.plausibility_low}
            onChange={(e) => set("plausibility_low")(e.target.value)}
          />
        </Field>
        <Field label="Plausibility high">
          <input
            className={inputCls}
            value={form.plausibility_high}
            onChange={(e) => set("plausibility_high")(e.target.value)}
          />
        </Field>
        <Field label="Visibility">
          <select
            className={inputCls}
            value={form.visibility}
            onChange={(e) => set("visibility")(e.target.value)}
          >
            <option value="printed">Printed</option>
            <option value="hidden">Hidden helper value</option>
          </select>
        </Field>
        <Field label="Better direction (optional)">
          <select
            className={inputCls}
            value={form.better_direction}
            onChange={(e) => set("better_direction")(e.target.value)}
          >
            <option value="none">Not set</option>
            <option value="lower">Lower is better</option>
            <option value="higher">Higher is better</option>
            <option value="band">Within a band</option>
          </select>
        </Field>
        <Field label="Delta check">
          <select
            className={inputCls}
            value={form.delta_mode}
            onChange={(e) => set("delta_mode")(e.target.value)}
          >
            <option value="">None</option>
            <option value="percent">Percent change</option>
            <option value="absolute">Absolute change</option>
          </select>
        </Field>
        <Field label={form.delta_mode ? "Delta limit (required, above 0)" : "Delta limit"}>
          <input
            className={inputCls}
            value={form.delta_value}
            onChange={(e) => set("delta_value")(e.target.value)}
          />
        </Field>
        <Field
          label={form.delta_mode ? "Delta window in hours (required)" : "Delta window (hours)"}
        >
          <input
            className={inputCls}
            value={form.delta_window_hours}
            onChange={(e) => set("delta_window_hours")(e.target.value)}
          />
        </Field>
        {form.result_type === "numeric" && (
          <Field label="Alternative units: one per line, “unit factor [offset]”">
            <textarea
              className={textareaCls}
              rows={2}
              placeholder="mg/dL 88.4"
              value={form.alternate_units}
              onChange={(e) => set("alternate_units")(e.target.value)}
            />
          </Field>
        )}
      </form>
      <ErrorLine error={save.error ?? deactivate.error} />
    </Modal>
  );
}

// --- Ranges ------------------------------------------------------------------------------------

function ageLabel(range: LabRange) {
  const high = range.age_high_value === null ? "+" : `–${range.age_high_value}`;
  return `${range.age_low_value}${high} ${range.age_unit}`;
}

export function RangesTab({ test, editable }: { test: LabTestDetail; editable: boolean }) {
  const [editing, setEditing] = useState<{
    parameter: LabParameter;
    range: LabRange | null;
  } | null>(null);
  const numeric = test.parameters.filter(
    (item) => item.is_active && ["numeric", "calculated"].includes(item.result_type),
  );
  return (
    <div className="space-y-4">
      {test.validation.errors
        .concat(test.validation.warnings)
        .filter((m) => /range|overlap/.test(m)).length > 0 && (
        <ul className="rounded-xl bg-warning/10 p-3 text-xs" aria-label="Range warnings">
          {test.validation.errors
            .filter((m) => /overlap/.test(m))
            .map((m) => (
              <li key={m} className="text-destructive">
                {m}
              </li>
            ))}
          {test.validation.warnings
            .filter((m) => /range/.test(m))
            .map((m) => (
              <li key={m} className="text-warning">
                {m}
              </li>
            ))}
        </ul>
      )}
      {numeric.map((parameter) => (
        <section key={parameter.id} aria-label={`Ranges for ${parameter.code}`}>
          <div className="mb-1 flex items-center justify-between">
            <p className="text-sm font-semibold">
              {parameter.name}{" "}
              <span className="font-normal text-muted-foreground">{parameter.unit}</span>
            </p>
            {editable && (
              <Button
                size="sm"
                variant="outline"
                onClick={() => setEditing({ parameter, range: null })}
              >
                <Plus /> Add range
              </Button>
            )}
          </div>
          {parameter.ranges.length === 0 ? (
            <Badge tone="warning">Range required</Badge>
          ) : (
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-xs text-muted-foreground">
                  <th>Sex</th>
                  <th>Age</th>
                  <th>Condition</th>
                  <th>Low–high</th>
                  <th>Critical</th>
                  <th>Status</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {parameter.ranges.map((range) => (
                  <tr key={range.id} className="border-t border-border">
                    <td>{range.sex}</td>
                    <td>{ageLabel(range)}</td>
                    <td>{range.condition ?? "—"}</td>
                    <td>{`${show(range.low) || "—"} – ${show(range.high) || "—"}`}</td>
                    <td>
                      {range.critical_low === null && range.critical_high === null
                        ? "not set"
                        : `≤${show(range.critical_low) || "—"} / ≥${show(range.critical_high) || "—"}`}
                    </td>
                    <td>
                      <Badge tone={range.status === "approved" ? "success" : "muted"}>
                        {range.status === "approved" ? "Approved" : "Draft"}
                      </Badge>
                    </td>
                    <td className="text-right">
                      {editable && (
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setEditing({ parameter, range })}
                        >
                          Edit
                        </Button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {parameter.ranges.some((r) => r.source_note) && (
            <p className="mt-1 text-[11px] text-muted-foreground">
              Source: {parameter.ranges.find((r) => r.source_note)?.source_note}
            </p>
          )}
        </section>
      ))}
      {editing && (
        <RangeDialog
          testId={test.id}
          parameter={editing.parameter}
          range={editing.range}
          onClose={() => setEditing(null)}
        />
      )}
    </div>
  );
}

function RangeDialog({
  testId,
  parameter,
  range,
  onClose,
}: {
  testId: string;
  parameter: LabParameter;
  range: LabRange | null;
  onClose: () => void;
}) {
  const [form, setForm] = useState({
    sex: range?.sex ?? "any",
    age_unit: range?.age_unit ?? "years",
    age_low_value: show(range?.age_low_value ?? 18),
    age_high_value: show(range?.age_high_value),
    condition: range?.condition ?? "",
    low: show(range?.low),
    high: show(range?.high),
    critical_low: show(range?.critical_low),
    critical_high: show(range?.critical_high),
    source_note: range?.source_note ?? "",
  });
  const body = () => ({
    sex: form.sex,
    age_unit: form.age_unit,
    age_low_value: Number(form.age_low_value) || 0,
    age_high_value: num(form.age_high_value),
    condition: form.condition || null,
    low: num(form.low),
    high: num(form.high),
    critical_low: num(form.critical_low),
    critical_high: num(form.critical_high),
    source_note: form.source_note || null,
  });
  const save = useSave(
    () => (range ? updateRange(range.id, body()) : addRange(parameter.id, body())),
    "Range saved as draft",
    testId,
    onClose,
  );
  const remove = useSave(
    () => updateRange(range?.id ?? "", { is_active: false }),
    "Range removed from the draft",
    testId,
    onClose,
  );
  const set = (key: keyof typeof form) => (value: string) => setForm({ ...form, [key]: value });
  return (
    <Modal
      open
      onClose={onClose}
      wide
      title={`Range for ${parameter.name}`}
      footer={
        <>
          {range && (
            <Button variant="ghost" onClick={() => remove.mutation.mutate()}>
              Deactivate
            </Button>
          )}
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => save.mutation.mutate()} disabled={save.mutation.isPending}>
            Save range
          </Button>
        </>
      }
    >
      <form
        aria-label="Reference range"
        className="grid gap-3 sm:grid-cols-4"
        onSubmit={(e) => e.preventDefault()}
      >
        <Field label="Sex">
          <select
            className={inputCls}
            value={form.sex}
            onChange={(e) => set("sex")(e.target.value)}
          >
            <option value="any">Any</option>
            <option value="male">Male</option>
            <option value="female">Female</option>
          </select>
        </Field>
        <Field label="Age from">
          <input
            className={inputCls}
            value={form.age_low_value}
            onChange={(e) => set("age_low_value")(e.target.value)}
          />
        </Field>
        <Field label="Age to (exclusive)">
          <input
            className={inputCls}
            placeholder="no limit"
            value={form.age_high_value}
            onChange={(e) => set("age_high_value")(e.target.value)}
          />
        </Field>
        <Field label="Age unit">
          <select
            className={inputCls}
            value={form.age_unit}
            onChange={(e) => set("age_unit")(e.target.value)}
          >
            <option value="days">Days</option>
            <option value="months">Months</option>
            <option value="years">Years</option>
          </select>
        </Field>
        <Field label="Condition">
          <select
            className={inputCls}
            value={form.condition}
            onChange={(e) => set("condition")(e.target.value)}
          >
            <option value="">None</option>
            <option value="pregnant">Pregnant</option>
          </select>
        </Field>
        <Field label="Low">
          <input
            className={inputCls}
            value={form.low}
            onChange={(e) => set("low")(e.target.value)}
          />
        </Field>
        <Field label="High">
          <input
            className={inputCls}
            value={form.high}
            onChange={(e) => set("high")(e.target.value)}
          />
        </Field>
        <span />
        <Field label="Critical low (≤)">
          <input
            className={inputCls}
            value={form.critical_low}
            onChange={(e) => set("critical_low")(e.target.value)}
          />
        </Field>
        <Field label="Critical high (≥)">
          <input
            className={inputCls}
            value={form.critical_high}
            onChange={(e) => set("critical_high")(e.target.value)}
          />
        </Field>
        <Field label="Source or note">
          <input
            className={inputCls}
            value={form.source_note}
            onChange={(e) => set("source_note")(e.target.value)}
          />
        </Field>
      </form>
      <p className="mt-2 text-xs text-muted-foreground">
        Flags: below low is L, above high is H; at or beyond a critical limit is critical. Low and
        high themselves are normal.
      </p>
      <ErrorLine error={save.error ?? remove.error} />
    </Modal>
  );
}

// --- Rules ------------------------------------------------------------------------------------

export function RulesTab({ test, editable }: { test: LabTestDetail; editable: boolean }) {
  const [form, setForm] = useState({ condition: "", text: "", severity: "info" });
  const add = useSave(
    () => addRule({ test_id: test.id, ...form }),
    "Rule added",
    test.id,
    () => setForm({ condition: "", text: "", severity: "info" }),
  );
  const queryClient = useQueryClient();
  const toggle = useMutation({
    mutationFn: (rule: { id: string; is_active: boolean }) =>
      updateRule(rule.id, { is_active: !rule.is_active }),
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: labKeys.test(test.id) }),
  });
  const codes = test.parameters.filter((p) => p.is_active).map((p) => p.code);
  return (
    <div className="space-y-3">
      <ol className="space-y-2" aria-label="Interpretation rules">
        {test.rules.map((rule) => (
          <li
            key={rule.id}
            className={cn(
              "rounded-xl border border-border p-3 text-sm",
              !rule.is_active && "opacity-50",
            )}
          >
            <p className="font-mono text-xs">{rule.condition}</p>
            <p className="mt-1">{rule.text}</p>
            <div className="mt-1 flex items-center gap-2">
              <Badge
                tone={
                  rule.severity === "critical"
                    ? "danger"
                    : rule.severity === "abnormal"
                      ? "warning"
                      : "info"
                }
              >
                {rule.severity}
              </Badge>
              {editable && (
                <Button size="sm" variant="ghost" onClick={() => toggle.mutate(rule)}>
                  {rule.is_active ? "Deactivate" : "Activate"}
                </Button>
              )}
            </div>
          </li>
        ))}
      </ol>
      {editable && (
        <form
          aria-label="Add rule"
          className="grid gap-2 rounded-xl bg-secondary/40 p-3"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutation.mutate();
          }}
        >
          <Field label="Condition">
            <input
              className={cn(inputCls, "font-mono")}
              placeholder="egfr < 60 and age >= 18"
              value={form.condition}
              onChange={(e) => setForm({ ...form, condition: e.target.value })}
            />
          </Field>
          <p className="text-[11px] text-muted-foreground">
            Variables: {codes.join(", ")}, flag_&lt;code&gt; (normal, low, high, critical_low,
            critical_high, abnormal), age, female, male, pregnant. Functions: min, max, abs, round,
            ln, log10, pow, sqrt.
          </p>
          <Field label="Interpretation text">
            <input
              className={inputCls}
              value={form.text}
              onChange={(e) => setForm({ ...form, text: e.target.value })}
            />
          </Field>
          <Field label="Severity">
            <select
              className={inputCls}
              value={form.severity}
              onChange={(e) => setForm({ ...form, severity: e.target.value })}
            >
              <option value="info">Info</option>
              <option value="abnormal">Abnormal</option>
              <option value="critical">Critical</option>
            </select>
          </Field>
          <Button type="submit" disabled={add.mutation.isPending}>
            Add rule
          </Button>
          <ErrorLine error={add.error} />
        </form>
      )}
    </div>
  );
}

// --- Formulas ----------------------------------------------------------------------------------

export function FormulasTab({ test, editable }: { test: LabTestDetail; editable: boolean }) {
  const calculated = test.parameters.filter(
    (item) => item.is_active && item.result_type === "calculated",
  );
  if (calculated.length === 0)
    return (
      <p className="text-sm text-muted-foreground">
        No calculated parameters. Set a parameter's result type to calculated.
      </p>
    );
  return (
    <div className="space-y-6">
      {calculated.map((parameter) => (
        <FormulaEditor key={parameter.id} test={test} parameter={parameter} editable={editable} />
      ))}
    </div>
  );
}

function FormulaEditor({
  test,
  parameter,
  editable,
}: {
  test: LabTestDetail;
  parameter: LabParameter;
  editable: boolean;
}) {
  const formula = parameter.formula;
  const [form, setForm] = useState({
    expression: formula?.expression ?? "",
    applicability: formula?.applicability ?? "",
    applicability_message: formula?.applicability_message ?? "",
    method: formula?.method ?? "",
    required_settings: (formula?.required_settings ?? []).join(","),
    output_decimals: show(formula?.output_decimals ?? parameter.decimals),
  });
  const [testCase, setTestCase] = useState({
    inputs: "",
    expected: "",
    tolerance: "0.05",
    description: "",
  });
  const save = useSave(
    () =>
      saveFormula(parameter.id, {
        expression: form.expression,
        applicability: form.applicability || null,
        applicability_message: form.applicability_message || null,
        method: form.method || null,
        required_settings: form.required_settings
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        output_decimals: Number(form.output_decimals) || 0,
      }),
    "Formula saved as draft",
    test.id,
  );
  const add = useSave(
    () => {
      let inputs: Record<string, unknown>;
      try {
        inputs = JSON.parse(testCase.inputs || "{}");
      } catch {
        return Promise.reject(
          new Error('Inputs must be JSON, for example {"creat": 88.4, "age": 50, "sex": "male"}'),
        );
      }
      return addTestCase(formula?.id ?? "", {
        inputs,
        expected: testCase.expected.trim() === "" ? null : Number(testCase.expected),
        tolerance: Number(testCase.tolerance) || 0,
        description: testCase.description || null,
      });
    },
    "Test case added",
    test.id,
    () => setTestCase({ inputs: "", expected: "", tolerance: "0.05", description: "" }),
  );
  const others = test.parameters
    .filter((p) => p.is_active && p.id !== parameter.id)
    .map((p) => p.code);
  return (
    <section
      aria-label={`Formula for ${parameter.code}`}
      className="rounded-xl border border-border p-3"
    >
      <p className="mb-2 text-sm font-semibold">
        {parameter.name} ({parameter.code}){" "}
        {formula && (
          <Badge
            tone={formula.status === "approved" ? "success" : "muted"}
          >{`${formula.status} · v${formula.version}`}</Badge>
        )}
      </p>
      <form
        aria-label={`Formula ${parameter.code}`}
        className="grid gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          save.mutation.mutate();
        }}
      >
        <Field label="Expression">
          <textarea
            className={cn(textareaCls, "font-mono")}
            disabled={!editable}
            value={form.expression}
            onChange={(e) => setForm({ ...form, expression: e.target.value })}
          />
        </Field>
        {editable && (
          <div className="flex flex-wrap gap-1" aria-label="Insert parameter">
            {[...others, "age", "female", "male"].map((code) => (
              <button
                key={code}
                type="button"
                className="rounded-md bg-secondary px-2 py-0.5 font-mono text-xs hover:bg-accent"
                onClick={() =>
                  setForm({
                    ...form,
                    expression: `${form.expression}${form.expression ? " " : ""}${code}`,
                  })
                }
              >
                {code}
              </button>
            ))}
          </div>
        )}
        <div className="grid gap-2 sm:grid-cols-2">
          <Field label="Only when (applicability)">
            <input
              className={cn(inputCls, "font-mono")}
              disabled={!editable}
              placeholder="age >= 18"
              value={form.applicability}
              onChange={(e) => setForm({ ...form, applicability: e.target.value })}
            />
          </Field>
          <Field label="Message when not applicable">
            <input
              className={inputCls}
              disabled={!editable}
              value={form.applicability_message}
              onChange={(e) => setForm({ ...form, applicability_message: e.target.value })}
            />
          </Field>
          <Field label="Method">
            <input
              className={inputCls}
              disabled={!editable}
              value={form.method}
              onChange={(e) => setForm({ ...form, method: e.target.value })}
            />
          </Field>
          <Field label="Lab settings needed (mean_normal_pt, isi)">
            <input
              className={inputCls}
              disabled={!editable}
              value={form.required_settings}
              onChange={(e) => setForm({ ...form, required_settings: e.target.value })}
            />
          </Field>
        </div>
        {editable && (
          <Button type="submit" disabled={save.mutation.isPending}>
            Save formula
          </Button>
        )}
        <ErrorLine error={save.error} />
      </form>
      {formula && (
        <div className="mt-3">
          <p className="text-xs font-semibold uppercase text-muted-foreground">
            Test cases (required before approval)
          </p>
          <ul className="mt-1 space-y-1 text-xs" aria-label={`Test cases ${parameter.code}`}>
            {formula.test_cases.map((item) => (
              <li key={item.id} className="font-mono">
                {JSON.stringify(item.inputs)} →{" "}
                {item.expected === null ? "not calculable" : `${item.expected} ± ${item.tolerance}`}
              </li>
            ))}
            {formula.test_cases.length === 0 && (
              <li className="text-warning">No test cases yet.</li>
            )}
          </ul>
          {editable && (
            <form
              aria-label={`Add test case ${parameter.code}`}
              className="mt-2 grid gap-2 sm:grid-cols-4"
              onSubmit={(event) => {
                event.preventDefault();
                add.mutation.mutate();
              }}
            >
              <Field label="Inputs (JSON)">
                <input
                  className={cn(inputCls, "font-mono")}
                  placeholder='{"tbil": 20, "dbil": 5}'
                  value={testCase.inputs}
                  onChange={(e) => setTestCase({ ...testCase, inputs: e.target.value })}
                />
              </Field>
              <Field label="Expected (empty = not calculable)">
                <input
                  className={inputCls}
                  value={testCase.expected}
                  onChange={(e) => setTestCase({ ...testCase, expected: e.target.value })}
                />
              </Field>
              <Field label="Tolerance">
                <input
                  className={inputCls}
                  value={testCase.tolerance}
                  onChange={(e) => setTestCase({ ...testCase, tolerance: e.target.value })}
                />
              </Field>
              <div className="flex items-end">
                <Button type="submit" variant="outline">
                  Add test case
                </Button>
              </div>
            </form>
          )}
          <ErrorLine error={add.error} />
        </div>
      )}
    </section>
  );
}

// --- LOINC ------------------------------------------------------------------------------------

export function LoincTab({ test, editable }: { test: LabTestDetail; editable: boolean }) {
  return (
    <div className="space-y-3">
      <LoincRow
        kind="test"
        id={test.id}
        label={`${test.name} (order code)`}
        code={test.loinc_code}
        status={test.loinc_status}
        hint={test.loinc_hint}
        editable={editable}
        testId={test.id}
      />
      {test.parameters
        .filter((item) => item.is_active)
        .map((parameter) => (
          <LoincRow
            key={parameter.id}
            kind="parameter"
            id={parameter.id}
            label={`${parameter.name} (${parameter.code})`}
            code={parameter.loinc_code}
            status={parameter.loinc_status}
            hint={parameter.loinc_hint}
            editable={editable}
            testId={test.id}
          />
        ))}
    </div>
  );
}

function LoincRow(props: {
  kind: "test" | "parameter";
  id: string;
  label: string;
  code: string | null;
  status: string;
  hint: Record<string, string> | null;
  editable: boolean;
  testId: string;
}) {
  const [picking, setPicking] = useState(false);
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-border p-2 text-sm">
      <span className="min-w-0 flex-1">
        {props.label}
        {props.hint && (
          <span className="block text-[11px] text-muted-foreground">
            Hint:{" "}
            {Object.entries(props.hint)
              .map(([k, v]) => `${k}=${v}`)
              .join(", ")}
          </span>
        )}
      </span>
      <span className="font-mono">{props.code ?? "—"}</span>
      <Badge
        tone={
          props.status === "mapped" || props.status === "manual"
            ? "success"
            : props.status === "ambiguous"
              ? "warning"
              : "muted"
        }
      >
        {props.status}
      </Badge>
      {props.editable && (
        <Button size="sm" variant="outline" onClick={() => setPicking(true)}>
          Pick
        </Button>
      )}
      {picking && (
        <LoincPicker
          kind={props.kind}
          id={props.id}
          testId={props.testId}
          onClose={() => setPicking(false)}
        />
      )}
    </div>
  );
}

export function SourceNote({ test }: { test: LabTestDetail }) {
  if (!test.source_note) return null;
  return (
    <div role="note" className="mb-4 rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm">
      <p className="font-semibold text-warning">{test.source_note}</p>
      <p className="text-xs text-muted-foreground">
        Seeded ranges, critical limits, formulas and rules are drafts until you review and approve
        them (see the seed review checklist).
      </p>
    </div>
  );
}

export function ValidationBox({
  test,
}: {
  test: { validation: { errors: string[]; warnings: string[] } };
}) {
  const { errors, warnings } = test.validation;
  if (!errors.length && !warnings.length) return null;
  return (
    <Panel title="Before approval" className="mb-4">
      <ul className="space-y-1 text-sm" aria-label="Validation">
        {errors.map((item) => (
          <li key={item} className="text-destructive">
            ✕ {item}
          </li>
        ))}
        {warnings.map((item) => (
          <li key={item} className="text-warning">
            ! {item}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
