const REDACTED_LABEL = "Sensitive result details redacted";

function isRedacted(value: unknown): boolean {
  if (Array.isArray(value)) return value.some(isRedacted);
  if (!value || typeof value !== "object") return false;
  const record = value as Record<string, unknown>;
  if (record.redacted === true) return true;
  return Object.values(record).some(isRedacted);
}

export function AuditPayload({
  payload,
  label,
}: {
  payload: Record<string, unknown> | null;
  label: string;
}) {
  return (
    <div>
      <p className="mb-1 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
        {label}
      </p>
      {isRedacted(payload) && (
        <p
          role="status"
          className="mb-1 rounded-lg bg-amber-50 px-2.5 py-1.5 text-xs font-medium text-amber-900"
        >
          {REDACTED_LABEL}
        </p>
      )}
      <pre className="max-h-64 overflow-auto rounded-xl bg-secondary/60 p-3 text-xs">
        {payload ? JSON.stringify(payload, null, 2) : "—"}
      </pre>
    </div>
  );
}
