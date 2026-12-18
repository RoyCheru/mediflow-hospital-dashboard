import { createFileRoute, Link } from "@tanstack/react-router";
import { useQueries, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import {
  CalendarClock,
  CalendarOff,
  CheckCircle2,
  ClipboardList,
  ListOrdered,
  Search,
  Stethoscope,
  Users,
} from "lucide-react";
import { Badge, PageHeader, Panel, StatCard } from "@/components/kit";
import { ErrorBlock, LoadingRows } from "@/components/DataState";
import { PayerBadge } from "@/components/PayerBadge";
import { AwaitingReviewWidget } from "@/components/doctor/AwaitingReviewWidget";
import { CoveringForPanel } from "@/components/doctor/CoveringForPanel";
import { LabResultsWidget } from "@/components/doctor/LabResultsWidget";
import { MonitoringDueWidget } from "@/components/doctor/MonitoringDueWidget";
import { Button } from "@/components/ui/button";
import { clinicalKeys, getQueue, listMyVisits } from "@/lib/api/clinical";
import { doctorKeys, getMyAvailability, getMyStats } from "@/lib/api/doctor";
import { getAvailability, listAppointments, listPatients } from "@/lib/api/management";
import { listMyNotifications, notificationKeys } from "@/lib/api/notifications";
import { useAuth } from "@/lib/auth";
import {
  appointmentTimeShort,
  formatDate,
  formatDateTime,
  formatKshMinor,
  formatTime,
  hospitalTodayIso,
  initials,
  titleize,
} from "@/lib/format";
import { queueRefetchInterval } from "@/lib/queuePolling";
import { cn } from "@/lib/utils";

export const Route = createFileRoute("/doctor/")({
  head: () => ({
    meta: [
      { title: "Doctor Dashboard — MediFlow" },
      {
        name: "description",
        content:
          "Today's queue, patient search, schedule, recent consultations and personal stats for clinicians.",
      },
      { property: "og:title", content: "Doctor Dashboard — MediFlow" },
      {
        property: "og:description",
        content: "Today's queue, patient search, schedule and consultation stats for clinicians.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary" },
    ],
  }),
  component: DoctorDashboard,
});

const tip = {
  contentStyle: {
    background: "var(--popover)",
    border: "1px solid var(--border)",
    borderRadius: 12,
    color: "var(--foreground)",
  },
};

/** ISO date (YYYY-MM-DD) shifted by whole days. */
function shiftIso(iso: string, days: number): string {
  const date = new Date(`${iso}T12:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

/** 0 = Monday … 6 = Sunday, matching availability rules. */
function weekdayOf(iso: string): number {
  return (new Date(`${iso}T12:00:00Z`).getUTCDay() + 6) % 7;
}

function weekdayLabel(iso: string): string {
  return new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-KE", {
    weekday: "short",
    timeZone: "UTC",
  });
}

const shortTime = (value: string) => value.slice(0, 5);

function DoctorDashboard() {
  const { user } = useAuth();
  const today = hospitalTodayIso();
  const [query, setQuery] = useState("");
  const weekStart = shiftIso(today, -6);
  const weekDays = Array.from({ length: 7 }, (_, index) => shiftIso(weekStart, index));

  const queue = useQuery({
    queryKey: clinicalKeys.queue(today),
    queryFn: () => getQueue(),
    refetchInterval: queueRefetchInterval,
    refetchIntervalInBackground: false,
    staleTime: 10_000,
  });
  const completedToday = useQuery({
    queryKey: clinicalKeys.myVisits({ completed: "true", date: today, page_size: 1 }),
    queryFn: () => listMyVisits({ completed: "true", date: today, page_size: 1 }),
    staleTime: 30_000,
  });
  const openVisits = useQuery({
    queryKey: clinicalKeys.myVisits({ completed: "false", page_size: 1 }),
    queryFn: () => listMyVisits({ completed: "false", page_size: 1 }),
    staleTime: 30_000,
  });
  const recent = useQuery({
    queryKey: clinicalKeys.myVisits({ page_size: 5 }),
    queryFn: () => listMyVisits({ page_size: 5 }),
    staleTime: 30_000,
  });

  // My week: consultations per day and the week's totals.
  const weekVisits = useQueries({
    queries: weekDays.map((day) => ({
      queryKey: clinicalKeys.myVisits({ date: day, page_size: 1 }),
      queryFn: () => listMyVisits({ date: day, page_size: 1 }),
      staleTime: 60_000,
    })),
  });
  const weekChart = weekDays.map((day, index) => ({
    day: weekdayLabel(day),
    consultations: weekVisits[index]?.data?.meta.total ?? 0,
  }));
  const weekStats = useQuery({
    queryKey: doctorKeys.stats({ start_date: weekStart, end_date: today }),
    queryFn: () => getMyStats({ start_date: weekStart, end_date: today }),
    staleTime: 60_000,
  });

  // Quick patient search: the doctor's own patients, most recent first.
  const term = query.trim();
  const patientParams = term
    ? { q: term, page_size: 5, sort: "name" }
    : { page_size: 4, sort: "-created_at" };
  const patients = useQuery({
    queryKey: ["doctor", "patients", patientParams],
    queryFn: () => listPatients(patientParams),
    staleTime: 30_000,
  });

  // Schedule & availability.
  const availability = useQuery({
    queryKey: doctorKeys.availability,
    queryFn: getMyAvailability,
    staleTime: 60_000,
  });
  const todayRules = (availability.data?.rules ?? []).filter(
    (rule) => rule.is_active && rule.weekday === weekdayOf(today),
  );
  const doctorId = availability.data?.rules.find((rule) => rule.doctor_id)?.doctor_id ?? null;
  const slots = useQuery({
    queryKey: ["doctor", "open-slots", doctorId, today],
    queryFn: () => getAvailability(doctorId as string, today),
    enabled: Boolean(doctorId),
    staleTime: 60_000,
  });
  const now = Date.now();
  const nextOpen = (slots.data?.slots ?? [])
    .filter((slot) => slot.available && new Date(slot.start).getTime() > now)
    .slice(0, 4);
  const todaysAppointments = useQuery({
    queryKey: ["doctor", "appointments", { range: "today", page_size: 5 }],
    queryFn: () => listAppointments({ range: "today", sort: "scheduled_start", page_size: 5 }),
    staleTime: 30_000,
  });

  // External reports and scans uploaded for the doctor's patients (not lab results:
  // released lab results are in the Lab results widget).
  const results = useQuery({
    queryKey: notificationKeys.mine({ type: "attachment.uploaded", page_size: 4 }),
    queryFn: () => listMyNotifications({ type: "attachment.uploaded", page_size: 4 }),
    staleTime: 30_000,
  });
  const unreadResults = (results.data?.items ?? []).filter((item) => !item.is_read).length;

  const items = queue.data?.items ?? [];
  const waiting = items.filter((item) => item.status === "CHECKED_IN").length;
  const inConsultation = items.filter((item) => item.status === "IN_CONSULTATION").length;
  const count = (value: number | undefined) => (value === undefined ? "—" : String(value));

  return (
    <div className="space-y-6">
      <PageHeader
        title={`Habari, ${user?.first_name ?? "Doctor"} 👋`}
        subtitle={formatDate(today)}
        actions={
          <>
            <Button asChild variant="outline">
              <Link to="/doctor/availability">
                <CalendarClock /> Manage availability
              </Link>
            </Button>
            <Button asChild>
              <Link to="/doctor/queue">
                <ListOrdered /> Open queue
              </Link>
            </Button>
          </>
        }
      />

      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard
          tone="yellow"
          icon={Users}
          label="Waiting now"
          value={queue.data ? String(waiting) : "—"}
        />
        <StatCard
          tone="teal"
          icon={Stethoscope}
          label="In consultation"
          value={queue.data ? String(inConsultation) : "—"}
        />
        <StatCard
          tone="purple"
          icon={CheckCircle2}
          label="Completed today"
          value={count(completedToday.data?.meta.total)}
        />
        <StatCard
          tone="pink"
          icon={ClipboardList}
          label="Open visits"
          value={count(openVisits.data?.meta.total)}
        />
      </div>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="min-w-0 space-y-6">
          <Panel
            title="Today's queue"
            action={
              <Link
                to="/doctor/queue"
                className="text-sm font-semibold text-primary hover:underline"
              >
                Open queue
              </Link>
            }
          >
            {queue.isLoading ? (
              <LoadingRows rows={3} />
            ) : queue.error ? (
              <ErrorBlock error={queue.error} onRetry={() => void queue.refetch()} />
            ) : items.length === 0 ? (
              <p className="rounded-xl bg-secondary/60 p-6 text-center text-sm text-muted-foreground">
                No patients waiting.
              </p>
            ) : (
              <ol className="space-y-2">
                {items.slice(0, 5).map((item) => (
                  <li
                    key={item.id}
                    className={cn(
                      "flex flex-wrap items-center gap-3 rounded-xl border p-3",
                      item.status === "IN_CONSULTATION"
                        ? "border-primary/50 bg-primary/10"
                        : "border-border bg-secondary/40",
                    )}
                  >
                    <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-primary/15 text-sm font-bold text-primary">
                      {initials(item.patient_name)}
                    </span>
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <p className="truncate text-sm font-semibold">{item.patient_name}</p>
                        {item.urgency !== "ROUTINE" && (
                          <Badge tone={item.urgency === "EMERGENCY" ? "danger" : "warning"}>
                            {titleize(item.urgency)}
                          </Badge>
                        )}
                        <PayerBadge payer={item.payer} />
                      </div>
                      <p className="truncate text-xs text-muted-foreground">
                        {[item.service_name, appointmentTimeShort(item)]
                          .filter(Boolean)
                          .join(" · ")}
                      </p>
                    </div>
                    <Badge>{titleize(item.status)}</Badge>
                  </li>
                ))}
                {items.length > 5 && (
                  <li className="text-center text-xs text-muted-foreground">
                    {`+${items.length - 5} more in the queue`}
                  </li>
                )}
              </ol>
            )}
          </Panel>

          <Panel
            title="Recent consultations"
            action={
              <Link
                to="/doctor/consultations"
                className="text-sm font-semibold text-primary hover:underline"
              >
                View all
              </Link>
            }
          >
            {recent.isLoading ? (
              <LoadingRows rows={3} />
            ) : recent.error ? (
              <ErrorBlock error={recent.error} onRetry={() => void recent.refetch()} />
            ) : (recent.data?.items.length ?? 0) === 0 ? (
              <p className="rounded-xl bg-secondary/60 p-6 text-center text-sm text-muted-foreground">
                No consultations yet.
              </p>
            ) : (
              <ul className="space-y-2">
                {recent.data?.items.map((visit) => (
                  <li key={visit.id}>
                    <Link
                      to="/doctor/consultations/$visitId"
                      params={{ visitId: visit.id }}
                      className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-secondary/40 p-3 hover:bg-accent/50"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-sm font-semibold">{visit.patient_name}</p>
                        <p className="text-xs text-muted-foreground">
                          {[visit.patient_number, formatDateTime(visit.started_at)]
                            .filter(Boolean)
                            .join(" · ")}
                        </p>
                      </div>
                      <Badge tone={visit.completed_at ? "success" : "info"}>
                        {visit.completed_at ? "Completed" : "In progress"}
                      </Badge>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Panel>

          <Panel
            title="My week"
            action={
              <Link
                to="/doctor/reports"
                className="text-sm font-semibold text-primary hover:underline"
              >
                Reports
              </Link>
            }
          >
            <div className="h-56" aria-label="Consultations in the last 7 days">
              <ResponsiveContainer>
                <BarChart data={weekChart} margin={{ left: -12, right: 0, top: 6 }}>
                  <CartesianGrid stroke="var(--border)" strokeDasharray="3 3" vertical={false} />
                  <XAxis
                    dataKey="day"
                    tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: "var(--muted-foreground)", fontSize: 12 }}
                    axisLine={false}
                    tickLine={false}
                    allowDecimals={false}
                  />
                  <Tooltip {...tip} formatter={(value: number) => `${value} consultations`} />
                  <Bar
                    dataKey="consultations"
                    name="Consultations"
                    fill="var(--chart-1)"
                    radius={[6, 6, 0, 0]}
                    barSize={20}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="mt-3 grid grid-cols-3 gap-2 text-center">
              <div className="rounded-xl bg-secondary/60 p-2">
                <p className="text-xs text-muted-foreground">Patients seen</p>
                <p className="text-sm font-semibold">{count(weekStats.data?.patients_seen)}</p>
              </div>
              <div className="rounded-xl bg-secondary/60 p-2">
                <p className="text-xs text-muted-foreground">Avg. consultation</p>
                <p className="text-sm font-semibold">
                  {weekStats.data?.average_consultation_minutes != null
                    ? `${Math.round(weekStats.data.average_consultation_minutes)} min`
                    : "—"}
                </p>
              </div>
              <div className="rounded-xl bg-secondary/60 p-2">
                <p className="text-xs text-muted-foreground">Collected</p>
                <p className="text-sm font-semibold">
                  {weekStats.data ? formatKshMinor(weekStats.data.revenue_minor) : "—"}
                </p>
              </div>
            </div>
          </Panel>
        </div>

        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-1 xl:content-start">
          <Panel
            title="Quick patient search"
            action={
              <Link
                to="/doctor/patients"
                className="text-sm font-semibold text-primary hover:underline"
              >
                All patients
              </Link>
            }
          >
            <div className="relative">
              <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Name, patient number or phone"
                aria-label="Search my patients"
                className="h-11 w-full rounded-xl border border-input bg-transparent pl-10 pr-3 text-sm outline-none focus:ring-2 focus:ring-ring"
              />
            </div>
            <p className="mt-3 text-xs font-medium uppercase tracking-wider text-muted-foreground">
              {term ? "Search results" : "Recent patients"}
            </p>
            {patients.isLoading ? (
              <LoadingRows rows={3} className="mt-2" />
            ) : patients.error ? (
              <ErrorBlock error={patients.error} onRetry={() => void patients.refetch()} />
            ) : (
              <ul className="mt-2 space-y-2">
                {(patients.data?.items ?? []).map((patient) => {
                  const name = `${patient.first_name} ${patient.last_name}`;
                  return (
                    <li key={patient.id}>
                      <Link
                        to="/doctor/patients"
                        search={{ patient: patient.id }}
                        className="flex w-full items-center gap-3 rounded-xl bg-secondary/50 p-2.5 text-left transition-colors hover:bg-accent/60"
                      >
                        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-primary/15 text-xs font-bold text-primary">
                          {initials(name)}
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-semibold">{name}</span>
                          <span className="block truncate text-xs text-muted-foreground">
                            {[patient.patient_number, titleize(patient.sex)].join(" · ")}
                          </span>
                        </span>
                        {patient.allergies && patient.allergies.toLowerCase() !== "none" && (
                          <Badge tone="danger">Allergy</Badge>
                        )}
                      </Link>
                    </li>
                  );
                })}
                {(patients.data?.items.length ?? 0) === 0 && (
                  <li className="rounded-xl bg-secondary/50 p-4 text-center text-sm text-muted-foreground">
                    {term ? "No patients match your search." : "No patients yet."}
                  </li>
                )}
              </ul>
            )}
          </Panel>

          <Panel
            title="Schedule & availability"
            action={
              <Link
                to="/doctor/availability"
                className="text-sm font-semibold text-primary hover:underline"
              >
                Manage
              </Link>
            }
          >
            {availability.isLoading ? (
              <LoadingRows rows={3} />
            ) : availability.error ? (
              <ErrorBlock error={availability.error} onRetry={() => void availability.refetch()} />
            ) : (
              <>
                <div className="grid grid-cols-2 gap-2">
                  <div className="rounded-xl bg-secondary/60 p-3">
                    <p className="text-xs text-muted-foreground">Today's shift</p>
                    <p className="mt-0.5 text-sm font-semibold">
                      {todayRules.length
                        ? todayRules
                            .map(
                              (rule) => `${shortTime(rule.start_time)}–${shortTime(rule.end_time)}`,
                            )
                            .join(", ")
                        : "Not working today"}
                    </p>
                  </div>
                  <div className="rounded-xl bg-secondary/60 p-3">
                    <p className="text-xs text-muted-foreground">Slot length</p>
                    <p className="mt-0.5 text-sm font-semibold">
                      {todayRules[0] ? `${todayRules[0].slot_minutes} min` : "—"}
                    </p>
                  </div>
                </div>
                <div className="mt-3">
                  <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                    Next open slots today
                  </p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {nextOpen.length ? (
                      nextOpen.map((slot) => (
                        <span
                          key={slot.start}
                          className="rounded-lg bg-primary/15 px-2.5 py-1 text-xs font-semibold text-primary"
                        >
                          {formatTime(slot.start)}
                        </span>
                      ))
                    ) : (
                      <span className="text-xs text-muted-foreground">
                        No open slots left today.
                      </span>
                    )}
                  </div>
                </div>
              </>
            )}
            <div className="mt-4">
              <div className="flex items-center justify-between">
                <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
                  My appointments today
                </p>
                <Link
                  to="/doctor/appointments"
                  search={{ range: "today" }}
                  className="text-xs font-semibold text-primary hover:underline"
                >
                  See all
                </Link>
              </div>
              {todaysAppointments.isLoading ? (
                <LoadingRows rows={2} className="mt-2" />
              ) : (todaysAppointments.data?.items.length ?? 0) === 0 ? (
                <p className="mt-2 text-xs text-muted-foreground">No appointments today.</p>
              ) : (
                <ul className="mt-2 space-y-2">
                  {todaysAppointments.data?.items.map((item) => (
                    <li key={item.id} className="flex items-center gap-2 text-sm">
                      <span className="w-12 shrink-0 font-semibold text-primary">
                        {appointmentTimeShort(item)}
                      </span>
                      <span className="min-w-0 flex-1 truncate font-medium">
                        {item.patient_name ?? "Patient"}
                      </span>
                      <Badge>{titleize(item.status)}</Badge>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            {(availability.data?.exceptions.length ?? 0) > 0 && (
              <div className="mt-4 rounded-xl bg-warning/10 p-3">
                <p className="flex items-center gap-2 text-xs font-semibold text-warning">
                  <CalendarOff className="h-4 w-4" /> Upcoming time off and blocks
                </p>
                {availability.data?.exceptions.slice(0, 3).map((exception) => (
                  <p key={exception.id} className="mt-1 text-xs text-muted-foreground">
                    {formatDateTime(exception.start_at)} · {titleize(exception.kind)}
                    {exception.reason ? ` · ${exception.reason}` : ""}
                  </p>
                ))}
              </div>
            )}
          </Panel>

          <CoveringForPanel />
          <AwaitingReviewWidget />
          <LabResultsWidget />
          <MonitoringDueWidget />

          <Panel
            title="External reports and scans"
            action={
              unreadResults > 0 ? (
                <Badge tone="danger">{`${unreadResults} new`}</Badge>
              ) : (
                <Link
                  to="/doctor/notifications"
                  className="text-sm font-semibold text-primary hover:underline"
                >
                  Inbox
                </Link>
              )
            }
          >
            {results.isLoading ? (
              <LoadingRows rows={2} />
            ) : results.error ? (
              <ErrorBlock error={results.error} onRetry={() => void results.refetch()} />
            ) : (results.data?.items.length ?? 0) === 0 ? (
              <p className="rounded-xl bg-secondary/50 p-4 text-center text-sm text-muted-foreground">
                No new external reports or scans.
              </p>
            ) : (
              <ul className="space-y-2">
                {results.data?.items.map((result) => (
                  <li key={result.id} className="rounded-xl bg-secondary/50 p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold">
                          {result.title ?? "New upload"}
                        </p>
                        <p className="text-xs text-muted-foreground">{result.body}</p>
                      </div>
                      {!result.is_read && <Badge tone="info">New</Badge>}
                    </div>
                    <p className="mt-2 text-[11px] text-muted-foreground">
                      {formatDateTime(result.created_at)}
                    </p>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}
