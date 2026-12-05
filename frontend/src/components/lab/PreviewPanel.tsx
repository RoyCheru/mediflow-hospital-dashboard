import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Badge, Field, Panel, inputCls } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import { previewTest } from "@/lib/api/lab";
import type { LabTestDetail, PreviewResult } from "@/types/lab";

const FLAG: Record<string, { label: string; tone: "success" | "warning" | "danger" | "muted" }> = {
  normal: { label: "Normal", tone: "success" },
  low: { label: "L", tone: "warning" },
  high: { label: "H", tone: "warning" },
  critical_low: { label: "Critical low", tone: "danger" },
  critical_high: { label: "Critical high", tone: "danger" },
  abnormal: { label: "Abnormal", tone: "warning" },
  unclassified: { label: "No flag", tone: "muted" },
};

/** Live preview: exactly what the engine returns for a sample patient. */
export function PreviewPanel({ test }: { test: LabTestDetail }) {
  const [age, setAge] = useState("40");
  const [sex, setSex] = useState("male");
  const [pregnant, setPregnant] = useState(false);
  const [source, setSource] = useState<"draft" | "approved">("draft");
  const [values, setValues] = useState<Record<string, string>>({});
  const [error, setError] = useState<string | null>(null);
  const run = useMutation({
    mutationFn: () =>
      previewTest(test.id, {
        age_years: Number(age),
        sex,
        condition: pregnant ? "pregnant" : null,
        source,
        values,
      }),
    onSuccess: () => setError(null),
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const inputs = test.parameters.filter((p) => p.is_active && p.result_type !== "calculated");
  const result: PreviewResult | undefined = run.data;
  return (
    <Panel title="Preview">
      <form
        aria-label="Preview"
        className="space-y-2"
        onSubmit={(event) => {
          event.preventDefault();
          run.mutate();
        }}
      >
        <div className="grid grid-cols-3 gap-2">
          <Field label="Age (years)">
            <input className={inputCls} value={age} onChange={(e) => setAge(e.target.value)} />
          </Field>
          <Field label="Sex">
            <select className={inputCls} value={sex} onChange={(e) => setSex(e.target.value)}>
              <option value="male">Male</option>
              <option value="female">Female</option>
            </select>
          </Field>
          <Field label="Definition">
            <select
              className={inputCls}
              value={source}
              onChange={(e) => setSource(e.target.value as "draft" | "approved")}
            >
              <option value="draft">Draft</option>
              <option value="approved">Approved</option>
            </select>
          </Field>
        </div>
        {sex === "female" && (
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={pregnant}
              onChange={(e) => setPregnant(e.target.checked)}
            />{" "}
            Pregnant
          </label>
        )}
        <div className="grid grid-cols-2 gap-2">
          {inputs.map((parameter) => (
            <Field
              key={parameter.id}
              label={`${parameter.code}${parameter.unit ? ` (${parameter.unit})` : ""}`}
            >
              {parameter.value_set ? (
                <select
                  className={inputCls}
                  value={values[parameter.code] ?? ""}
                  onChange={(e) => setValues({ ...values, [parameter.code]: e.target.value })}
                >
                  <option value="" />
                  {parameter.value_set.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.value}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  className={inputCls}
                  value={values[parameter.code] ?? ""}
                  onChange={(e) => setValues({ ...values, [parameter.code]: e.target.value })}
                />
              )}
            </Field>
          ))}
        </div>
        <Button type="submit" className="w-full" disabled={run.isPending}>
          {run.isPending ? "Calculating…" : "Preview"}
        </Button>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
      {result && (
        <div className="mt-3" aria-label="Preview result">
          <table className="w-full text-sm">
            <tbody>
              {result.parameters.map((row) => (
                <tr key={row.code} className="border-t border-border">
                  <td className="py-1">{row.name}</td>
                  <td className="py-1 text-right font-mono">
                    {row.value === null || row.value === undefined
                      ? row.calculation?.status === "not_calculable"
                        ? "not calculable"
                        : row.calculation?.status === "awaiting_inputs"
                          ? "awaiting inputs"
                          : "—"
                      : String(row.value)}
                  </td>
                  <td className="py-1 pl-2 text-right">
                    <Badge tone={(FLAG[row.flag] ?? FLAG["unclassified"]!).tone}>
                      {(FLAG[row.flag] ?? FLAG["unclassified"]!).label}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {result.parameters
            .filter(
              (row) =>
                (row.calculation && row.calculation.status !== "ok") ||
                row.range_status !== "found",
            )
            .map((row) => (
              <p key={`note-${row.code}`} className="mt-1 text-[11px] text-muted-foreground">
                {row.code}:{" "}
                {row.calculation && row.calculation.status !== "ok"
                  ? row.calculation.reason
                  : row.range_status === "no_range"
                    ? "no range for this age, sex and condition"
                    : row.range_status}
              </p>
            ))}
          {result.interpretations.map((item) => (
            <p
              key={item.text}
              className="mt-2 rounded-lg bg-secondary/60 p-2 text-sm"
              aria-label="Interpretation"
            >
              <Badge
                tone={
                  item.severity === "critical"
                    ? "danger"
                    : item.severity === "abnormal"
                      ? "warning"
                      : "info"
                }
              >
                {item.severity}
              </Badge>{" "}
              {item.text}
            </p>
          ))}
        </div>
      )}
    </Panel>
  );
}
