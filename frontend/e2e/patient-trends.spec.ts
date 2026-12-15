import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/** TRD-1..TRD-10: conditions, observations, panel approval, cards, chart, table and dashboard due list. */

const API_URL = "http://localhost:5001/api/v1";
type Session = { access_token: string; refresh_token: string; user: { id: string; role: string } };

async function login(request: APIRequestContext, email: string, password: string) {
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok(), `login ${email}: ${await response.text()}`).toBeTruthy();
  return (await response.json()).data as Session;
}

async function signIn(page: Page, session: Session) {
  await page.evaluate(() => window.localStorage.clear()).catch(() => undefined);
  await page.addInitScript((tokens) => {
    window.localStorage.setItem("mediflow.access_token", tokens.access_token);
    window.localStorage.setItem("mediflow.refresh_token", tokens.refresh_token);
    window.localStorage.setItem("mediflow.user", JSON.stringify(tokens.user));
  }, session);
}

async function api<T>(
  request: APIRequestContext,
  session: Session,
  method: "get" | "post" | "patch",
  path: string,
  data?: unknown,
) {
  const response = await request[method](`${API_URL}${path}`, {
    headers: { Authorization: `Bearer ${session.access_token}` },
    ...(data === undefined ? {} : { data }),
  });
  const body = await response.json();
  expect(response.status(), `${method} ${path}: ${JSON.stringify(body)}`).toBeLessThan(300);
  return body.data as T;
}

test("doctor health trends: card, chart, table and monitoring due", async ({ page, request }) => {
  test.setTimeout(300_000);
  const suffix = Date.now().toString().slice(-6);
  const admin = await login(request, "admin@mediflow.test", "Admin12345!");
  const doctor = await login(request, "doctor@mediflow.test", "Doctor12345!");
  const reception = await login(request, "reception@mediflow.test", "Reception12345!");

  const doctors = await api<{ items: { id: string; user_id: string }[] }>(
    request,
    reception,
    "get",
    "/doctors",
  );
  const services = await api<{ items: { id: string; code: string }[] }>(
    request,
    reception,
    "get",
    "/services",
  );
  const walkIn = await api<{ id: string; patient_id: string }>(
    request,
    reception,
    "post",
    "/appointments/walk-in",
    {
      doctor_id: doctors.items.find((item) => item.user_id === doctor.user.id)?.id,
      service_id: services.items.find((item) => item.code === "CONS-GEN")?.id,
      patient: {
        first_name: "Trend",
        last_name: `Patient${suffix}`,
        date_of_birth: "1980-02-02",
        sex: "FEMALE",
        phone: `07${Date.now().toString().slice(-8)}`,
      },
    },
  );
  await api(request, doctor, "post", `/appointments/${walkIn.id}/visits`, {
    presenting_complaint: "Diabetes review",
  });
  await api(request, doctor, "post", `/patients/${walkIn.patient_id}/conditions`, {
    name: "Type 2 diabetes",
    code: "E11",
    onset_date: "2024-01-01",
  });
  const panel = await api<{ id: string }>(request, admin, "post", "/admin/monitoring-panels", {
    code: `TREND${suffix}`,
    name: `Trend panel ${suffix}`,
    condition_code: "E11",
    condition_name: "Type 2 diabetes",
    source_note: "Test panel approved by an admin with a typed clinician confirmation.",
    items: [
      {
        measurement_code: "HBA1C",
        display_name: "HbA1c",
        unit: "%",
        better_direction: "lower",
        target_low: 4,
        target_high: 7,
        interval_at_target_days: 30,
        interval_not_at_target_days: 14,
        meaningful_change_threshold: 0.5,
        threshold_unit: "%",
        source_note: "Test configuration only.",
      },
    ],
  });
  await api(request, admin, "post", `/admin/monitoring-panels/${panel.id}/approve`, {
    clinician_confirmed: "Reviewed by a clinician",
  });
  for (const [value, observed] of [
    [7.0, "2026-01-01T09:00:00Z"],
    [6.0, "2026-02-01T09:00:00Z"],
  ] as const) {
    await api(request, doctor, "post", `/patients/${walkIn.patient_id}/observations`, {
      measurement_code: "HBA1C",
      display_name: "HbA1c",
      value,
      unit: "%",
      observed_at: observed,
      source: "external",
      source_label: "Outside laboratory",
    });
  }

  await signIn(page, doctor);
  await page.goto(`/doctor/patients?patient=${walkIn.patient_id}`);
  const record = page.getByRole("dialog");
  await expect(record.getByRole("tab", { name: "Health trends" })).toBeVisible({
    timeout: 90_000,
  });
  await record.getByRole("tab", { name: "Health trends" }).click();
  await expect(record.getByText("HbA1c").first()).toBeVisible({ timeout: 90_000 });
  await expect(record.getByText("Improving")).toBeVisible();
  await expect(record.getByText("At target")).toBeVisible();
  await record.getByRole("button", { name: /HbA1c/ }).click();
  await expect(record.locator(".recharts-wrapper")).toBeVisible();
  await record.getByRole("button", { name: "Table view" }).click();
  await expect(record.getByLabel("Health trends table")).toContainText("HbA1c");
  await expect(record.getByLabel("Health trends table")).toContainText("2026");

  await page.goto("/doctor");
  const due = page
    .getByRole("region", { name: "Monitoring due" })
    .or(page.getByText("Monitoring due"));
  await expect(due.first()).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("list", { name: "Overdue monitoring" })).toContainText("HbA1c");
});
