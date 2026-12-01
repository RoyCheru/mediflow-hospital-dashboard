import { execFileSync } from "node:child_process";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * APT-11 to APT-13: today's schedule is reachable from the dashboard, a past-due
 * appointment becomes a no-show after the grace period, and reception overrides
 * it with a reason; the audit log and the status timeline record both changes.
 *
 * The no-show job runs through `flask mark-no-shows --now ...` (a controllable
 * clock) against the same database as the E2E backend. Set E2E_DATABASE_URL when
 * the backend is not the default SQLite one started by playwright.config.ts.
 */

const API_URL = "http://localhost:5001/api/v1";
const DATABASE_URL = process.env.E2E_DATABASE_URL ?? "sqlite+pysqlite:////tmp/mediflow-e2e.db";
const BACKEND = "../backend";

const ROLES = {
  admin: ["admin@mediflow.test", "Admin12345!"],
  reception: ["reception@mediflow.test", "Reception12345!"],
} as const;

type Session = { access_token: string; refresh_token: string; user: { id: string } };

async function login(request: APIRequestContext, role: keyof typeof ROLES) {
  const [email, password] = ROLES[role];
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).data as Session;
}

async function signIn(page: Page, request: APIRequestContext, role: keyof typeof ROLES) {
  const session = await login(request, role);
  await page.evaluate(() => window.localStorage.clear()).catch(() => undefined);
  await page.addInitScript((tokens) => {
    window.localStorage.setItem("mediflow.access_token", tokens.access_token);
    window.localStorage.setItem("mediflow.refresh_token", tokens.refresh_token);
    window.localStorage.setItem("mediflow.user", JSON.stringify(tokens.user));
  }, session);
  return session;
}

function backend(args: string[]): string {
  return execFileSync(".venv/bin/python", args, {
    cwd: BACKEND,
    env: { ...process.env, DATABASE_URL, FLASK_APP: "wsgi" },
    encoding: "utf8",
  });
}

function pastDueToday(lastName: string) {
  const output = backend(["-m", "tests.e2e_fixtures", "past-due-today", lastName]);
  return JSON.parse(output.trim().split("\n").pop() ?? "{}") as {
    appointment_id: string;
    patient_name: string;
    slot: string;
  };
}

function runNoShowJob(now: Date) {
  return backend(["-m", "flask", "mark-no-shows", "--now", now.toISOString()]);
}

test("today's schedule, automatic no-show and an audited override", async ({ page, request }) => {
  // Two Python processes (fixture and job) start on the way, so allow for slow machines.
  test.setTimeout(600_000);
  const lastName = `Today${Date.now().toString().slice(-7)}`;
  const fixture = pastDueToday(lastName);
  const row = () => page.getByRole("row").filter({ hasText: fixture.patient_name });

  // 1. Admin follows the dashboard widget to Today and sees the unarrived patient.
  await signIn(page, request, "admin");
  await page.goto("/admin");
  await expect(page.getByRole("heading", { name: "Today's schedule" })).toBeVisible({
    timeout: 90_000,
  });
  await expect(page.getByLabel("Today by status")).toContainText(/\d+ scheduled/);
  // The widget lists the first rows of the day; the counts cover all of it.
  await page.getByRole("link", { name: "See all", exact: true }).click();
  await expect(page).toHaveURL(/\/admin\/appointments\?.*range=today/);
  await expect(page.getByRole("button", { name: "Today", pressed: true })).toBeVisible();
  await expect(page.getByText(/All Appointments · Today · \d+ appointments?/)).toBeVisible();
  await expect(row().getByText("Scheduled", { exact: true })).toBeVisible();

  // The Live Queue stays about checked-in patients only.
  await page.getByRole("link", { name: /^Live Queue/ }).click();
  await expect(page.getByRole("heading", { name: "Live Queue" })).toBeVisible();
  await expect(page.getByText(fixture.patient_name)).toHaveCount(0);

  // All dates is one click away.
  await page.getByRole("link", { name: "All Appointments" }).click();
  await page.getByRole("button", { name: "All dates" }).click();
  await expect(page).toHaveURL(/range=all/);
  await expect(page.getByText(/All Appointments · All dates · \d+ appointments/)).toBeVisible();

  // 2. Admin lowers the grace period; the job (with a clock past slot + grace) marks it.
  await page.goto("/admin/settings");
  await page.getByRole("button", { name: "Appointment rules" }).click();
  const rules = page.getByRole("form", { name: "Appointment rules" });
  await rules.getByLabel("Grace period (minutes)").fill("4");
  await rules.getByRole("button", { name: "Save appointment rules" }).click();
  await expect(rules.getByRole("alert")).toContainText("from 5 to 240");
  await rules.getByLabel("Grace period (minutes)").fill("5");
  await rules.getByRole("button", { name: "Save appointment rules" }).click();
  await expect(page.getByText(/Appointment rules saved/)).toBeVisible();

  const slot = new Date(fixture.slot);
  const later = new Date(Math.max(Date.now(), slot.getTime() + 5 * 60_000));
  expect(runNoShowJob(later)).toContain(fixture.appointment_id);

  await page.goto("/admin/appointments?tab=all&range=today");
  await expect(row().getByText("No Show", { exact: true })).toBeVisible({ timeout: 90_000 });

  // 3. Reception overrides it: a reason is required; then the patient joins the queue.
  await signIn(page, request, "reception");
  await page.goto("/receptionist/appointments");
  await expect(page.getByRole("button", { name: "Today", pressed: true })).toBeVisible({
    timeout: 90_000,
  });
  await row().getByRole("button", { name: "Override no-show" }).click();
  const dialog = page.getByRole("form", { name: "Override no-show" });
  await expect(dialog.getByLabel("Change to")).toHaveValue("CHECKED_IN");
  await expect(dialog.getByRole("option", { name: "Restore to scheduled" })).toHaveCount(0);
  await page.getByRole("button", { name: "Override", exact: true }).click();
  await expect(dialog.getByRole("alert")).toContainText("at least 10 characters");
  await dialog.getByLabel("Reason (required)").fill("Arrived late after a traffic delay");
  await page.getByRole("button", { name: "Override", exact: true }).click();
  await expect(page.getByText(/checked in after a no-show/)).toBeVisible();
  await expect(row().getByText("Checked In", { exact: true })).toBeVisible();

  await page.goto("/receptionist/queue");
  await expect(page.getByRole("listitem", { name: fixture.patient_name })).toBeVisible({
    timeout: 90_000,
  });

  // Reception has no Appointment rules settings, and the API refuses them.
  await page.goto("/receptionist/settings");
  await expect(page.getByText("Appointment rules")).toHaveCount(0);
  const reception = await login(request, "reception");
  const refused = await request.get(`${API_URL}/admin/appointment-settings`, {
    headers: { Authorization: `Bearer ${reception.access_token}` },
  });
  expect(refused.status()).toBe(403);

  // 4. Admin sees both changes in the timeline and in the audit log.
  await signIn(page, request, "admin");
  await page.goto("/admin/appointments?tab=all&range=today");
  await row().getByRole("button", { name: "View" }).click();
  const timeline = page.getByRole("region", { name: "Status timeline" });
  await expect(timeline.getByText("System (automatic no-show)")).toBeVisible();
  await expect(timeline.getByText("Reason: Arrived late after a traffic delay")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.goto("/admin/audit-log");
  const actionFilter = page.getByPlaceholder("Filter action e.g. invoice.create");
  for (const action of ["appointment.no_show_auto", "appointment.no_show_override"]) {
    await actionFilter.fill(action);
    await expect(
      page.getByRole("row").filter({ hasText: fixture.appointment_id.slice(0, 12) }),
    ).toHaveCount(1, { timeout: 30_000 });
  }

  // Put the default back for the other specs.
  const admin = await login(request, "admin");
  const reset = await request.patch(`${API_URL}/admin/appointment-settings`, {
    headers: { Authorization: `Bearer ${admin.access_token}` },
    data: { no_show_grace_minutes: 30 },
  });
  expect(reset.ok()).toBeTruthy();
});
