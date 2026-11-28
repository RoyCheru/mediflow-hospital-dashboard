import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Badge, EmptyState, Panel, td, th, tableWrap, tbodyRow, theadRow } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { ReissueInvoice } from "@/components/admin/ReissueInvoice";
import { billingKeys, listReadyToBill } from "@/lib/api/billing";
import { useAuth } from "@/lib/auth";
import { billingStateLabel, billingStateMessage, billingStateTone } from "@/lib/billingState";
import { formatDateTime, formatKshMinor } from "@/lib/format";
import { cn } from "@/lib/utils";
import { ListPagination } from "./ListPagination";

/**
 * Unbilled visits (BIL-18): completed visits with no active invoice, because
 * their bill was voided or never created. The server decides membership and the
 * state (billing state needs_reissue); a visit with an active invoice never
 * appears. Reception and cashier see a read-only status; an admin reissues.
 */
export function ReadyToBillPanel() {
  const { user } = useAuth();
  const isAdmin = user?.role === "ADMIN";
  const audience = isAdmin ? "admin" : "desk";
  const [page, setPage] = useState(1);
  const params = { page, page_size: 10 };
  const readyQuery = useQuery({
    queryKey: billingKeys.readyToBill(params),
    queryFn: () => listReadyToBill(params),
    staleTime: 15_000,
  });

  const rows = readyQuery.data?.items ?? [];

  return (
    <Panel title="Completed visits without an active invoice">
      <div className={cn(tableWrap)}>
        <table className="w-full">
          <thead>
            <tr className={theadRow}>
              <th className={th}>Completed</th>
              <th className={th}>Patient</th>
              <th className={th}>Doctor</th>
              <th className={th}>Voided invoice</th>
              <th className={th}>Status</th>
            </tr>
          </thead>
          <tbody>
            {readyQuery.isLoading ? (
              <tr>
                <td colSpan={5} className="p-0">
                  <LoadingRows rows={4} className="p-3" />
                </td>
              </tr>
            ) : readyQuery.error ? (
              <tr>
                <td colSpan={5} className="p-3">
                  <ErrorBlock error={readyQuery.error} onRetry={() => void readyQuery.refetch()} />
                </td>
              </tr>
            ) : rows.length === 0 ? (
              <EmptyState
                cols={5}
                message="Every completed visit has an active invoice. Nothing needs reissuing."
              />
            ) : (
              rows.map((visit) => (
                <tr key={visit.visit_id} className={tbodyRow}>
                  <td className={td}>{formatDateTime(visit.completed_at)}</td>
                  <td className={cn(td, "font-medium")}>
                    {visit.patient.name ?? "—"}
                    <p className="text-xs text-muted-foreground">{visit.patient.number ?? ""}</p>
                    {visit.patient.has_sha_number && <Badge tone="sha">SHA</Badge>}
                  </td>
                  <td className={td}>
                    {visit.doctor_name ?? "—"}
                    <p className="text-xs text-muted-foreground">{visit.department_name ?? ""}</p>
                  </td>
                  <td className={td}>
                    {visit.voided_invoice ? (
                      <>
                        {visit.voided_invoice.invoice_number ?? "Draft"} ·{" "}
                        {formatKshMinor(visit.voided_invoice.total_minor)}
                        <p className="text-xs text-muted-foreground">
                          Void reason: {visit.voided_invoice.void_reason ?? "not recorded"}
                          {visit.voided_invoice.voided_at
                            ? ` · ${formatDateTime(visit.voided_invoice.voided_at)}`
                            : ""}
                        </p>
                      </>
                    ) : (
                      "None"
                    )}
                  </td>
                  <td className={cn(td, "space-y-2")}>
                    <Badge tone={billingStateTone(visit.billing_state)}>
                      {billingStateLabel(visit.billing_state)}
                    </Badge>
                    <p className="text-xs text-muted-foreground">
                      {billingStateMessage(visit, audience)}
                    </p>
                    {isAdmin && visit.billing_state === "needs_reissue" && (
                      <ReissueInvoice
                        visitId={visit.visit_id}
                        voidedNumber={visit.voided_invoice?.invoice_number}
                      />
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
      <ListPagination
        page={page}
        pages={readyQuery.data?.meta.pages ?? 1}
        total={readyQuery.data?.meta.total ?? 0}
        noun="visits"
        onPage={setPage}
      />
    </Panel>
  );
}
