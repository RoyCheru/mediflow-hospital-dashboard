import { createFileRoute } from "@tanstack/react-router";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, DetailRow, Field, PageHeader, Panel, inputCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { EscalationChainCard } from "@/components/lab/EscalationChainCard";
import { RoleGate } from "@/components/RoleGate";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  addCalibration,
  createLabUnit,
  getLabSettings,
  getReferenceData,
  getLoincStatus,
  labKeys,
  listCalibrations,
  setCalibrationActive,
  updateLabSettings,
} from "@/lib/api/lab";
import { useAuth } from "@/lib/auth";
import type { LabSettings } from "@/types/lab";
import {
  canEditEscalationSettings,
  canEditLabSettings,
  canEditSelfVerifySetting,
  canManageUnits,
} from "@/lib/labAccess";
import { formatDateTime } from "@/lib/format";
import { requireRole } from "@/lib/roleGuard";

export const Route = createFileRoute("/lab/settings")({
  // Lab settings: the lab manager edits; the admin views (LAB-1).
  beforeLoad: requireRole(["LAB_MANAGER", "ADMIN"]),
  head: () => ({ meta: [{ title: "Lab settings — MediFlow" }] }),
  component: SettingsPage,
});

function SettingsPage() {
  // The route guard covers client navigation; RoleGate also covers a direct load.
  return (
    <RoleGate roles={["LAB_MANAGER", "ADMIN"]}>
      <SettingsContent />
    </RoleGate>
  );
}

function SettingsContent() {
  const { user } = useAuth();
  const editable = canEditLabSettings(user?.role);
  const escalationEditable = canEditEscalationSettings(user?.role);
  return (
    <div>
      <PageHeader
        title="Lab settings"
        subtitle={
          editable
            ? "Lab policy and calibrations."
            : "Admins may change the verification policy and escalation settings; the rest is read-only."
        }
      />
      <div className="grid gap-6 xl:grid-cols-2">
        <PolicyCard editable={canEditSelfVerifySetting(user?.role)} escalationEditable={editable} />
        <EscalationChainCard editable={escalationEditable} />
        <LoincCard />
        <CalibrationsCard editable={editable} />
        <UnitsCard editable={canManageUnits(user?.role)} />
      </div>
    </div>
  );
}

function PolicyCard({
  editable,
  escalationEditable,
}: {
  editable: boolean;
  escalationEditable: boolean;
}) {
  const queryClient = useQueryClient();
  const settings = useQuery({ queryKey: labKeys.settings, queryFn: getLabSettings });
  const [minutes, setMinutes] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (value: Partial<LabSettings>) => updateLabSettings(value),
    onSuccess: (data) => {
      queryClient.setQueryData(labKeys.settings, data);
      toast.success("Lab settings saved");
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });
  return (
    <Panel title="Verification policy">
      {settings.isLoading ? (
        <LoadingRows rows={2} />
      ) : settings.error ? (
        <ErrorBlock error={settings.error} />
      ) : (
        <label className="flex items-start gap-3 text-sm">
          <input
            type="checkbox"
            className="mt-1"
            disabled={!editable || save.isPending}
            checked={settings.data?.require_separate_verifier ?? true}
            onChange={(event) => save.mutate({ require_separate_verifier: event.target.checked })}
            aria-label="Require a separate verifier"
          />
          <span>
            <span className="font-semibold">Require a separate verifier</span>
            <span className="mt-1 block text-xs text-muted-foreground">
              On (recommended): a result must be verified by a different user from the one who
              performed it. Turn off only in single-technician labs; then one technician may perform
              and verify, every such result is marked “self-verified” and each case is audit-logged
              (LAB-1). The lab manager or the admin may change this. LDL method:{" "}
              {settings.data?.ldl_method}.
            </span>
          </span>
        </label>
      )}
      {settings.data && (
        <form
          className="mt-4 flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (minutes !== null) save.mutate({ critical_escalation_minutes: Number(minutes) });
          }}
        >
          <Field label="Escalate unacknowledged critical results after (minutes)">
            <input
              className={inputCls}
              type="number"
              min={1}
              max={1440}
              disabled={!escalationEditable}
              aria-label="Critical escalation minutes"
              value={minutes ?? String(settings.data.critical_escalation_minutes)}
              onChange={(event) => setMinutes(event.target.value)}
            />
          </Field>
          {escalationEditable && (
            <Button type="submit" disabled={minutes === null || save.isPending}>
              Save
            </Button>
          )}
        </form>
      )}
    </Panel>
  );
}

function LoincCard() {
  const status = useQuery({ queryKey: labKeys.loincStatus, queryFn: getLoincStatus });
  const data = status.data;
  return (
    <Panel
      title="LOINC table"
      action={
        data && (
          <Badge tone={data.imported ? "success" : "muted"}>
            {data.imported ? "Imported" : "Not imported"}
          </Badge>
        )
      }
    >
      {data ? (
        <div className="space-y-2 text-sm">
          <div className="grid gap-2 sm:grid-cols-2">
            <DetailRow label="Version" value={data.version ?? "—"} />
            <DetailRow label="Terms" value={String(data.term_count)} />
            <DetailRow
              label="Imported"
              value={data.imported_at ? formatDateTime(data.imported_at) : "—"}
            />
            <DetailRow
              label="Excluded (third-party copyright)"
              value={String(data.excluded_copyright_rows ?? "—")}
            />
            <DetailRow label="Items pending" value={String(data.item_counts.pending ?? 0)} />
            <DetailRow label="Items ambiguous" value={String(data.item_counts.ambiguous ?? 0)} />
          </div>
          {!data.imported && (
            <p className="text-xs text-muted-foreground">
              Download the LOINC table from loinc.org (free account), then run
              <code className="mx-1">flask lab-import-loinc /path/to/Loinc.csv</code> and
              <code className="mx-1">flask lab-map-loinc</code>.
            </p>
          )}
          <p className="text-[11px] text-muted-foreground">{data.notice}</p>
        </div>
      ) : (
        <LoadingRows rows={2} />
      )}
    </Panel>
  );
}

function CalibrationsCard({ editable }: { editable: boolean }) {
  const queryClient = useQueryClient();
  const list = useQuery({ queryKey: labKeys.calibrations, queryFn: listCalibrations });
  const [form, setForm] = useState({
    analyzer: "",
    reagent: "",
    reagent_lot: "",
    isi: "",
    mean_normal_pt: "",
  });
  const [error, setError] = useState<string | null>(null);
  const refresh = () => void queryClient.invalidateQueries({ queryKey: labKeys.calibrations });
  const add = useMutation({
    mutationFn: () =>
      addCalibration({
        analyzer: form.analyzer,
        reagent: form.reagent || null,
        reagent_lot: form.reagent_lot,
        isi: Number(form.isi),
        mean_normal_pt: Number(form.mean_normal_pt),
      }),
    onSuccess: () => {
      toast.success("Calibration added");
      setForm({ analyzer: "", reagent: "", reagent_lot: "", isi: "", mean_normal_pt: "" });
      setError(null);
      refresh();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const toggle = useMutation({
    mutationFn: (item: { id: string; is_active: boolean }) =>
      setCalibrationActive(item.id, !item.is_active),
    onSuccess: refresh,
  });
  return (
    <Panel title="INR calibrations (per analyzer and reagent lot)">
      <p className="mb-2 text-xs text-muted-foreground">
        INR = (PT / mean normal PT) ^ ISI. No defaults are shipped: until an active calibration
        exists, INR shows "not calculable". The newest active calibration is used.
      </p>
      <ul className="space-y-1 text-sm" aria-label="Calibrations">
        {(list.data?.items ?? []).map((item) => (
          <li
            key={item.id}
            className="flex items-center gap-2 rounded-lg bg-secondary/50 px-2 py-1"
          >
            <span className="flex-1">
              {item.analyzer} · lot {item.reagent_lot} · ISI {item.isi} · MNPT {item.mean_normal_pt}{" "}
              s
            </span>
            <Badge tone={item.is_active ? "success" : "muted"}>
              {item.is_active ? "Active" : "Inactive"}
            </Badge>
            {editable && (
              <Button size="sm" variant="ghost" onClick={() => toggle.mutate(item)}>
                {item.is_active ? "Deactivate" : "Activate"}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {editable && (
        <form
          aria-label="Add calibration"
          className="mt-3 grid gap-2 sm:grid-cols-3"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Field label="Analyzer">
            <input
              className={inputCls}
              value={form.analyzer}
              onChange={(e) => setForm({ ...form, analyzer: e.target.value })}
            />
          </Field>
          <Field label="Reagent">
            <input
              className={inputCls}
              value={form.reagent}
              onChange={(e) => setForm({ ...form, reagent: e.target.value })}
            />
          </Field>
          <Field label="Reagent lot">
            <input
              className={inputCls}
              value={form.reagent_lot}
              onChange={(e) => setForm({ ...form, reagent_lot: e.target.value })}
            />
          </Field>
          <Field label="ISI">
            <input
              className={inputCls}
              value={form.isi}
              onChange={(e) => setForm({ ...form, isi: e.target.value })}
            />
          </Field>
          <Field label="Mean normal PT (s)">
            <input
              className={inputCls}
              value={form.mean_normal_pt}
              onChange={(e) => setForm({ ...form, mean_normal_pt: e.target.value })}
            />
          </Field>
          <div className="flex items-end">
            <Button type="submit" disabled={add.isPending}>
              Add
            </Button>
          </div>
        </form>
      )}
      {error && <p className="mt-2 text-sm text-destructive">{error}</p>}
    </Panel>
  );
}

/** UAT SETUP-1.3: parameter units come from this list; new ones are checked for look-alikes. */
function UnitsCard({ editable }: { editable: boolean }) {
  const queryClient = useQueryClient();
  const reference = useQuery({ queryKey: labKeys.reference, queryFn: getReferenceData });
  const [form, setForm] = useState({ code: "", ucum: "" });
  const [error, setError] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => createLabUnit({ code: form.code.trim(), ucum: form.ucum.trim() || null }),
    onSuccess: (unit) => {
      toast.success(`Unit ${unit.code} added`);
      setForm({ code: "", ucum: "" });
      setError(null);
      void queryClient.invalidateQueries({ queryKey: labKeys.reference });
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const units = reference.data?.units ?? [];
  return (
    <Panel title="Units">
      <p className="mb-2 text-xs text-muted-foreground">
        Parameters use only these units. A new unit is refused when it uses look-alike characters
        (the digit 1 for l, zero for O) or matches an existing unit.
      </p>
      {reference.isLoading ? (
        <LoadingRows rows={2} />
      ) : (
        <ul className="flex flex-wrap gap-1" aria-label="Managed units">
          {units.map((unit) => (
            <li key={unit.code}>
              <Badge tone="muted">{unit.code}</Badge>
            </li>
          ))}
        </ul>
      )}
      {editable && (
        <form
          className="mt-3 grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
          onSubmit={(event) => {
            event.preventDefault();
            add.mutate();
          }}
        >
          <Field label="Unit">
            <input
              className={inputCls}
              value={form.code}
              onChange={(e) => setForm({ ...form, code: e.target.value })}
            />
          </Field>
          <Field label="UCUM code (optional)">
            <input
              className={inputCls}
              value={form.ucum}
              onChange={(e) => setForm({ ...form, ucum: e.target.value })}
            />
          </Field>
          <Button type="submit" disabled={!form.code.trim() || add.isPending}>
            Add unit
          </Button>
          {error && <p className="text-xs text-destructive sm:col-span-3">{error}</p>}
        </form>
      )}
    </Panel>
  );
}
