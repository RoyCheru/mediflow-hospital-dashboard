import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Badge } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { getVersionDiff, getVersions, labKeys } from "@/lib/api/lab";
import { formatDateTime } from "@/lib/format";
import type { Change } from "@/types/lab";

export function ChangeList({ changes }: { changes: Change[] }) {
  if (changes.length === 0) return <p className="text-xs text-muted-foreground">No differences.</p>;
  return (
    <ul className="max-h-72 space-y-1 overflow-y-auto font-mono text-[11px]" aria-label="Changes">
      {changes.map((change) => (
        <li key={change.path} className="rounded bg-secondary/50 px-2 py-1">
          <span className="font-semibold">{change.path}</span>: {JSON.stringify(change.before)} →{" "}
          {JSON.stringify(change.after)}
        </li>
      ))}
    </ul>
  );
}

/** Version history, who approved each, and what changed. */
export function VersionsView({ kind, id }: { kind: "test" | "panel"; id: string }) {
  const history = useQuery({
    queryKey: labKeys.versions(kind, id),
    queryFn: () => getVersions(kind, id),
  });
  const [compare, setCompare] = useState<{ from: number; to: number } | null>(null);
  const diff = useQuery({
    queryKey: ["lab", "diff", kind, id, compare],
    queryFn: () => getVersionDiff(kind, id, compare!.from, compare!.to),
    enabled: compare !== null,
  });
  const data = history.data;
  if (!data) return null;
  return (
    <div className="space-y-3">
      {data.workflow_status !== "approved" && data.versions.length > 0 && (
        <div>
          <p className="text-sm font-semibold">
            Draft changes since v{data.versions[0]?.version_number}
          </p>
          <ChangeList changes={data.draft_changes} />
        </div>
      )}
      <ol className="space-y-2" aria-label="Versions">
        {data.versions.map((version, index) => (
          <li
            key={version.id}
            className="flex flex-wrap items-center gap-2 rounded-xl border border-border p-2 text-sm"
          >
            <Badge tone={index === 0 ? "success" : "muted"}>{`v${version.version_number}`}</Badge>
            <span>
              Approved by {version.approved_by ?? "—"} · {formatDateTime(version.approved_at)}
            </span>
            {version.note && (
              <span className="text-xs text-muted-foreground">({version.note})</span>
            )}
            {index < data.versions.length - 1 && (
              <Button
                size="sm"
                variant="ghost"
                onClick={() =>
                  setCompare({
                    from: data.versions[index + 1]!.version_number,
                    to: version.version_number,
                  })
                }
              >
                Diff with v{data.versions[index + 1]!.version_number}
              </Button>
            )}
          </li>
        ))}
        {data.versions.length === 0 && (
          <li className="text-sm text-muted-foreground">Never approved.</li>
        )}
      </ol>
      {compare && diff.data && (
        <div>
          <p className="text-sm font-semibold">
            v{compare.from} → v{compare.to}
          </p>
          <ChangeList changes={diff.data.changes} />
        </div>
      )}
    </div>
  );
}
