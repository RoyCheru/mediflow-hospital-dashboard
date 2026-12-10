import { useState } from "react";
import { Link } from "@tanstack/react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, CheckCheck } from "lucide-react";
import { toast } from "sonner";
import { Badge, FilterSelect, PageHeader, Panel, inputCls } from "@/components/kit";
import { EmptyBlock, ErrorBlock, LoadingRows } from "@/components/DataState";
import { Button } from "@/components/ui/button";
import {
  listMyNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  notificationKeys,
  unreadNotificationCount,
} from "@/lib/api/notifications";
import { useAuth } from "@/lib/auth";
import { formatDateTime, titleize } from "@/lib/format";
import type { Role } from "@/types/api";

const EVENT_TYPES = [
  "queue.checked_in",
  "queue.wait_warning",
  "queue.wait_escalation",
  "queue.urgent",
  "visit.completed",
  "payment.received",
  "mpesa.attention",
  "void.requested",
  "void.decided",
  "invoice.reissued",
  "claim.status_changed",
  "cash.variance",
  "appointment.booked",
  "attachment.uploaded",
  "security.event",
  "lab.report_shared",
  "lab.report_amended",
];

function targetFor(role: Role, entityType: string | null): string {
  if (entityType === "claim") {
    return role === "ADMIN" ? "/admin/claims" : "/receptionist/claims";
  }
  if (entityType === "invoice" || entityType === "payment_intent") {
    if (role === "ADMIN") return "/admin/billing";
    if (role === "CASHIER") return "/cashier/invoices";
    if (role === "PATIENT") return "/patient/invoices";
    return "/receptionist/billing";
  }
  if (entityType === "visit" || entityType === "attachment") {
    return role === "ADMIN" ? "/admin/visits" : "/doctor/queue";
  }
  if (entityType === "appointment") {
    if (role === "ADMIN") return "/admin/appointments";
    if (role === "DOCTOR") return "/doctor/queue";
    if (role === "PATIENT") return "/patient/appointments";
    return "/receptionist/appointments";
  }
  if (entityType === "drug") return role === "ADMIN" ? "/admin/pharmacy" : "/pharmacy/alerts";
  if (entityType === "cash_reconciliation")
    return role === "ADMIN" ? "/admin/billing" : "/cashier/reconciliation";
  if (entityType === "lab_report") {
    if (role === "PATIENT") return "/patient/results";
    if (role === "DOCTOR") return "/doctor";
    return "/lab/worklist";
  }
  if (entityType === "lab_order") return "/lab/worklist";
  if (role === "ADMIN") return "/admin/notifications";
  if (role === "DOCTOR") return "/doctor/notifications";
  if (role === "CASHIER") return "/cashier/notifications";
  if (role === "PATIENT") return "/patient/notifications";
  if (role === "PHARMACIST") return "/pharmacy/notifications";
  if (role === "LAB_TECHNICIAN" || role === "SENIOR_LAB_TECHNOLOGIST" || role === "LAB_MANAGER")
    return "/lab/notifications";
  return "/receptionist/notifications";
}

export function NotificationsInbox() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const [unread, setUnread] = useState("All");
  const [type, setType] = useState("All");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [page, setPage] = useState(1);
  const params = {
    page,
    page_size: 20,
    unread: unread === "Unread" ? true : undefined,
    type: type === "All" ? undefined : type,
    date_from: dateFrom || undefined,
    date_to: dateTo || undefined,
  };
  const notifications = useQuery({
    queryKey: notificationKeys.mine(params),
    queryFn: () => listMyNotifications(params),
    refetchInterval: () => (document.hasFocus() ? 25_000 : false),
    refetchIntervalInBackground: false,
    staleTime: 10_000,
  });
  const unreadQuery = useQuery({
    queryKey: notificationKeys.unread,
    queryFn: unreadNotificationCount,
    refetchInterval: () => (document.hasFocus() ? 25_000 : false),
    refetchIntervalInBackground: false,
  });
  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["notifications"] });
  };
  const readOne = useMutation({
    mutationFn: markNotificationRead,
    onSuccess: invalidate,
    onError: (error: Error) => toast.error(error.message),
  });
  const readAll = useMutation({
    mutationFn: markAllNotificationsRead,
    onSuccess: () => {
      toast.success("All notifications marked read");
      invalidate();
    },
    onError: (error: Error) => toast.error(error.message),
  });

  const items = notifications.data?.items ?? [];
  const role = user?.role ?? "PATIENT";

  return (
    <div>
      <PageHeader
        title="Notifications"
        subtitle="Your live in-app alerts, reminders and operational updates."
        actions={
          <Button
            variant="outline"
            onClick={() => readAll.mutate()}
            disabled={readAll.isPending || (unreadQuery.data?.count ?? 0) === 0}
          >
            <CheckCheck /> Mark all read
          </Button>
        }
      />
      <Panel>
        <div className="mb-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <FilterSelect
            label="Status"
            value={unread}
            onChange={(value) => {
              setUnread(value);
              setPage(1);
            }}
            options={["Unread"]}
          />
          <FilterSelect
            label="Type"
            value={type}
            onChange={(value) => {
              setType(value);
              setPage(1);
            }}
            options={EVENT_TYPES}
          />
          <label className="block text-sm">
            <span className="mb-1.5 block text-muted-foreground">From</span>
            <input
              type="date"
              className={inputCls}
              value={dateFrom}
              onChange={(event) => {
                setDateFrom(event.target.value);
                setPage(1);
              }}
            />
          </label>
          <label className="block text-sm">
            <span className="mb-1.5 block text-muted-foreground">To</span>
            <input
              type="date"
              className={inputCls}
              value={dateTo}
              onChange={(event) => {
                setDateTo(event.target.value);
                setPage(1);
              }}
            />
          </label>
        </div>

        {notifications.isLoading ? (
          <LoadingRows rows={5} />
        ) : notifications.error ? (
          <ErrorBlock error={notifications.error} onRetry={() => void notifications.refetch()} />
        ) : items.length === 0 ? (
          <EmptyBlock
            title="No notifications"
            message="Notification events for your role will appear here."
            icon={<Bell className="h-5 w-5" />}
          />
        ) : (
          <ul className="space-y-2">
            {items.map((item) => (
              <li key={item.id}>
                <Link
                  to={targetFor(role, item.entity_type)}
                  onClick={() => {
                    if (!item.is_read) readOne.mutate(item.id);
                  }}
                  className={`flex gap-3 rounded-xl border p-3 transition-colors hover:bg-accent/40 ${
                    item.is_read
                      ? "border-border bg-secondary/30"
                      : "border-primary/30 bg-primary/5"
                  }`}
                >
                  <span
                    className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                      item.is_read ? "bg-muted" : "bg-primary"
                    }`}
                  />
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-semibold">
                        {item.title ?? titleize(item.event_type)}
                      </p>
                      <Badge
                        tone={
                          item.severity === "ERROR" || item.severity === "CRITICAL"
                            ? "danger"
                            : item.severity === "WARNING"
                              ? "warning"
                              : "info"
                        }
                      >
                        {titleize(item.severity)}
                      </Badge>
                      {item.resolved_at && <Badge tone="muted">Resolved</Badge>}
                    </div>
                    <p className="mt-1 text-sm text-muted-foreground">{item.body}</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {formatDateTime(item.created_at)}
                      {item.entity_type ? ` · ${titleize(item.entity_type)}` : ""}
                    </p>
                  </div>
                </Link>
              </li>
            ))}
          </ul>
        )}

        <div className="mt-4 flex items-center justify-between gap-3 text-sm text-muted-foreground">
          <span>
            Page {notifications.data?.meta.page ?? 1} of{" "}
            {Math.max(notifications.data?.meta.pages ?? 1, 1)} ·{" "}
            {notifications.data?.meta.total ?? 0} notifications
          </span>
          <div className="flex gap-2">
            <Button
              size="sm"
              variant="outline"
              onClick={() => setPage((value) => Math.max(1, value - 1))}
              disabled={page <= 1}
            >
              Previous
            </Button>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setPage((value) => value + 1)}
              disabled={page >= (notifications.data?.meta.pages ?? 1)}
            >
              Next
            </Button>
          </div>
        </div>
      </Panel>
    </div>
  );
}
