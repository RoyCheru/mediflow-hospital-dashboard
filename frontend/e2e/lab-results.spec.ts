import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * LAB-10..14: the technician enters a critical potassium in the result grid
 * (flagged while typing) and submits; a senior technologist records who was
 * told and verifies and releases it; the ordering doctor sees the persistent
 * critical banner and the released result, and acknowledges it.
 *
 * Doctor dashboard: the "Lab results" widget, open in its own tab, shows the
 * result once released without a reload (and nothing before), and the encounter
 * bill lists the lab invoice separately from its own total.
 */

const API_URL = "http://localhost:5001/api/v1";
const PASSWORD = "LabUser12345!";
type Session = { access_token: string; refresh_token: string; user: { id: string } };

async function login(request: APIRequestContext, email: string, password: string) {
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok(), `login ${email}`).toBeTruthy();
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
  method: "get" | "post" | "patch" | "put",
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

async function labUser(request: APIRequestContext, admin: Session, role: string, suffix: string) {
  const email = `${role.toLowerCase()}.r${suffix}@mediflow.test`;
  await api(request, admin, "post", "/admin/users", {
    email,
    phone: `07${(Math.floor(Math.random() * 1e8) + "").padStart(8, "0")}`,
    password: PASSWORD,
    first_name: "Lab",
    last_name: role,
    role,
  });
  return login(request, email, PASSWORD);
}

test("critical result: entered, communicated, released and acknowledged", async ({
  browser,
  page,
  request,
}) => {
  test.setTimeout(600_000);
  const suffix = Date.now().toString().slice(-7);
  const code = `KR${suffix}`;
  const testName = `Potassium ${suffix}`;
  const admin = await login(request, "admin@mediflow.test", "Admin12345!");
  const doctor = await login(request, "doctor@mediflow.test", "Doctor12345!");
  const reception = await login(request, "reception@mediflow.test", "Reception12345!");
  const cashier = await login(request, "cashier@mediflow.test", "Cashier12345!");
  const manager = await labUser(request, admin, "LAB_MANAGER", suffix);
  const technician = await labUser(request, admin, "LAB_TECHNICIAN", suffix);
  const senior = await labUser(request, admin, "SENIOR_LAB_TECHNOLOGIST", suffix);

  // An approved, priced test with one numeric parameter and critical limits.
  const ref = await api<{
    departments: { id: string; code: string }[];
    specimen_types: { id: string; code: string }[];
  }>(request, manager, "get", "/lab/reference-data");
  const labTest = await api<{ id: string }>(request, manager, "post", "/lab/tests", {
    code,
    name: testName,
    department_id: ref.departments.find((item) => item.code === "BIOCHEM")!.id,
    specimen_type_id: ref.specimen_types.find((item) => item.code === "SERUM")!.id,
  });
  const parameter = await api<{ id: string }>(
    request,
    manager,
    "post",
    `/lab/tests/${labTest.id}/parameters`,
    { code: "k", name: "Potassium", unit: "mmol/L", decimals: 1 },
  );
  await api(request, manager, "post", `/lab/parameters/${parameter.id}/ranges`, {
    age_low_value: 0,
    age_high_value: null,
    low: 3.5,
    high: 5.1,
    critical_low: 2.5,
    critical_high: 6.5,
  });
  await api(request, manager, "post", `/lab/tests/${labTest.id}/submit`);
  await api(request, manager, "post", `/lab/tests/${labTest.id}/approve`);
  const departments = await api<{ items: { id: string }[] }>(request, admin, "get", "/departments");
  const service = await api<{ id: string }>(request, admin, "post", "/admin/services", {
    department_id: departments.items[0]!.id,
    name: `Lab potassium ${suffix}`,
    code: `LABK${suffix}`,
    amount_minor: 30000,
  });
  await api(request, admin, "put", `/lab/tests/${labTest.id}/billing`, { service_id: service.id });

  // A visit, a signed and paid order, and a sample in processing (phase 2 flow).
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
  const patientName = `Res${suffix}`;
  const walkIn = await api<{ id: string }>(request, reception, "post", "/appointments/walk-in", {
    doctor_id: doctors.items.find((item) => item.user_id === doctor.user.id)?.id,
    service_id: services.items.find((item) => item.code === "CONS-GEN")?.id,
    patient: {
      first_name: "Result",
      last_name: patientName,
      date_of_birth: "1975-05-05",
      sex: "MALE",
      phone: `07${Date.now().toString().slice(-8)}`,
    },
  });
  const visit = await api<{ id: string }>(
    request,
    doctor,
    "post",
    `/appointments/${walkIn.id}/visits`,
    { presenting_complaint: "Weakness" },
  );
  const draft = await api<{ id: string }>(request, doctor, "post", "/lab/orders", {
    visit_id: visit.id,
    priority: "stat",
    items: [{ kind: "test", id: labTest.id }],
  });
  const encounter = await api<{ total_minor: number }>(
    request,
    doctor,
    "get",
    `/visits/${visit.id}/invoice`,
  );
  const order = await api<{
    invoice: { id: string; invoice_number: string; total_minor: number };
    specimens: { id: string }[];
  }>(request, doctor, "post", `/lab/orders/${draft.id}/sign`);
  await api(request, cashier, "post", `/invoices/${order.invoice.id}/transactions`, {
    method: "CASH",
    amount_minor: order.invoice.total_minor,
    tendered_minor: order.invoice.total_minor,
  });
  for (const step of ["collect", "receive", "process"]) {
    await api(request, technician, "post", `/lab/specimens/${order.specimens[0]!.id}/${step}`);
  }

  // Before release the doctor sees the state only.
  await signIn(page, doctor);
  await page.goto(`/doctor/consultations/${visit.id}`);
  const orders = page.getByRole("list", { name: "Lab orders" });
  await expect(orders).toContainText(testName, { timeout: 90_000 });
  await expect(orders).toContainText("In lab");
  await expect(page.getByRole("table", { name: `Results for ${testName}` })).toHaveCount(0);
  // The encounter bill lists the lab invoice separately; its own total leaves it out.
  const labInvoices = page.getByRole("region", { name: "Lab invoices" });
  await expect(labInvoices).toContainText(order.invoice.invoice_number);
  await expect(page.getByText("Encounter bill total", { exact: true })).toBeVisible();
  const billTotal = (await page.getByLabel("Bill total").textContent()) ?? "";
  expect(Math.round(Number(billTotal.replace(/[^\d.]/g, "")) * 100)).toBe(encounter.total_minor);

  // The doctor's dashboard stays open in its own tab: nothing for this patient yet.
  const dashboard = await browser.newPage({ baseURL: new URL(page.url()).origin });
  await signIn(dashboard, doctor);
  await dashboard.goto("/doctor");
  const widget = dashboard.getByRole("list", { name: "Released lab results" });
  const row = dashboard.getByRole("link", { name: new RegExp(`Lab results for .*${patientName}`) });
  await expect(
    dashboard.getByText(/No released lab results yet|Released lab results/).first(),
  ).toBeVisible({ timeout: 90_000 });
  await expect(row).toHaveCount(0);

  // 1. The technician enters a critical value; the flag shows while typing.
  await signIn(page, technician);
  await page.goto("/lab/worklist");
  await page.getByRole("tab", { name: "Sample Processing" }).click();
  await page
    .getByRole("link", { name: `Enter results for ${testName}` })
    .click({ timeout: 90_000 });
  const value = page.getByLabel("Potassium value");
  await value.fill("7.2");
  await expect(page.getByLabel("Potassium flag")).toContainText("Critical high");
  await value.press("Enter");
  await expect(page.getByText("Saving…")).toHaveCount(0, { timeout: 30_000 });
  await page.getByRole("button", { name: "Submit for verification" }).click();
  await expect(page.getByText(/entry is now locked/i)).toBeVisible({ timeout: 30_000 });
  await expect(value).toBeDisabled();

  // 2. The senior technologist: flagged in the queue, blocked until communicated.
  await signIn(page, senior);
  await page.goto("/lab/worklist");
  await page.getByRole("tab", { name: "Verification Queue" }).click();
  const queue = page.getByRole("table", { name: "Verification queue" });
  const queued = queue.getByRole("row").filter({ hasText: patientName });
  await expect(queued).toContainText("Critical", { timeout: 90_000 });
  await expect(queued).toContainText("Communication not recorded");
  await queued.getByRole("link", { name: "Open" }).click();
  const release = page.getByRole("button", { name: "Verify and release" });
  await expect(release).toBeDisabled({ timeout: 60_000 });
  await page.getByLabel("Who was told").fill("Dr Demo");
  await page.getByLabel("Read-back confirmed").selectOption("yes");
  await page.getByRole("button", { name: "Record communication" }).click();
  await expect(page.getByRole("list", { name: "Communication records" })).toContainText(
    "read-back confirmed",
    { timeout: 30_000 },
  );
  await expect(release).toBeEnabled();
  await release.click();
  await expect(page.getByText(/verified and released/i).first()).toBeVisible({ timeout: 30_000 });

  // The open dashboard picks the release up without a reload (poll or notification).
  await dashboard.bringToFront();
  await expect(row).toBeVisible({ timeout: 90_000 });
  await expect(widget).toContainText(testName);
  await expect(row).toContainText("1 critical");
  await expect(row).toContainText("Critical, unacknowledged");
  await expect(row).toHaveAttribute("href", new RegExp(`/doctor/consultations/${visit.id}#`));
  await page.bringToFront();

  // 3. The doctor: persistent banner, the released result, then acknowledgment.
  await signIn(page, doctor);
  // The banner is in the doctor layout, so it shows on every doctor page.
  await page.goto(`/doctor/consultations/${visit.id}`);
  const banner = page.getByRole("alert", { name: "Critical lab results" });
  await expect(banner).toContainText(patientName, { timeout: 180_000 });
  // Other unacknowledged alerts of the same doctor may be listed too.
  await expect(banner.locator(`a[href="/doctor/consultations/${visit.id}"]`)).toBeVisible();

  const results = page.getByRole("table", { name: `Results for ${testName}` });
  await expect(results).toContainText("7.2", { timeout: 60_000 });
  await expect(results).toContainText("Critical high");
  await orders.getByRole("button", { name: "Acknowledge" }).click();
  await page
    .getByRole("dialog", { name: "Acknowledge critical result" })
    .getByRole("button", { name: "Acknowledge" })
    .click();
  await expect(page.getByText(/Critical result acknowledged by/)).toBeVisible({
    timeout: 30_000,
  });
  await expect(banner.filter({ hasText: patientName })).toHaveCount(0);
  // The dashboard marker clears too, still without a reload.
  await dashboard.bringToFront();
  await expect(row).not.toContainText("Critical, unacknowledged", { timeout: 90_000 });
  await dashboard.close();

  // The external message to the doctor carries no test name and no value.
  const notes = await api<{ items: { event_type: string; body: string }[] }>(
    request,
    doctor,
    "get",
    "/notifications",
  );
  const critical = notes.items.find((item) => item.event_type === "lab.critical_result");
  expect(critical).toBeTruthy();
  expect(critical?.body).not.toContain(testName);
  expect(critical?.body).not.toContain("7.2");
});
