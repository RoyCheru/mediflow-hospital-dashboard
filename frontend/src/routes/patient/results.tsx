import { createFileRoute } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { Download, FileText, FlaskConical } from "lucide-react";
import { toast } from "sonner";
import { Badge, PageHeader, Panel } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { downloadAttachment } from "@/lib/api/clinical";
import { downloadMyLabReport, listMyLabReports } from "@/lib/api/lab";
import { getMyTimeline } from "@/lib/api/patient";
import { formatDateTime, titleize } from "@/lib/format";
import type { PatientLabReport } from "@/types/lab";

export const Route = createFileRoute("/patient/results")({
  head: () => ({ meta: [{ title: "Lab results — MediFlow" }] }),
  component: PatientResultsPage,
});

function PatientResultsPage() {
  const reports = useQuery({
    queryKey: ["patient", "lab-reports"],
    queryFn: listMyLabReports,
    staleTime: 30_000,
  });
  const timeline = useQuery({
    queryKey: ["patient", "timeline"],
    queryFn: getMyTimeline,
    staleTime: 30_000,
  });
  const attachments = (timeline.data?.items ?? []).filter((event) => event.type === "attachment");

  async function downloadReport(report: PatientLabReport) {
    try {
      const blob = await downloadMyLabReport(report.report_id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${report.report_reference}.pdf`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error("Unable to download this report");
    }
  }

  async function download(id: string, fileName: string) {
    try {
      const blob = await downloadAttachment(id);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = fileName;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch {
      toast.error("Unable to download this file");
    }
  }

  return (
    <div>
      <PageHeader
        title="Lab results"
        subtitle="Official laboratory reports your doctor has shared with you, plus external scans."
      />
      <Panel title="Shared lab reports">
        {reports.isLoading ? (
          <LoadingRows rows={3} />
        ) : reports.error ? (
          <ErrorBlock error={reports.error} onRetry={() => void reports.refetch()} />
        ) : (reports.data?.items.length ?? 0) === 0 ? (
          <EmptyBlock
            title="No lab reports shared yet"
            message="Your doctor will share a released laboratory report when it is ready."
            icon={<FlaskConical className="h-5 w-5" />}
          />
        ) : (
          <ul className="space-y-3" aria-label="Shared lab reports">
            {reports.data?.items.map((report) => (
              <li
                key={report.report_id}
                className="rounded-xl border border-border bg-secondary/40 p-4"
              >
                <div className="flex flex-wrap items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="font-semibold">{report.report_reference}</p>
                      {report.amended && <Badge tone="warning">AMENDED</Badge>}
                      {report.current ? (
                        <Badge tone="success">Current</Badge>
                      ) : (
                        <Badge tone="muted">Superseded</Badge>
                      )}
                    </div>
                    <p className="mt-1 text-sm">{report.tests.join(", ") || "Laboratory report"}</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {report.doctor ? `Ordered by ${report.doctor} · ` : ""}
                      Released {formatDateTime(report.released_at)}
                    </p>
                    {report.comment && (
                      <p className="mt-2 rounded-lg bg-background/60 p-2 text-sm">
                        Doctor&apos;s comment: {report.comment}
                      </p>
                    )}
                    {report.amended && (
                      <p className="mt-2 text-xs text-warning">
                        This report was amended. The earlier version is kept below as superseded.
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline"
                    onClick={() => void downloadReport(report)}
                  >
                    <Download className="h-4 w-4" /> Download PDF
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </Panel>

      <Panel title="External reports and scans" className="mt-6">
        {timeline.isLoading ? (
          <LoadingRows rows={3} />
        ) : timeline.error ? (
          <ErrorBlock error={timeline.error} onRetry={() => void timeline.refetch()} />
        ) : attachments.length === 0 ? (
          <EmptyBlock
            title="No external reports"
            message="Reports and scans from outside laboratories appear here."
            icon={<FileText className="h-5 w-5" />}
          />
        ) : (
          <ul className="space-y-2">
            {attachments.map((event) => {
              const fileName = String(event.summary["file_name"] ?? "result");
              return (
                <li
                  key={event.id}
                  className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-secondary/40 p-3"
                >
                  <span className="grid h-9 w-9 place-items-center rounded-lg bg-info/15 text-info">
                    <FileText className="h-4 w-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold">{fileName}</p>
                    <p className="text-xs text-muted-foreground">
                      {titleize(String(event.summary["attachment_type"] ?? "Report"))} ·{" "}
                      {formatDateTime(event.occurred_at)}
                    </p>
                  </div>
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 text-sm font-semibold text-primary hover:underline"
                    onClick={() => void download(event.id, fileName)}
                  >
                    <Download className="h-4 w-4" /> Download
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </Panel>
    </div>
  );
}
