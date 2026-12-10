import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, DetailRow, Field, Modal, Panel, inputCls, textareaCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { ReasonDialog } from "@/components/lab/LabOrdersPanel";
import { LabStatusBadge, PriorityBadge } from "@/components/lab/orderUi";
import { ApiError, errorMessage } from "@/lib/api/client";
import {
  downloadResultAttachment,
  getAmendmentWorksheet,
  getWorksheet,
  labKeys,
  recordAmendmentCommunication,
  recordCommunication,
  returnToTechnician,
  saveAmendment,
  saveResults,
  submitAmendment,
  submitResults,
  uploadResultAttachment,
  verifyAmendment,
  verifyItem,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import { FLAG_LABEL, isCritical, provisionalFlag } from "@/lib/labFlags";
import { canVerifyResults } from "@/lib/labAccess";
import { formatDateTime, titleize } from "@/lib/format";
import { cn } from "@/lib/utils";
import type {
  CriticalCommunication,
  ResultEntry,
  ResultFlag,
  Worksheet,
  WorksheetRow,
} from "@/types/lab";

/**
 * LAB-10 to LAB-13: the result entry workspace and the verification view of one
 * test. Keyboard first: Tab moves between cells, Enter saves the cell and moves
 * to the next value. Every change autosaves as a draft; the server computes the
 * flags, ranges, calculated fields and interpretation from the item's pinned
 * catalog version and enforces every safeguard.
 */
export function ResultWorkspace({
  itemId,
  amendmentId,
}: {
  itemId?: string;
  amendmentId?: string;
}) {
  const queryClient = useQueryClient();
  const key = amendmentId
    ? labKeys.amendmentWorksheet(amendmentId)
    : labKeys.worksheet(itemId as string);
  const sheet = useQuery({
    queryKey: key,
    queryFn: () =>
      amendmentId ? getAmendmentWorksheet(amendmentId) : getWorksheet(itemId as string),
  });
  const setSheet = (data: Worksheet) => {
    queryClient.setQueryData(key, data);
    void queryClient.invalidateQueries({ queryKey: labKeys.worklist });
  };
  if (sheet.isLoading) return <LoadingRows rows={6} />;
  if (sheet.error || !sheet.data)
    return <ErrorBlock error={sheet.error} onRetry={() => void sheet.refetch()} />;
  return <Loaded sheet={sheet.data} onChange={setSheet} amendmentId={amendmentId} />;
}

function Loaded({
  sheet,
  onChange,
  amendmentId,
}: {
  sheet: Worksheet;
  onChange: (data: Worksheet) => void;
  amendmentId: string | undefined;
}) {
  const { user } = useAuth();
  const [implausible, setImplausible] = useState<{ entry: ResultEntry; message: string } | null>(
    null,
  );
  const [notPerformed, setNotPerformed] = useState<WorksheetRow | null>(null);
  const [returning, setReturning] = useState(false);
  const inputs = useRef<(HTMLInputElement | null)[]>([]);
  const editable = sheet.can_enter;

  const save = useMutation({
    mutationFn: (body: Parameters<typeof saveResults>[1]) =>
      amendmentId ? saveAmendment(amendmentId, body) : saveResults(sheet.item.id, body),
    onSuccess: onChange,
    onError: (failure: unknown, body) => {
      if (failure instanceof ApiError && failure.code === "LAB_IMPLAUSIBLE" && body.results?.[0]) {
        setImplausible({ entry: body.results[0], message: failure.message });
        return;
      }
      toast.error(errorMessage(failure));
    },
  });
  const submit = useMutation({
    mutationFn: () => (amendmentId ? submitAmendment(amendmentId) : submitResults(sheet.item.id)),
    onSuccess: (data) => {
      toast.success("Submitted for verification; entry is now locked");
      onChange(data);
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const verify = useMutation({
    mutationFn: () => (amendmentId ? verifyAmendment(amendmentId) : verifyItem(sheet.item.id)),
    onSuccess: (data) => {
      toast.success("Verified and released to the ordering doctor");
      onChange(data);
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });

  const saveEntry = (entry: ResultEntry) => save.mutate({ results: [entry] });
  const focusNext = (index: number) => {
    const next = inputs.current.slice(index + 1).find(Boolean);
    next?.focus();
  };
  const valueRows = sheet.rows.filter((row) => row.result_type !== "calculated");
  // B-6: a calculated result awaiting an input (for example an unknown patient
  // sex) blocks submission on the server; say why here.
  // Round 2: the same for a range waiting for the pregnancy status.
  const awaiting = sheet.rows
    .filter((row) => !row.not_performed_reason)
    .map((row) => ({
      name: row.name,
      missing: [
        ...(row.result_type === "calculated" && row.calculation?.status === "awaiting_inputs"
          ? (row.calculation.missing ?? ["inputs"])
          : []),
        ...(row.range_status === "awaiting_inputs" ? (row.range_missing ?? ["inputs"]) : []),
      ],
    }))
    .filter((row) => row.missing.length > 0);
  const flags = sheet.flags;

  return (
    <div className="space-y-4">
      <Panel>
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold">{sheet.item.name}</h2>
          <LabStatusBadge
            status={
              sheet.amendment
                ? sheet.amendment.status === "verified"
                  ? "amended"
                  : "verified"
                : sheet.item.status
            }
          />
          <PriorityBadge priority={sheet.order.priority} />
          {sheet.item.is_sensitive && <Badge tone="warning">Sensitive</Badge>}
          {sheet.amendment && (
            <Badge tone={sheet.amendment.status === "verified" ? "success" : "warning"}>
              {`Amendment v${sheet.amendment.to_version} · ${titleize(sheet.amendment.status)}`}
            </Badge>
          )}
          {sheet.item.self_verified && <Badge tone="warning">Self-verified</Badge>}
          <span className="ml-auto text-xs text-muted-foreground">
            Catalog v{sheet.item.version_number} · Order {sheet.order.reference}
          </span>
        </div>
        <div className="mt-3 grid gap-2 sm:grid-cols-4">
          <DetailRow
            label="Patient"
            value={`${sheet.patient.name} · ${sheet.patient.patient_number ?? "—"}`}
          />
          <DetailRow
            label="Sex and age"
            value={`${sheet.patient.sex} · ${
              sheet.patient.age_years == null ? "age unknown" : `${sheet.patient.age_years} y`
            }${
              sheet.patient.pregnancy_status && sheet.patient.pregnancy_status !== "not_applicable"
                ? ` · pregnancy: ${sheet.patient.pregnancy_status}`
                : ""
            }`}
          />
          <DetailRow
            label="Specimen"
            value={
              sheet.specimen
                ? `${sheet.specimen.accession_id ?? "—"} · ${sheet.specimen.specimen_type}`
                : "—"
            }
          />
          <DetailRow label="Ordered by" value={sheet.order.ordering_doctor ?? "—"} />
        </div>
        {sheet.order.clinical_notes && (
          <p className="mt-2 text-sm">
            <span className="font-semibold">Clinical notes:</span> {sheet.order.clinical_notes}
          </p>
        )}
        {sheet.item.return_reason && sheet.item.status === "in_processing" && (
          <p role="alert" className="mt-3 rounded-lg bg-warning/10 p-2 text-sm text-warning">
            Returned by {sheet.item.returned_by} ({formatDateTime(sheet.item.returned_at)}):{" "}
            {sheet.item.return_reason}
          </p>
        )}
        <FlagSummary flags={flags} />
      </Panel>

      <Panel title="Results">
        <div className="overflow-x-auto">
          <table className="w-full text-sm" aria-label="Result entry">
            <thead>
              <tr className="text-left text-xs text-muted-foreground">
                <th className="p-2">Parameter</th>
                <th className="p-2">Value</th>
                <th className="p-2">Unit</th>
                <th className="p-2">Flag</th>
                <th className="p-2">Reference range</th>
                <th className="p-2">Checks</th>
              </tr>
            </thead>
            <tbody>
              {sheet.rows.map((row) => {
                const index = valueRows.indexOf(row);
                return (
                  <ResultRow
                    key={row.code}
                    row={row}
                    editable={editable}
                    inputRef={(element) => {
                      if (index >= 0) inputs.current[index] = element;
                    }}
                    onSave={saveEntry}
                    onNext={() => focusNext(index)}
                    onNotPerformed={() => setNotPerformed(row)}
                  />
                );
              })}
            </tbody>
          </table>
        </div>
        {sheet.differential && <DifferentialTotal state={sheet.differential} />}
        {save.isPending && <p className="mt-2 text-xs text-muted-foreground">Saving…</p>}
      </Panel>

      <Panel title="Interpretation and comments">
        <ItemNotes sheet={sheet} editable={editable} onSave={(body) => save.mutate(body)} />
      </Panel>

      <AttachmentsPanel sheet={sheet} />

      {(flags.critical || sheet.communications.length > 0) && (
        <CriticalPanel sheet={sheet} onRecorded={onChange} amendmentId={amendmentId} />
      )}

      <Panel>
        {editable && awaiting.length > 0 && (
          <p className="mb-3 text-sm text-warning" role="status">
            Cannot submit yet:{" "}
            {awaiting
              .map((row) => `${row.name} is awaiting ${[...new Set(row.missing)].join(", ")}`)
              .join("; ")}
            . Correct the patient record (the ordering doctor sets the pregnancy status) or the
            missing value, or mark it not performed.
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {editable && (
            <Button disabled={submit.isPending} onClick={() => submit.mutate()}>
              Submit for verification
            </Button>
          )}
          {(sheet.amendment
            ? sheet.amendment.status === "submitted"
            : sheet.item.status === "results_entered") &&
            canVerifyResults(user?.role) && (
              <>
                <Button
                  disabled={!sheet.can_verify || sheet.communication_required || verify.isPending}
                  onClick={() => verify.mutate()}
                >
                  {sheet.amendment ? "Verify amendment and issue report" : "Verify and release"}
                </Button>
                {!sheet.amendment && (
                  <Button variant="outline" onClick={() => setReturning(true)}>
                    Return to technician
                  </Button>
                )}
              </>
            )}
          <VerifyHint sheet={sheet} />
        </div>
        {!sheet.amendment && sheet.item.status === "verified" && (
          <p className="mt-2 text-sm text-muted-foreground">
            Released {formatDateTime(sheet.item.released_at)} · verified by {sheet.item.verified_by}
            {sheet.item.self_verified ? " (self-verified, audit-logged)" : ""}. Released results are
            locked. Use Amend in Completed and Reports to create a new version.
          </p>
        )}
      </Panel>

      {implausible && (
        <ImplausibleDialog
          message={implausible.message}
          onClose={() => setImplausible(null)}
          onConfirm={(reason) => {
            saveEntry({ ...implausible.entry, plausibility_reason: reason });
            setImplausible(null);
          }}
        />
      )}
      {notPerformed && (
        <ReasonDialog
          title={`${notPerformed.name}: not performed`}
          label="Reason"
          help="Required parameters need a value or a reason they were not performed."
          minimum={5}
          confirm="Save"
          run={(reason) =>
            (amendmentId
              ? saveAmendment(amendmentId, {
                  results: [{ code: notPerformed.code, not_performed_reason: reason }],
                })
              : saveResults(sheet.item.id, {
                  results: [{ code: notPerformed.code, not_performed_reason: reason }],
                })
            ).then(onChange)
          }
          onClose={() => setNotPerformed(null)}
          onDone={() => setNotPerformed(null)}
        />
      )}
      {!amendmentId && returning && (
        <ReasonDialog
          title={`Return ${sheet.item.name} to the technician`}
          label="Reason"
          help="Entry reopens and the technician is notified. Audit-logged."
          minimum={5}
          confirm="Return"
          run={(reason) => returnToTechnician(sheet.item.id, reason).then(onChange)}
          onClose={() => setReturning(false)}
          onDone={() => setReturning(false)}
        />
      )}
    </div>
  );
}

function VerifyHint({ sheet }: { sheet: Worksheet }) {
  if (sheet.amendment) {
    if (sheet.amendment.status !== "submitted") return null;
    return (
      <p className="rounded-lg bg-warning/10 p-2 text-xs text-warning">
        This amendment must be verified by a different senior lab technologist from the one who
        entered it.
      </p>
    );
  }
  if (sheet.item.status !== "results_entered") return null;
  const notes: string[] = [];
  if (sheet.separation.you_performed && sheet.separation.require_separate_verifier)
    notes.push("You entered these results: a different senior technologist must verify them.");
  if (sheet.separation.you_performed && !sheet.separation.require_separate_verifier)
    notes.push("Self-verification is allowed by the lab setting; it will be marked and logged.");
  if (sheet.communication_required)
    notes.push("Critical result: record who was told before release.");
  if (notes.length === 0) return null;
  return <p className="text-xs text-muted-foreground">{notes.join(" ")}</p>;
}

function FlagSummary({ flags }: { flags: Worksheet["flags"] }) {
  const items: [boolean, string, "danger" | "warning" | "info"][] = [
    [flags.critical, "Critical value", "danger"],
    [flags.delta, "Delta check failed", "warning"],
    [flags.plausibility, "Plausibility overridden", "warning"],
    [flags.resubmitted, "Returned and resubmitted", "info"],
  ];
  const shown = items.filter(([on]) => on);
  if (shown.length === 0) return null;
  return (
    <div className="mt-3 flex flex-wrap gap-2" aria-label="Flags for the verifier">
      {shown.map(([, label, tone]) => (
        <Badge key={label} tone={tone}>
          {label}
        </Badge>
      ))}
    </div>
  );
}

export function FlagBadge({ flag }: { flag: ResultFlag }) {
  if (flag === "none") return <span className="text-muted-foreground">—</span>;
  const tone = isCritical(flag) ? "danger" : flag === "normal" ? "success" : "warning";
  return <Badge tone={tone}>{FLAG_LABEL[flag]}</Badge>;
}

function rangeText(row: Pick<WorksheetRow, "range" | "range_status" | "range_missing">) {
  if (row.range_status === "awaiting_inputs")
    return `Awaiting ${row.range_missing?.join(", ") || "inputs"}`;
  if (!row.range) return row.range_status === "ambiguous" ? "Ambiguous range" : "No approved range";
  const critical = [
    row.range.critical_low != null ? `crit ≤ ${row.range.critical_low}` : null,
    row.range.critical_high != null ? `crit ≥ ${row.range.critical_high}` : null,
  ].filter(Boolean);
  const pregnant = row.range.condition === "pregnant" ? " · pregnant" : "";
  return `${row.range.text ?? "—"}${pregnant}${critical.length ? ` (${critical.join(", ")})` : ""}`;
}

function ResultRow({
  row,
  editable,
  inputRef,
  onSave,
  onNext,
  onNotPerformed,
}: {
  row: WorksheetRow;
  editable: boolean;
  inputRef: (element: HTMLInputElement | null) => void;
  onSave: (entry: ResultEntry) => void;
  onNext: () => void;
  onNotPerformed: () => void;
}) {
  const saved = row.entered_unit ? String(row.entered_value ?? "") : String(row.value ?? "");
  const [draft, setDraft] = useState(saved);
  const [unit, setUnit] = useState(row.entered_unit ?? row.unit ?? "");
  const [interpretation, setInterpretation] = useState(row.interpretation_text ?? "");
  useEffect(() => setDraft(saved), [saved]);
  const numeric = row.result_type === "numeric";
  const changed =
    draft.trim() !== saved || (numeric && unit !== (row.entered_unit ?? row.unit ?? ""));
  const commit = () => {
    if (!changed) return;
    const value = draft.trim() === "" ? null : numeric ? Number(draft) : draft.trim();
    onSave({ code: row.code, value, ...(numeric && unit && unit !== row.unit ? { unit } : {}) });
  };
  // LAB-10: the flag while typing, from the range shown (the save returns the server's).
  const typed = numeric && draft.trim() !== "" && !Number.isNaN(Number(draft));
  const live: ResultFlag =
    typed && changed && unit === (row.unit ?? "")
      ? provisionalFlag(Number(draft), row.range)
      : row.flag;
  const critical = isCritical(live);

  return (
    <tr className={cn("border-t border-border align-top", critical && "bg-destructive/5")}>
      <td className="p-2">
        <span className="font-medium">{row.name}</span>
        {row.visibility === "hidden" && (
          <span className="block text-[11px] text-muted-foreground">not printed</span>
        )}
      </td>
      <td className="p-2">
        {row.result_type === "calculated" ? (
          <div aria-label={`${row.name} value`}>
            {row.not_performed_reason ? (
              <span className="text-xs text-muted-foreground">
                Not performed: {row.not_performed_reason}
              </span>
            ) : (
              (row.display_value ?? (
                <span
                  className={cn(
                    "text-xs",
                    row.calculation?.status === "awaiting_inputs"
                      ? "font-medium text-warning"
                      : "text-muted-foreground",
                  )}
                >
                  {row.calculation?.reason ?? "Awaiting inputs"}
                </span>
              ))
            )}
            {row.formula && (
              <span className="block text-[11px] text-muted-foreground">
                Calculated · formula v{row.formula.version}
                {row.calculation?.lot ? ` · lot ${row.calculation.lot.reagent_lot}` : ""}
              </span>
            )}
            {editable &&
              !row.not_performed_reason &&
              row.calculation?.status === "awaiting_inputs" && (
                <button
                  type="button"
                  className="mt-1 block text-[11px] text-muted-foreground underline"
                  onClick={onNotPerformed}
                >
                  Not performed…
                </button>
              )}
            {editable && row.not_performed_reason && (
              <button
                type="button"
                className="mt-1 block text-[11px] text-muted-foreground underline"
                onClick={() => onSave({ code: row.code, value: null })}
              >
                Calculate it instead
              </button>
            )}
          </div>
        ) : row.not_performed_reason ? (
          <span className="text-xs text-muted-foreground">
            Not performed: {row.not_performed_reason}
          </span>
        ) : (row.result_type === "coded" || row.result_type === "semi_quantitative") &&
          row.value_set ? (
          <div className="flex flex-wrap gap-1" role="group" aria-label={`${row.name} value`}>
            {row.value_set.map((option) => (
              <button
                key={option.value}
                type="button"
                disabled={!editable}
                aria-pressed={row.value === option.value}
                onClick={() => onSave({ code: row.code, value: option.value })}
                className={cn(
                  "rounded-lg border px-2 py-1 text-xs font-semibold",
                  row.value === option.value
                    ? "border-primary bg-primary text-primary-foreground"
                    : "border-border hover:bg-accent",
                )}
              >
                {option.value}
              </button>
            ))}
          </div>
        ) : (
          <input
            ref={inputRef}
            className={cn(inputCls, "w-28")}
            aria-label={`${row.name} value`}
            inputMode={numeric ? "decimal" : "text"}
            value={draft}
            disabled={!editable}
            placeholder={row.result_type === "titre" ? "1:160" : undefined}
            onChange={(event) => setDraft(event.target.value)}
            onBlur={commit}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                commit();
                onNext();
              }
            }}
          />
        )}
        {editable && row.required && !row.not_performed_reason && (
          <button
            type="button"
            className="mt-1 block text-[11px] text-muted-foreground underline"
            onClick={onNotPerformed}
          >
            Not performed…
          </button>
        )}
        {editable && row.not_performed_reason && (
          <button
            type="button"
            className="mt-1 block text-[11px] text-muted-foreground underline"
            onClick={() => onSave({ code: row.code, value: null })}
          >
            Enter a value instead
          </button>
        )}
      </td>
      <td className="p-2">
        {numeric && row.alternate_units.length > 0 && editable ? (
          <select
            className={cn(inputCls, "w-28")}
            aria-label={`${row.name} unit`}
            value={unit}
            onChange={(event) => setUnit(event.target.value)}
          >
            <option value={row.unit ?? ""}>{row.unit}</option>
            {row.alternate_units.map((option) => (
              <option key={option.unit} value={option.unit}>
                {option.unit}
              </option>
            ))}
          </select>
        ) : (
          (row.unit ?? "")
        )}
        {row.entered_unit && (
          <span className="block text-[11px] text-muted-foreground">
            = {row.display_value} {row.unit} (entered in {row.entered_unit})
          </span>
        )}
      </td>
      <td className="p-2" aria-label={`${row.name} flag`}>
        <FlagBadge flag={live} />
      </td>
      <td className="p-2 text-xs">{rangeText(row)}</td>
      <td className="p-2 text-xs">
        <Checks row={row} editable={editable} onSave={onSave} />
        {row.interpretation_system && (
          <span className="block text-muted-foreground">System: {row.interpretation_system}</span>
        )}
        {editable && row.result_id && (
          <input
            className={cn(inputCls, "mt-1 h-8 text-xs")}
            aria-label={`${row.name} interpretation`}
            placeholder="Interpretation (edit)"
            value={interpretation}
            onChange={(event) => setInterpretation(event.target.value)}
            onBlur={() => {
              if (interpretation !== (row.interpretation_text ?? ""))
                onSave({ code: row.code, interpretation_text: interpretation || null });
            }}
          />
        )}
        {!editable && row.interpretation_text && (
          <span className="block">{row.interpretation_text}</span>
        )}
      </td>
    </tr>
  );
}

function Checks({
  row,
  editable,
  onSave,
}: {
  row: WorksheetRow;
  editable: boolean;
  onSave: (entry: ResultEntry) => void;
}) {
  return (
    <>
      {row.plausibility_override_reason && (
        <span className="block text-warning">
          Outside plausible limits, confirmed by {row.plausibility_override_by}: “
          {row.plausibility_override_reason}”
        </span>
      )}
      {row.delta_failed && row.delta_previous && (
        <span className="block text-warning" role="status">
          Delta check: previous {row.delta_previous.value} {row.delta_previous.unit ?? ""} on{" "}
          {formatDateTime(row.delta_previous.released_at)} (change {row.delta_previous.change}
          {row.delta_previous.mode === "percent" ? "%" : ""}, limit {row.delta_previous.limit}
          {row.delta_previous.mode === "percent" ? "%" : ""}).{" "}
          {row.delta_acknowledged_at ? (
            <>Acknowledged by {row.delta_acknowledged_by}.</>
          ) : editable ? (
            <button
              type="button"
              className="font-semibold underline"
              onClick={() => onSave({ code: row.code, acknowledge_delta: true })}
            >
              Acknowledge
            </button>
          ) : (
            "Not acknowledged."
          )}
        </span>
      )}
    </>
  );
}

function DifferentialTotal({ state }: { state: NonNullable<Worksheet["differential"]> }) {
  const tone = state.ok === false ? "text-destructive" : state.ok ? "text-success" : "";
  return (
    <p
      className={cn("mt-3 text-sm font-medium", tone)}
      aria-label="Differential total"
      role="status"
    >
      Differential total: {state.sum} of {state.expected} (± {state.tolerance})
      {!state.complete && " · incomplete"}
      {state.ok === false && " · must add up before submission"}
    </p>
  );
}

function ItemNotes({
  sheet,
  editable,
  onSave,
}: {
  sheet: Worksheet;
  editable: boolean;
  onSave: (body: {
    technician_comment?: string | null;
    interpretation_text?: string | null;
  }) => void;
}) {
  const [comment, setComment] = useState(sheet.item.technician_comment ?? "");
  const [interpretation, setInterpretation] = useState(
    sheet.item.interpretation_text ?? sheet.item.interpretation_system ?? "",
  );
  return (
    <div className="grid gap-3 md:grid-cols-2">
      <div>
        <Field label="Interpretation">
          <textarea
            className={textareaCls}
            rows={3}
            value={interpretation}
            disabled={!editable}
            aria-label="Interpretation"
            onChange={(event) => setInterpretation(event.target.value)}
            onBlur={() => {
              const current =
                sheet.item.interpretation_text ?? sheet.item.interpretation_system ?? "";
              if (interpretation !== current)
                onSave({ interpretation_text: interpretation || null });
            }}
          />
        </Field>
        <p className="mt-1 text-xs text-muted-foreground">
          System text: {sheet.item.interpretation_system ?? "none"}. Edits keep the system text in
          the audit log.
        </p>
      </div>
      <Field label="Technician comment">
        <textarea
          className={textareaCls}
          rows={3}
          value={comment}
          disabled={!editable}
          aria-label="Technician comment"
          onChange={(event) => setComment(event.target.value)}
          onBlur={() => {
            if (comment !== (sheet.item.technician_comment ?? ""))
              onSave({ technician_comment: comment || null });
          }}
        />
      </Field>
    </div>
  );
}

function AttachmentsPanel({ sheet }: { sheet: Worksheet }) {
  const queryClient = useQueryClient();
  const upload = useMutation({
    mutationFn: (file: File) => uploadResultAttachment(sheet.item.id, file),
    onSuccess: () => {
      toast.success("Attachment stored");
      void queryClient.invalidateQueries({ queryKey: labKeys.worksheet(sheet.item.id) });
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  const open = async (id: string, name: string) => {
    try {
      const blob = await downloadResultAttachment(id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = name;
      link.click();
      URL.revokeObjectURL(url);
    } catch (failure) {
      toast.error(errorMessage(failure));
    }
  };
  return (
    <Panel title="Attachments">
      {sheet.attachments.length === 0 ? (
        <p className="text-sm text-muted-foreground">No attachments.</p>
      ) : (
        <ul className="space-y-1 text-sm">
          {sheet.attachments.map((item) => (
            <li key={item.id} className="flex items-center gap-2">
              <button
                type="button"
                className="font-medium underline"
                onClick={() => void open(item.id, item.file_name)}
              >
                {item.file_name}
              </button>
              <span className="text-xs text-muted-foreground">
                {Math.ceil(item.byte_size / 1024)} KB · {item.uploaded_by} ·{" "}
                {formatDateTime(item.created_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
      {sheet.can_enter && (
        <label className="mt-3 block text-sm">
          <span className="mb-1 block text-xs font-semibold text-muted-foreground">
            Add a scanned slip or image (PDF, JPG or PNG, up to 10 MB)
          </span>
          <input
            type="file"
            accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
            aria-label="Upload attachment"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.mutate(file);
              event.target.value = "";
            }}
          />
        </label>
      )}
    </Panel>
  );
}

const METHODS: { value: CriticalCommunication["method"]; label: string }[] = [
  { value: "phone", label: "Phone" },
  { value: "in_person", label: "In person" },
  { value: "secure_message", label: "Secure message" },
];

function CriticalPanel({
  sheet,
  onRecorded,
  amendmentId,
}: {
  sheet: Worksheet;
  onRecorded: (data: Worksheet) => void;
  amendmentId: string | undefined;
}) {
  const [name, setName] = useState(sheet.order.ordering_doctor ?? "");
  const [role, setRole] = useState("Ordering doctor");
  const [method, setMethod] = useState<CriticalCommunication["method"]>("phone");
  const [readBack, setReadBack] = useState<"" | "yes" | "no">("");
  const record = useMutation({
    mutationFn: () =>
      (amendmentId ? recordAmendmentCommunication : recordCommunication)(sheet.item.id, {
        notified_name: name.trim(),
        notified_role: role.trim(),
        method,
        read_back_confirmed: readBack === "yes",
      }),
    onSuccess: async () => {
      toast.success("Communication recorded");
      onRecorded(
        amendmentId ? await getAmendmentWorksheet(amendmentId) : await getWorksheet(sheet.item.id),
      );
      setReadBack("");
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  return (
    <Panel title="Critical value communication">
      {sheet.communication_required && (
        <p role="alert" className="mb-3 text-sm font-medium text-destructive">
          Release is blocked until a communication record exists.
        </p>
      )}
      {sheet.communications.length > 0 && (
        <ul className="mb-3 space-y-1 text-sm" aria-label="Communication records">
          {sheet.communications.map((item) => (
            <li key={item.id}>
              {item.notified_name} ({item.notified_role}) by{" "}
              {METHODS.find((m) => m.value === item.method)?.label} at{" "}
              {formatDateTime(item.notified_at)} · read-back{" "}
              {item.read_back_confirmed ? "confirmed" : "not confirmed"} · recorded by{" "}
              {item.recorded_by}
            </li>
          ))}
        </ul>
      )}
      {sheet.can_communicate && (
        <form
          className="grid gap-2 sm:grid-cols-4"
          onSubmit={(event) => {
            event.preventDefault();
            record.mutate();
          }}
        >
          <Field label="Who was told">
            <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} />
          </Field>
          <Field label="Their role">
            <input className={inputCls} value={role} onChange={(e) => setRole(e.target.value)} />
          </Field>
          <Field label="How">
            <select
              className={inputCls}
              value={method}
              onChange={(e) => setMethod(e.target.value as CriticalCommunication["method"])}
            >
              {METHODS.map((item) => (
                <option key={item.value} value={item.value}>
                  {item.label}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Read-back confirmed">
            <select
              className={inputCls}
              value={readBack}
              onChange={(e) => setReadBack(e.target.value as "" | "yes" | "no")}
            >
              <option value="">Choose…</option>
              <option value="yes">Yes</option>
              <option value="no">No</option>
            </select>
          </Field>
          <div className="sm:col-span-4">
            <Button
              type="submit"
              disabled={
                record.isPending || name.trim().length < 2 || role.trim().length < 2 || !readBack
              }
            >
              Record communication
            </Button>
          </div>
        </form>
      )}
    </Panel>
  );
}

function ImplausibleDialog({
  message,
  onClose,
  onConfirm,
}: {
  message: string;
  onClose: () => void;
  onConfirm: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <Modal
      open
      onClose={onClose}
      title="Value outside plausible limits"
      subtitle={message}
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Re-enter
          </Button>
          <Button disabled={reason.trim().length < 5} onClick={() => onConfirm(reason.trim())}>
            Confirm with reason
          </Button>
        </>
      }
    >
      <Field label="Reason (audit-logged)">
        <textarea
          className={textareaCls}
          rows={2}
          aria-label="Plausibility reason"
          value={reason}
          onChange={(event) => setReason(event.target.value)}
        />
      </Field>
    </Modal>
  );
}
