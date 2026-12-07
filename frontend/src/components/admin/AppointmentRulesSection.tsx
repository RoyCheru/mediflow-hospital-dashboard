import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Field, Panel, inputCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import {
  appointmentRuleKeys,
  getAppointmentSettings,
  updateAppointmentSettings,
} from "@/lib/api/appointmentRules";
import { errorMessage } from "@/lib/api/client";

export const GRACE_MIN = 5;
export const GRACE_MAX = 240;

/** Admin Settings → Appointment rules (APT-12). The server is the authority. */
export function AppointmentRulesSection() {
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: appointmentRuleKeys.settings,
    queryFn: getAppointmentSettings,
    staleTime: 30_000,
  });
  const [enabled, setEnabled] = useState(true);
  const [grace, setGrace] = useState("30");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (settings.data) {
      setEnabled(settings.data.no_show_auto_enabled);
      setGrace(String(settings.data.no_show_grace_minutes));
    }
  }, [settings.data]);

  const save = useMutation({
    mutationFn: () =>
      updateAppointmentSettings({
        no_show_auto_enabled: enabled,
        no_show_grace_minutes: Number(grace),
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(appointmentRuleKeys.settings, data);
      toast.success("Appointment rules saved. They apply from the next run, within a minute.");
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });

  const submit = () => {
    const minutes = Number(grace);
    if (!Number.isInteger(minutes) || minutes < GRACE_MIN || minutes > GRACE_MAX) {
      setError(`Grace period must be a whole number from ${GRACE_MIN} to ${GRACE_MAX} minutes.`);
      return;
    }
    setError(null);
    save.mutate();
  };

  return (
    <Panel title="Appointment rules">
      {settings.isLoading ? (
        <LoadingRows rows={2} />
      ) : settings.error ? (
        <ErrorBlock error={settings.error} onRetry={() => void settings.refetch()} />
      ) : (
        <form
          aria-label="Appointment rules"
          // Our message (and the server's 422) explains the range; skip the browser's.
          noValidate
          className="max-w-xl space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <label className="flex items-start gap-3 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
            />
            <span>
              <span className="font-semibold">Mark no-shows automatically</span>
              <span className="mt-1 block text-xs text-muted-foreground">
                A booked appointment that is still scheduled when its slot time plus the grace
                period has passed becomes a no-show. Checked-in and in-consultation patients and
                walk-ins are never touched. Reception or an admin can override it with a reason.
              </span>
            </span>
          </label>
          <Field label="Grace period (minutes)">
            <input
              type="number"
              min={GRACE_MIN}
              max={GRACE_MAX}
              step={1}
              className={inputCls}
              value={grace}
              onChange={(event) => setGrace(event.target.value)}
            />
          </Field>
          <p className="text-xs text-muted-foreground">
            From {GRACE_MIN} to {GRACE_MAX} minutes after the slot starts. Changes take effect at
            the next run (every minute) and are recorded in the audit log.
          </p>
          {error && (
            <p role="alert" className="text-sm font-medium text-destructive">
              {error}
            </p>
          )}
          <Button type="submit" disabled={save.isPending}>
            {save.isPending ? "Saving…" : "Save appointment rules"}
          </Button>
        </form>
      )}
    </Panel>
  );
}
