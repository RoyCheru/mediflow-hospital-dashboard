import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Badge, Field, Panel, inputCls } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  getStorageSettings,
  pharmacyKeys,
  testStorageConnection,
  updateStorageSettings,
} from "@/lib/api/pharmacy";
import { formatDateTime } from "@/lib/format";
import type { StorageSettings } from "@/types/api";

const STATUS: Record<
  StorageSettings["status"],
  { label: string; tone: "success" | "warning" | "danger" | "muted" | "info" }
> = {
  NOT_CONFIGURED: { label: "Not configured", tone: "muted" },
  UNTESTED: { label: "Not tested", tone: "warning" },
  TESTED: { label: "Tested (disabled)", tone: "info" },
  CONNECTED: { label: "Connected", tone: "success" },
  ERROR: { label: "Error", tone: "danger" },
};

/**
 * ADM-7: MinIO (S3-compatible) storage. Secrets are write-only: the API never
 * returns them, the fields start empty and only show whether a value is set.
 */
export function StorageSettingsCard() {
  const queryClient = useQueryClient();
  const settings = useQuery({ queryKey: pharmacyKeys.storage, queryFn: getStorageSettings });
  const [form, setForm] = useState({
    endpoint: "",
    bucket: "",
    region: "",
    use_tls: true,
    enabled: false,
  });
  const [accessKey, setAccessKey] = useState("");
  const [secretKey, setSecretKey] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (settings.data) {
      setForm({
        endpoint: settings.data.endpoint ?? "",
        bucket: settings.data.bucket ?? "",
        region: settings.data.region ?? "",
        use_tls: settings.data.use_tls,
        enabled: settings.data.enabled,
      });
    }
  }, [settings.data]);

  const changingSecret = Boolean(accessKey || secretKey);
  const save = useMutation({
    mutationFn: () =>
      updateStorageSettings({
        ...form,
        ...(accessKey ? { access_key: accessKey } : {}),
        ...(secretKey ? { secret_key: secretKey } : {}),
        ...(changingSecret ? { password } : {}),
      }),
    onSuccess: (data) => {
      queryClient.setQueryData(pharmacyKeys.storage, data);
      setAccessKey("");
      setSecretKey("");
      setPassword("");
      toast.success("Storage settings saved");
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const test = useMutation({
    mutationFn: testStorageConnection,
    onSuccess: (data) => {
      queryClient.setQueryData(pharmacyKeys.storage, data);
      if (data.success)
        toast.success("Connection works: bucket reachable, test object written and removed");
      else toast.error("Connection failed; see the last error");
    },
    onError: (failure: unknown) => toast.error(errorMessage(failure)),
  });

  const submit = () => {
    if (changingSecret && !password) {
      setError("Enter your password to change the access or secret key.");
      return;
    }
    setError(null);
    save.mutate();
  };

  const data = settings.data;
  return (
    <Panel
      title="MinIO object storage"
      action={data && <Badge tone={STATUS[data.status].tone}>{STATUS[data.status].label}</Badge>}
    >
      {settings.isLoading ? (
        <LoadingRows rows={3} />
      ) : settings.error ? (
        <ErrorBlock error={settings.error} onRetry={() => void settings.refetch()} />
      ) : (
        <form
          aria-label="MinIO storage"
          className="grid max-w-3xl gap-3 sm:grid-cols-2"
          onSubmit={(event) => {
            event.preventDefault();
            submit();
          }}
        >
          <Field label="Endpoint">
            <input
              className={inputCls}
              placeholder="https://minio.example.com:9000"
              value={form.endpoint}
              onChange={(event) => setForm({ ...form, endpoint: event.target.value })}
            />
          </Field>
          <Field label="Bucket">
            <input
              className={inputCls}
              value={form.bucket}
              onChange={(event) => setForm({ ...form, bucket: event.target.value })}
            />
          </Field>
          <Field label="Region">
            <input
              className={inputCls}
              placeholder="us-east-1"
              value={form.region}
              onChange={(event) => setForm({ ...form, region: event.target.value })}
            />
          </Field>
          <div className="flex flex-col justify-end gap-2 text-sm">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.use_tls}
                onChange={(event) => setForm({ ...form, use_tls: event.target.checked })}
              />
              Use TLS (https)
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(event) => setForm({ ...form, enabled: event.target.checked })}
              />
              Store new uploads here
            </label>
          </div>
          <Field
            label={`Access key${data?.access_key_configured ? ` (set ${data.access_key_hint ?? ""})` : " (not set)"}`}
          >
            <input
              className={inputCls}
              autoComplete="off"
              placeholder={data?.access_key_configured ? "Leave empty to keep" : ""}
              value={accessKey}
              onChange={(event) => setAccessKey(event.target.value)}
            />
          </Field>
          <Field label={`Secret key${data?.secret_key_configured ? " (set)" : " (not set)"}`}>
            <input
              type="password"
              className={inputCls}
              autoComplete="new-password"
              placeholder={data?.secret_key_configured ? "Leave empty to keep" : ""}
              value={secretKey}
              onChange={(event) => setSecretKey(event.target.value)}
            />
          </Field>
          {changingSecret && (
            <Field label="Your password (required to change keys)">
              <input
                type="password"
                className={inputCls}
                autoComplete="current-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
              />
            </Field>
          )}
          <div className="sm:col-span-2">
            {error && (
              <p role="alert" className="mb-2 text-sm font-medium text-destructive">
                {error}
              </p>
            )}
            {data?.last_error && (
              <p className="mb-2 text-xs text-destructive">{`Last error: ${data.last_error}`}</p>
            )}
            <p className="mb-3 text-xs text-muted-foreground">
              {data?.last_tested_at ? `Last tested ${formatDateTime(data.last_tested_at)}. ` : ""}
              Keys are encrypted and never shown again. Existing uploads stay where they are.
            </p>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" disabled={save.isPending}>
                {save.isPending ? "Saving…" : "Save storage settings"}
              </Button>
              <Button
                type="button"
                variant="outline"
                disabled={test.isPending || !data?.configured}
                onClick={() => test.mutate()}
              >
                {test.isPending ? "Testing…" : "Test connection"}
              </Button>
            </div>
          </div>
        </form>
      )}
    </Panel>
  );
}
