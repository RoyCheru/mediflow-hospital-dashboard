import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, Field, Panel, inputCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { getEscalationSettings, labKeys, updateEscalationSettings } from "@/lib/api/lab";
import type { EscalationChannel, EscalationSettings } from "@/types/lab";

type LevelDraft = {
  recipient_rule: string;
  timeout_minutes: string;
  channels: EscalationChannel[];
};

type Draft = {
  levels: LevelDraft[];
  require_action_note: boolean;
  repeat_interval_minutes: string;
  unreviewed_overdue_minutes: string;
};

const RULE_OPTIONS = [
  "ordering_doctor",
  "covering_doctor",
  "department_head",
  "role:admin",
  "role:doctor",
];

const CHANNELS: { value: EscalationChannel; label: string }[] = [
  { value: "in_app", label: "In-app" },
  { value: "whatsapp", label: "WhatsApp" },
  { value: "sms", label: "SMS" },
];

function toDraft(settings: EscalationSettings): Draft {
  return {
    levels: settings.levels.map((level) => ({
      recipient_rule: level.recipient_rule,
      timeout_minutes: level.timeout_minutes == null ? "" : String(level.timeout_minutes),
      channels: [...level.channels],
    })),
    require_action_note: settings.require_action_note,
    repeat_interval_minutes:
      settings.repeat_interval_minutes == null ? "" : String(settings.repeat_interval_minutes),
    unreviewed_overdue_minutes:
      settings.unreviewed_overdue_minutes == null
        ? ""
        : String(settings.unreviewed_overdue_minutes),
  };
}

function parsePositiveOrNull(value: string, label: string): number | null {
  const trimmed = value.trim();
  if (!trimmed) return null;
  const number = Number(trimmed);
  if (!Number.isInteger(number) || number <= 0) {
    throw new Error(`${label} must be a positive whole number of minutes or empty`);
  }
  return number;
}

/** Configurable critical-result escalation chain, repeat interval and review threshold. */
export function EscalationChainCard({ editable }: { editable: boolean }) {
  const settings = useQuery({
    queryKey: labKeys.escalationSettings,
    queryFn: getEscalationSettings,
  });
  return (
    <Panel
      title="Critical-result escalation chain"
      className="xl:col-span-2"
      action={
        settings.data?.is_default ? (
          <Badge tone="info">Default chain</Badge>
        ) : (
          <Badge tone="success">Custom chain</Badge>
        )
      }
    >
      {settings.isLoading ? (
        <LoadingRows rows={3} />
      ) : settings.error ? (
        <ErrorBlock error={settings.error} onRetry={() => void settings.refetch()} />
      ) : settings.data ? (
        <ChainForm
          key={JSON.stringify(settings.data)}
          initial={settings.data}
          editable={editable}
        />
      ) : null}
    </Panel>
  );
}

function ChainForm({ initial, editable }: { initial: EscalationSettings; editable: boolean }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState<Draft>(() => toDraft(initial));
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      updateEscalationSettings({
        levels: draft.levels.map((level, index) => {
          if (!level.recipient_rule.trim()) throw new Error("Every level needs a recipient rule");
          if (level.channels.length === 0) throw new Error("Choose at least one channel per level");
          return {
            level: index + 1,
            recipient_rule: level.recipient_rule.trim(),
            timeout_minutes: parsePositiveOrNull(
              level.timeout_minutes,
              `Level ${index + 1} timeout`,
            ),
            channels: level.channels,
          };
        }),
        require_action_note: draft.require_action_note,
        repeat_interval_minutes: parsePositiveOrNull(
          draft.repeat_interval_minutes,
          "Repeat interval",
        ),
        unreviewed_overdue_minutes: parsePositiveOrNull(
          draft.unreviewed_overdue_minutes,
          "Unreviewed overdue threshold",
        ),
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(labKeys.escalationSettings, data);
      toast.success("Escalation chain saved");
      setError(null);
    },
    onError: (failure: unknown) => {
      const message = errorMessage(failure);
      setError(message);
      toast.error(message);
    },
  });
  const updateLevel = (index: number, patch: Partial<LevelDraft>) => {
    setDraft((current) => ({
      ...current,
      levels: current.levels.map((level, itemIndex) =>
        itemIndex === index ? { ...level, ...patch } : level,
      ),
    }));
  };
  const toggleChannel = (index: number, channel: EscalationChannel) => {
    setDraft((current) => ({
      ...current,
      levels: current.levels.map((level, itemIndex) => {
        if (itemIndex !== index) return level;
        return {
          ...level,
          channels: level.channels.includes(channel)
            ? level.channels.filter((value) => value !== channel)
            : [...level.channels, channel],
        };
      }),
    }));
  };
  return (
    <form
      className="space-y-4"
      aria-label="Escalation chain settings"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate();
      }}
    >
      <datalist id="escalation-recipient-rules">
        {RULE_OPTIONS.map((rule) => (
          <option key={rule} value={rule} />
        ))}
      </datalist>
      <p className="text-xs text-muted-foreground">
        Levels run in order. A level with an empty timeout waits until the previous timeout or
        delivery failure escalates it; the ordering doctor&apos;s covering delegates are notified
        too when their delegation is active. If no level reaches anyone, the lab manager is notified
        and repeats follow the interval below.
      </p>
      {initial.warning && (
        <p role="status" className="rounded-lg bg-warning/10 p-2 text-sm text-warning">
          {initial.warning}
        </p>
      )}
      <div className="space-y-2">
        {draft.levels.map((level, index) => (
          <fieldset
            key={index}
            className="rounded-xl border border-border bg-secondary/30 p-3"
            aria-label={`Escalation level ${index + 1}`}
          >
            <div className="flex flex-wrap items-end gap-2">
              <div className="w-16 shrink-0">
                <Field label="Level">
                  <input className={inputCls} value={index + 1} disabled readOnly />
                </Field>
              </div>
              <div className="min-w-[200px] flex-1">
                <Field label="Recipient rule">
                  <input
                    className={inputCls}
                    list="escalation-recipient-rules"
                    disabled={!editable}
                    value={level.recipient_rule}
                    onChange={(event) => updateLevel(index, { recipient_rule: event.target.value })}
                    aria-label={`Level ${index + 1} recipient rule`}
                  />
                </Field>
              </div>
              <div className="w-40">
                <Field label="Timeout (minutes, optional)">
                  <input
                    className={inputCls}
                    type="number"
                    min={1}
                    disabled={!editable}
                    value={level.timeout_minutes}
                    onChange={(event) =>
                      updateLevel(index, { timeout_minutes: event.target.value })
                    }
                    aria-label={`Level ${index + 1} timeout minutes`}
                  />
                </Field>
              </div>
              {editable && draft.levels.length > 1 && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() =>
                    setDraft((current) => ({
                      ...current,
                      levels: current.levels.filter((_, itemIndex) => itemIndex !== index),
                    }))
                  }
                >
                  Remove
                </Button>
              )}
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-3 text-sm">
              <span className="text-xs font-medium text-muted-foreground">Channels</span>
              {CHANNELS.map((channel) => (
                <label key={channel.value} className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    disabled={!editable}
                    checked={level.channels.includes(channel.value)}
                    onChange={() => toggleChannel(index, channel.value)}
                    aria-label={`Level ${index + 1} ${channel.label}`}
                  />
                  {channel.label}
                </label>
              ))}
            </div>
            <p className="mt-2 text-[11px] text-muted-foreground">
              Recipient rules: ordering_doctor, covering_doctor, department_head, role:admin,
              role:doctor or user:&lt;id&gt;.
            </p>
          </fieldset>
        ))}
      </div>
      {editable && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          onClick={() =>
            setDraft((current) => ({
              ...current,
              levels: [
                ...current.levels,
                { recipient_rule: "role:admin", timeout_minutes: "", channels: ["in_app"] },
              ],
            }))
          }
        >
          Add level
        </Button>
      )}
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Repeat lab-manager alert after (minutes, optional)">
          <input
            className={inputCls}
            type="number"
            min={1}
            disabled={!editable}
            value={draft.repeat_interval_minutes}
            onChange={(event) =>
              setDraft((current) => ({
                ...current,
                repeat_interval_minutes: event.target.value,
              }))
            }
            aria-label="Repeat interval minutes"
          />
        </Field>
        <Field label="Unreviewed results overdue after (minutes, optional)">
          <input
            className={inputCls}
            type="number"
            min={1}
            disabled={!editable}
            value={draft.unreviewed_overdue_minutes}
            onChange={(event) =>
              setDraft((current) => ({
                ...current,
                unreviewed_overdue_minutes: event.target.value,
              }))
            }
            aria-label="Unreviewed overdue minutes"
          />
        </Field>
        <label className="flex items-start gap-2 self-end text-sm">
          <input
            type="checkbox"
            className="mt-1"
            disabled={!editable}
            checked={draft.require_action_note}
            onChange={(event) =>
              setDraft((current) => ({
                ...current,
                require_action_note: event.target.checked,
              }))
            }
          />
          <span>
            <span className="font-medium">Require an action note</span>
            <span className="block text-xs text-muted-foreground">
              Anyone acknowledging or closing a critical alert must record the action taken.
            </span>
          </span>
        </label>
      </div>
      <p className="text-xs text-muted-foreground">
        Legacy default timeout for the ordering-doctor level: {initial.critical_escalation_minutes}{" "}
        minutes (editable above in Verification policy).
      </p>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {error}
        </p>
      )}
      {editable && (
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving…" : "Save escalation settings"}
        </Button>
      )}
    </form>
  );
}
