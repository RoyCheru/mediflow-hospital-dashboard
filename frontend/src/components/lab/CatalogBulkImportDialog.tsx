import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { toast } from "sonner";
import { Badge, Modal, Panel } from "@/components/kit";
import { Button } from "@/components/ui/button";
import { errorMessage } from "@/lib/api/client";
import {
  confirmCatalogImport,
  confirmPriceImport,
  downloadCatalogTemplate,
  downloadPriceTemplate,
  labKeys,
  previewCatalogImport,
  previewPriceImport,
} from "@/lib/api/lab";
import { saveBlob } from "@/lib/download";
import type { BulkImportPreview } from "@/types/lab";

/** Catalog template/import dialog: upload -> dry-run preview -> confirm. */
export function CatalogBulkImportDialog({
  kind,
  onClose,
}: {
  kind: "catalog" | "prices";
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [files, setFiles] = useState<File[]>([]);
  const [preview, setPreview] = useState<BulkImportPreview | null>(null);
  const [validOnly, setValidOnly] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const previewRun = useMutation({
    mutationFn: () =>
      kind === "catalog" ? previewCatalogImport(files) : previewPriceImport(files),
    onSuccess: (data) => {
      setPreview(data);
      setError(null);
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const confirmRun = useMutation({
    mutationFn: () =>
      kind === "catalog"
        ? confirmCatalogImport(files, validOnly)
        : confirmPriceImport(files, validOnly),
    onSuccess: (data) => {
      toast.success(
        `${kind === "catalog" ? "Catalog" : "Price"} import applied: ${data.applied.created?.length ?? 0} created, ${data.applied.updated?.length ?? data.applied.created_prices?.length ?? 0} updated`,
      );
      void queryClient.invalidateQueries({ queryKey: labKeys.all });
      onClose();
    },
    onError: (failure: unknown) => setError(errorMessage(failure)),
  });
  const template = async () => {
    try {
      const blob =
        kind === "catalog"
          ? await downloadCatalogTemplate("xlsx")
          : await downloadPriceTemplate("xlsx");
      saveBlob(blob, kind === "catalog" ? "lab-catalog-template.xlsx" : "lab-price-template.xlsx");
    } catch (failure) {
      toast.error(errorMessage(failure));
    }
  };
  const counts = preview?.counts;
  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={kind === "catalog" ? "Import lab catalog" : "Bulk price linking"}
      subtitle={
        kind === "catalog"
          ? "Upload .xlsx or .csv. Nothing is written until you confirm the dry-run preview."
          : "Upload a Prices sheet. Every price change is effective-dated and existing invoices never change."
      }
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
          <Button
            variant="outline"
            onClick={() => previewRun.mutate()}
            disabled={files.length === 0 || previewRun.isPending}
          >
            {previewRun.isPending ? "Checking…" : "Preview"}
          </Button>
          <Button
            onClick={() => confirmRun.mutate()}
            disabled={!preview || confirmRun.isPending || (preview.errors.length > 0 && !validOnly)}
          >
            {confirmRun.isPending ? "Importing…" : "Confirm import"}
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="file"
            accept=".xlsx,.csv"
            multiple
            aria-label="Catalog import file"
            onChange={(event) => {
              setFiles(Array.from(event.target.files ?? []));
              setPreview(null);
              setError(null);
              setValidOnly(false);
            }}
          />
          <Button size="sm" variant="outline" onClick={() => void template()}>
            Download template
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {kind === "catalog"
            ? "One .xlsx workbook with Tests, Parameters, Ranges, Interpretations and Panels sheets, or .csv files with the same columns."
            : "Columns: code, billing_service_name, department (default Laboratory), price."}
        </p>
        {error && (
          <p role="alert" className="text-sm font-medium text-destructive">
            {error}
          </p>
        )}
        {preview && counts && (
          <Panel title="Dry-run preview">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
              {(
                [
                  ["New", counts.new, "success"],
                  ["Changed", counts.changed, "warning"],
                  ["Unchanged", counts.unchanged, "muted"],
                  ["Errors", counts.errors, "danger"],
                  ["Warnings", counts.warnings, "warning"],
                ] as const
              ).map(([label, value, tone]) => (
                <div key={label} className="rounded-lg bg-secondary/50 p-2 text-center">
                  <Badge tone={tone}>{String(value)}</Badge>
                  <p className="mt-1 text-[11px] text-muted-foreground">{label}</p>
                </div>
              ))}
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              {preview.file_name} · SHA-256 {preview.sha256.slice(0, 12)}…
            </p>
            {preview.errors.length > 0 && (
              <div className="mt-3">
                <p className="text-xs font-semibold uppercase text-destructive">Errors</p>
                <ul
                  className="mt-1 max-h-40 space-y-1 overflow-y-auto text-xs"
                  aria-label="Import errors"
                >
                  {preview.errors.map((item, index) => (
                    <li key={`${item.sheet}-${item.row}-${item.column}-${index}`}>
                      {item.sheet} row {item.row}, column {item.column}: {item.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {preview.warnings.length > 0 && (
              <div className="mt-3">
                <p className="text-xs font-semibold uppercase text-warning">Warnings</p>
                <ul
                  className="mt-1 max-h-32 space-y-1 overflow-y-auto text-xs"
                  aria-label="Import warnings"
                >
                  {preview.warnings.map((item, index) => (
                    <li key={`${item.sheet}-${item.row}-${item.column}-${index}`}>
                      {item.sheet} row {item.row}, column {item.column}: {item.message}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {preview.errors.length > 0 && (
              <label className="mt-3 flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  className="mt-1"
                  checked={validOnly}
                  onChange={(event) => setValidOnly(event.target.checked)}
                />
                <span>Import valid rows only (skip rows with errors)</span>
              </label>
            )}
          </Panel>
        )}
      </div>
    </Modal>
  );
}
