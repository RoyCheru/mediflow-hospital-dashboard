import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CheckCircle2, Mail, MessageCircle, RefreshCw, Save, Smartphone } from "lucide-react";
import { toast } from "sonner";
import {
  Badge,
  EmptyState,
  Field,
  FilterSelect,
  Panel,
  StatCard,
  inputCls,
  tableWrap,
  td,
  th,
  tbodyRow,
  theadRow,
} from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import {
  getNotificationSettings,
  listChannels,
  listDeliveries,
  listRules,
  notificationKeys,
  retryDelivery,
  sendChannelTestMessage,
  testChannel,
  updateChannel,
  updateNotificationSettings,
  updateRule,
} from "@/lib/api/notifications";
import { formatDateTime, titleize } from "@/lib/format";
import type {
  NotificationChannel,
  NotificationChannelConfig,
  NotificationDelivery,
  NotificationRule,
  NotificationSettings,
} from "@/types/api";

const CHANNEL_ICON: Record<string, typeof Mail> = {
  EMAIL: Mail,
  SMS: Smartphone,
  WHATSAPP: MessageCircle,
};

const SETTINGS_FIELDS: Record<
  string,
  { key: string; label: string; secret?: boolean; type?: string }[]
> = {
  EMAIL: [
    { key: "host", label: "SMTP host" },
    { key: "port", label: "SMTP port", type: "number" },
    { key: "security", label: "Security (tls/starttls)" },
    { key: "username", label: "SMTP username" },
    { key: "from_name", label: "From name" },
    { key: "from_email", label: "From email", type: "email" },
    { key: "reply_to", label: "Reply-to", type: "email" },
    { key: "password", label: "SMTP password", secret: true },
  ],
  SMS: [
    { key: "sender_id", label: "Sender ID" },
    { key: "account_sid", label: "Account SID", secret: true },
    { key: "auth_token", label: "Auth token", secret: true },
  ],
  WHATSAPP: [
    { key: "sender_number", label: "Sender number / ID" },
    { key: "account_sid", label: "Account SID", secret: true },
    { key: "auth_token", label: "Auth token", secret: true },
    { key: "webhook_url", label: "Status webhook URL" },
  ],
};

function statusTone(config: NotificationChannelConfig): "success" | "warning" | "danger" | "muted" {
  if (config.last_error) return "danger";
  if (!config.enabled) return "muted";
  return config.configured ? "success" : "warning";
}

function statusLabel(config: NotificationChannelConfig): string {
  if (!config.enabled) return "Disabled";
  if (!config.configured) return "Not configured";
  return config.last_error ? "Failing" : "Configured";
}

function ChannelCard({ initial }: { initial: NotificationChannelConfig }) {
  const queryClient = useQueryClient();
  const [config, setConfig] = useState(initial);
  const [settings, setSettings] = useState<Record<string, string>>(
    Object.fromEntries(
      (SETTINGS_FIELDS[initial.channel] ?? []).map((field) => [
        field.key,
        String(initial.settings?.[field.key] ?? ""),
      ]),
    ),
  );
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [password, setPassword] = useState("");
  const [testRecipient, setTestRecipient] = useState("");
  const icon = CHANNEL_ICON[config.channel] ?? Mail;
  const Icon = icon;

  useEffect(() => setConfig(initial), [initial]);

  const invalidate = () =>
    void queryClient.invalidateQueries({ queryKey: notificationKeys.channels });
  const save = useMutation({
    mutationFn: () => {
      const secretValues = Object.fromEntries(
        Object.entries(secrets).filter(([, value]) => value.trim() !== ""),
      );
      if (Object.keys(secretValues).length > 0 && !password) {
        throw new Error("Enter your admin password to save new secrets");
      }
      return updateChannel(config.channel, {
        provider: config.provider,
        enabled: config.enabled,
        settings: Object.fromEntries(
          (SETTINGS_FIELDS[config.channel] ?? [])
            .filter((field) => !field.secret)
            .map((field) => [
              field.key,
              field.key === "port" ? Number(settings[field.key] || 0) : settings[field.key] || "",
            ]),
        ),
        ...(Object.keys(secretValues).length ? { secrets: secretValues, password } : {}),
      });
    },
    onSuccess: (updated) => {
      setConfig(updated);
      setSecrets({});
      setPassword("");
      toast.success(`${titleize(config.channel)} settings saved`);
      invalidate();
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const test = useMutation({
    mutationFn: () => testChannel(config.channel),
    onSuccess: (result) => toast.success(result.message),
    onError: (error: Error) => toast.error(error.message),
  });
  const testSend = useMutation({
    mutationFn: () => {
      if (!testRecipient.trim()) throw new Error("Enter a test recipient");
      return sendChannelTestMessage(config.channel, testRecipient.trim());
    },
    onSuccess: () => {
      toast.success("Test message queued");
      void queryClient.invalidateQueries({ queryKey: ["admin", "notifications", "deliveries"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  return (
    <Panel
      title={
        <span className="flex items-center gap-2">
          <Icon className="h-4 w-4" /> {titleize(config.channel)}
        </span>
      }
      action={<Badge tone={statusTone(config)}>{statusLabel(config)}</Badge>}
    >
      <div className="space-y-4">
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Provider">
            <select
              className={inputCls}
              value={config.provider}
              onChange={(event) => setConfig({ ...config, provider: event.target.value })}
            >
              {config.channel === "EMAIL" ? <option value="smtp">SMTP</option> : null}
              {config.channel !== "EMAIL" ? <option value="twilio">Twilio</option> : null}
              <option value="console">Console (development)</option>
            </select>
          </Field>
          <label className="flex items-center gap-2 pt-6 text-sm text-muted-foreground">
            <input
              type="checkbox"
              className="h-4 w-4 accent-primary"
              checked={config.enabled}
              onChange={(event) => setConfig({ ...config, enabled: event.target.checked })}
            />
            Enabled
          </label>
          {(SETTINGS_FIELDS[config.channel] ?? []).map((field) => (
            <Field key={field.key} label={field.label}>
              <input
                type={field.type ?? "text"}
                className={inputCls}
                value={field.secret ? (secrets[field.key] ?? "") : (settings[field.key] ?? "")}
                placeholder={
                  field.secret && config.configured_secrets.includes(field.key)
                    ? "Configured (write-only)"
                    : ""
                }
                onChange={(event) => {
                  if (field.secret) {
                    setSecrets({ ...secrets, [field.key]: event.target.value });
                  } else {
                    setSettings({ ...settings, [field.key]: event.target.value });
                  }
                }}
              />
            </Field>
          ))}
          <Field label="Admin password (required to change secrets)">
            <input
              type="password"
              className={inputCls}
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="Only needed for secret changes"
            />
          </Field>
        </div>
        {config.configured_secrets.length > 0 && (
          <p className="text-xs text-muted-foreground">
            Stored secrets: {config.configured_secrets.join(", ")}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button onClick={() => save.mutate()} disabled={save.isPending}>
            <Save /> {save.isPending ? "Saving…" : "Save settings"}
          </Button>
          <Button variant="outline" onClick={() => test.mutate()} disabled={test.isPending}>
            <CheckCircle2 /> Test connection
          </Button>
          <input
            className={`${inputCls} max-w-52`}
            placeholder="Test recipient"
            value={testRecipient}
            onChange={(event) => setTestRecipient(event.target.value)}
          />
          <Button variant="outline" onClick={() => testSend.mutate()} disabled={testSend.isPending}>
            <SendIcon /> Send test
          </Button>
        </div>
        <div className="grid gap-2 text-xs text-muted-foreground sm:grid-cols-2">
          <span>Last success: {formatDateTime(config.last_success_at)}</span>
          <span className={config.last_error ? "text-destructive" : ""}>
            Last error: {config.last_error ?? "None"}
          </span>
        </div>
      </div>
    </Panel>
  );
}

function SendIcon() {
  return <Mail className="h-4 w-4" />;
}

function ChannelsSection() {
  const channels = useQuery({
    queryKey: notificationKeys.channels,
    queryFn: listChannels,
    staleTime: 30_000,
  });
  if (channels.isLoading) return <LoadingRows rows={4} />;
  if (channels.error)
    return <ErrorBlock error={channels.error} onRetry={() => void channels.refetch()} />;
  return (
    <div className="space-y-4">
      {channels.data?.items.map((item) => (
        <ChannelCard key={item.channel} initial={item} />
      ))}
    </div>
  );
}

function RulesSection() {
  const queryClient = useQueryClient();
  const rules = useQuery({
    queryKey: notificationKeys.rules,
    queryFn: listRules,
    staleTime: 30_000,
  });
  const [drafts, setDrafts] = useState<Record<string, NotificationRule>>({});
  const save = useMutation({
    mutationFn: (rule: NotificationRule) =>
      updateRule(rule.event_type, {
        recipient_roles: rule.recipient_roles,
        channels: rule.channels,
        enabled: rule.enabled,
        threshold_minutes: rule.threshold_minutes,
        escalation_minutes: rule.escalation_minutes,
        aging_days: rule.aging_days,
        reminder_offsets: rule.reminder_offsets,
      }),
    onSuccess: (rule) => {
      toast.success(`${titleize(rule.event_type)} rule saved`);
      void queryClient.invalidateQueries({ queryKey: notificationKeys.rules });
      setDrafts((current) => {
        const next = { ...current };
        delete next[rule.event_type];
        return next;
      });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  if (rules.isLoading) return <LoadingRows rows={5} />;
  if (rules.error) return <ErrorBlock error={rules.error} onRetry={() => void rules.refetch()} />;
  const rows = rules.data?.items ?? [];
  return (
    <Panel
      title="Notification routing rules"
      action={
        <Link to="/admin/notifications" className="text-sm font-semibold text-primary">
          Templates
        </Link>
      }
    >
      <div className={tableWrap}>
        <table className="w-full">
          <thead>
            <tr className={theadRow}>
              <th className={th}>Event</th>
              <th className={th}>Recipients</th>
              <th className={th}>Channels</th>
              <th className={th}>Thresholds</th>
              <th className={th}>Enabled</th>
              <th className={th}>Action</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((item) => {
              const rule = drafts[item.event_type] ?? item;
              return (
                <tr key={item.id} className={tbodyRow}>
                  <td className={td}>
                    <p className="font-semibold">{item.name}</p>
                    <p className="text-xs text-muted-foreground">{item.event_type}</p>
                  </td>
                  <td className={td}>
                    <div className="flex flex-wrap gap-1">
                      {["ADMIN", "DOCTOR", "RECEPTIONIST", "CASHIER", "PATIENT"].map((role) => (
                        <label key={role} className="flex items-center gap-1 text-xs">
                          <input
                            type="checkbox"
                            checked={rule.recipient_roles.includes(
                              role as NotificationRule["recipient_roles"][number],
                            )}
                            onChange={(event) =>
                              setDrafts({
                                ...drafts,
                                [item.event_type]: {
                                  ...rule,
                                  recipient_roles: event.target.checked
                                    ? [
                                        ...rule.recipient_roles,
                                        role as NotificationRule["recipient_roles"][number],
                                      ]
                                    : rule.recipient_roles.filter((value) => value !== role),
                                },
                              })
                            }
                          />
                          {role}
                        </label>
                      ))}
                    </div>
                  </td>
                  <td className={td}>
                    <div className="flex flex-wrap gap-1">
                      {["IN_APP", "EMAIL", "SMS", "WHATSAPP"].map((channel) => (
                        <label key={channel} className="flex items-center gap-1 text-xs">
                          <input
                            type="checkbox"
                            checked={rule.channels.includes(channel as NotificationChannel)}
                            onChange={(event) =>
                              setDrafts({
                                ...drafts,
                                [item.event_type]: {
                                  ...rule,
                                  channels: event.target.checked
                                    ? [...rule.channels, channel as NotificationChannel]
                                    : rule.channels.filter((value) => value !== channel),
                                },
                              })
                            }
                          />
                          {titleize(channel)}
                        </label>
                      ))}
                    </div>
                  </td>
                  <td className={cn(td, "space-y-1")}>
                    {item.event_type.includes("queue.wait") && (
                      <input
                        type="number"
                        className={inputCls}
                        value={rule.threshold_minutes ?? ""}
                        onChange={(event) =>
                          setDrafts({
                            ...drafts,
                            [item.event_type]: {
                              ...rule,
                              threshold_minutes: Number(event.target.value),
                            },
                          })
                        }
                      />
                    )}
                    {item.event_type === "claim.aging" && (
                      <input
                        className={inputCls}
                        value={(rule.aging_days ?? []).join(",")}
                        onChange={(event) =>
                          setDrafts({
                            ...drafts,
                            [item.event_type]: {
                              ...rule,
                              aging_days: event.target.value
                                .split(",")
                                .map(Number)
                                .filter(Number.isFinite),
                            },
                          })
                        }
                      />
                    )}
                    {item.event_type.includes("reminder") && (
                      <input
                        className={inputCls}
                        value={(rule.reminder_offsets ?? []).join(",")}
                        onChange={(event) =>
                          setDrafts({
                            ...drafts,
                            [item.event_type]: {
                              ...rule,
                              reminder_offsets: event.target.value
                                .split(",")
                                .map(Number)
                                .filter(Number.isFinite),
                            },
                          })
                        }
                      />
                    )}
                  </td>
                  <td className={td}>
                    <input
                      type="checkbox"
                      checked={rule.enabled}
                      onChange={(event) =>
                        setDrafts({
                          ...drafts,
                          [item.event_type]: { ...rule, enabled: event.target.checked },
                        })
                      }
                    />
                  </td>
                  <td className={td}>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => save.mutate(rule)}
                      disabled={save.isPending}
                    >
                      <Save /> Save
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

function SettingsSection() {
  const queryClient = useQueryClient();
  const settings = useQuery({
    queryKey: notificationKeys.settings,
    queryFn: getNotificationSettings,
    staleTime: 30_000,
  });
  const [form, setForm] = useState<NotificationSettings | null>(null);
  useEffect(() => {
    if (settings.data) setForm(settings.data);
  }, [settings.data]);
  const save = useMutation({
    mutationFn: () => {
      if (!form) throw new Error("Settings are not loaded");
      return updateNotificationSettings(form);
    },
    onSuccess: (value) => {
      setForm(value);
      toast.success("Delivery settings saved");
      void queryClient.invalidateQueries({ queryKey: notificationKeys.settings });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  if (settings.isLoading || !form) return <LoadingRows rows={3} />;
  if (settings.error)
    return <ErrorBlock error={settings.error} onRetry={() => void settings.refetch()} />;
  const field = (key: keyof NotificationSettings, label: string, type = "text") => (
    <Field label={label}>
      <input
        type={type}
        className={inputCls}
        value={String(form[key])}
        onChange={(event) =>
          setForm({
            ...form,
            [key]: type === "number" ? Number(event.target.value) : event.target.value,
          })
        }
      />
    </Field>
  );
  return (
    <Panel title="Delivery settings">
      <div className="grid gap-3 sm:grid-cols-2">
        {field("queue_warning_minutes", "Queue warning (minutes)", "number")}
        {field("queue_escalation_minutes", "Queue escalation (minutes)", "number")}
        {field("quiet_hours_start", "Quiet hours start")}
        {field("quiet_hours_end", "Quiet hours end")}
        {field("retry_max_attempts", "Retry attempts", "number")}
        {field("retry_backoff_seconds", "Retry backoff (seconds)", "number")}
        {field("retention_days", "Retention (days)", "number")}
        {field("default_sender_name", "Default sender name")}
        {field("default_sender_email", "Default sender email", "email")}
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Field label="Reminder offsets (hours)">
          <input
            className={inputCls}
            value={form.reminder_offsets.join(",")}
            onChange={(event) =>
              setForm({
                ...form,
                reminder_offsets: event.target.value.split(",").map(Number).filter(Number.isFinite),
              })
            }
          />
        </Field>
        <Field label="Claim aging days">
          <input
            className={inputCls}
            value={form.claim_aging_days.join(",")}
            onChange={(event) =>
              setForm({
                ...form,
                claim_aging_days: event.target.value.split(",").map(Number).filter(Number.isFinite),
              })
            }
          />
        </Field>
      </div>
      <Button className="mt-4" onClick={() => save.mutate()} disabled={save.isPending}>
        <Save /> {save.isPending ? "Saving…" : "Save delivery settings"}
      </Button>
    </Panel>
  );
}

function DeliveryLogSection() {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState("All");
  const query = useQuery({
    queryKey: notificationKeys.deliveries({
      status: status === "All" ? undefined : status,
      page_size: 20,
    }),
    queryFn: () => listDeliveries({ status: status === "All" ? undefined : status, page_size: 20 }),
    staleTime: 15_000,
  });
  const retry = useMutation({
    mutationFn: retryDelivery,
    onSuccess: () => {
      toast.success("Delivery retry queued");
      void queryClient.invalidateQueries({ queryKey: ["admin", "notifications", "deliveries"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const rows: NotificationDelivery[] = query.data?.items ?? [];
  return (
    <Panel
      title="Delivery log"
      action={
        <FilterSelect
          label="Status"
          value={status}
          onChange={setStatus}
          options={["QUEUED", "SENT", "DELIVERED", "FAILED"]}
        />
      }
    >
      {query.isLoading ? (
        <LoadingRows rows={4} />
      ) : query.error ? (
        <ErrorBlock error={query.error} onRetry={() => void query.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState cols={5} message="No external deliveries yet." />
      ) : (
        <div className={tableWrap}>
          <table className="w-full">
            <thead>
              <tr className={theadRow}>
                <th className={th}>Channel</th>
                <th className={th}>Template</th>
                <th className={th}>Status</th>
                <th className={th}>Attempts</th>
                <th className={th}>Created</th>
                <th className={th}>Error</th>
                <th className={th}>Action</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={item.id} className={tbodyRow}>
                  <td className={td}>{titleize(item.channel)}</td>
                  <td className={td}>{item.template_key}</td>
                  <td className={td}>
                    <Badge>{titleize(item.status)}</Badge>
                  </td>
                  <td className={td}>{item.attempts}</td>
                  <td className={td}>{formatDateTime(item.created_at)}</td>
                  <td className={cn(td, "max-w-56 truncate")}>{item.last_error ?? "—"}</td>
                  <td className={td}>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => retry.mutate(item.id)}
                      disabled={retry.isPending || !["FAILED", "QUEUED"].includes(item.status)}
                    >
                      <RefreshCw /> Retry
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

export function NotificationSettingsSection() {
  const [tab, setTab] = useState<"channels" | "rules" | "settings" | "log">("channels");
  return (
    <div>
      <div className="mb-6 flex flex-wrap gap-2">
        {(
          [
            ["channels", "Channels"],
            ["rules", "Rules"],
            ["settings", "Delivery settings"],
            ["log", "Delivery log"],
          ] as const
        ).map(([id, label]) => (
          <button
            key={id}
            onClick={() => setTab(id)}
            className={cn(
              "rounded-xl px-4 py-2 text-sm font-semibold",
              tab === id
                ? "bg-primary text-primary-foreground"
                : "bg-secondary text-muted-foreground",
            )}
          >
            {label}
          </button>
        ))}
      </div>
      {tab === "channels" && <ChannelsSection />}
      {tab === "rules" && <RulesSection />}
      {tab === "settings" && <SettingsSection />}
      {tab === "log" && <DeliveryLogSection />}
    </div>
  );
}
