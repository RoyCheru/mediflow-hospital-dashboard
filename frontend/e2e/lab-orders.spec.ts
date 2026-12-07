import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * LAB-6..9, LAB-18: a doctor orders a STAT test from the consultation; the
 * order is locked in the lab worklist until the cashier takes payment; the
 * technician collects (accession ID and label), receives, processes, then
 * rejects the sample, which creates a recollection and notifies the doctor.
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
  const email = `${role.toLowerCase()}.o${suffix}@mediflow.test`;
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

test("STAT lab order: locked until paid, collected, processed, rejected and recollected", async ({
  page,
  request,
}) => {
  test.setTimeout(600_000);
  const suffix = Date.now().toString().slice(-7);
  const code = `GLU${suffix}`;
  const admin = await login(request, "admin@mediflow.test", "Admin12345!");
  const doctor = await login(request, "doctor@mediflow.test", "Doctor12345!");
  const reception = await login(request, "reception@mediflow.test", "Reception12345!");
  const cashier = await login(request, "cashier@mediflow.test", "Cashier12345!");
  const manager = await labUser(request, admin, "LAB_MANAGER", suffix);
  const technician = await labUser(request, admin, "LAB_TECHNICIAN", suffix);

  // An approved test, billed through a priced service (admin links it).
  const ref = await api<{
    departments: { id: string; code: string }[];
    specimen_types: { id: string; code: string }[];
  }>(request, manager, "get", "/lab/reference-data");
  const labTest = await api<{ id: string }>(request, manager, "post", "/lab/tests", {
    code,
    name: `Glucose ${suffix}`,
    department_id: ref.departments.find((item) => item.code === "BIOCHEM")!.id,
    specimen_type_id: ref.specimen_types.find((item) => item.code === "SERUM")!.id,
  });
  await api(request, manager, "post", `/lab/tests/${labTest.id}/parameters`, {
    code: "res",
    name: "Result",
    result_type: "text",
  });
  await api(request, manager, "post", `/lab/tests/${labTest.id}/submit`);
  await api(request, manager, "post", `/lab/tests/${labTest.id}/approve`);
  const departments = await api<{ items: { id: string }[] }>(request, admin, "get", "/departments");
  const service = await api<{ id: string }>(request, admin, "post", "/admin/services", {
    department_id: departments.items[0]!.id,
    name: `Lab glucose ${suffix}`,
    code: `LABG${suffix}`,
    amount_minor: 45000,
  });
  await api(request, admin, "put", `/lab/tests/${labTest.id}/billing`, { service_id: service.id });

  // A walk-in visit with the demo doctor.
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
  const patientName = `Lab${suffix}`;
  const walkIn = await api<{ id: string }>(request, reception, "post", "/appointments/walk-in", {
    doctor_id: doctors.items.find((item) => item.user_id === doctor.user.id)?.id,
    service_id: services.items.find((item) => item.code === "CONS-GEN")?.id,
    patient: {
      first_name: "Order",
      last_name: patientName,
      date_of_birth: "1980-03-03",
      sex: "FEMALE",
      phone: `07${Date.now().toString().slice(-8)}`,
    },
  });
  const visit = await api<{ id: string }>(
    request,
    doctor,
    "post",
    `/appointments/${walkIn.id}/visits`,
    { presenting_complaint: "Thirst and fatigue" },
  );

  // 1. The doctor orders it as STAT from the consultation.
  await signIn(page, doctor);
  await page.goto(`/doctor/consultations/${visit.id}`);
  await page.getByRole("button", { name: "Order lab tests" }).click({ timeout: 90_000 });
  const dialog = page.getByRole("dialog", { name: "Order lab tests" });
  await dialog.getByLabel("Search lab tests").fill(code);
  await dialog.getByRole("button", { name: `Add Glucose ${suffix}` }).click();
  await dialog.getByRole("checkbox").check();
  await dialog.getByRole("button", { name: /Sign order/ }).click();
  const orders = page.getByRole("list", { name: "Lab orders" });
  await expect(orders).toContainText(`Glucose ${suffix}`, { timeout: 60_000 });
  await expect(orders).toContainText("STAT");
  await expect(orders).toContainText("Locked: Awaiting payment");
  // UAT UI-1: the lab invoice shows shillings (45000 minor units = Ksh 450), not cents.
  await expect(orders).toContainText(/Lab invoice INV-\S+ · Ksh\s?450 · Finalized/);
  await expect(orders).not.toContainText("45,000");

  // 2. The technician sees it locked in the worklist.
  await signIn(page, technician);
  await page.goto("/lab/worklist");
  const incoming = page.getByRole("list", { name: "Incoming orders" });
  const row = incoming.getByRole("listitem").filter({ hasText: patientName }).first();
  await expect(row).toContainText("Awaiting payment", { timeout: 90_000 });
  await expect(row.getByRole("button", { name: "Collect sample" })).toBeDisabled();

  // 3. The cashier takes payment: clearance updates with it.
  const mine = await api<{ items: { id: string; invoice: { id: string; total_minor: number } }[] }>(
    request,
    doctor,
    "get",
    `/lab/orders?visit_id=${visit.id}`,
  );
  const invoice = mine.items[0]!.invoice;
  await api(request, cashier, "post", `/invoices/${invoice.id}/transactions`, {
    method: "CASH",
    amount_minor: invoice.total_minor,
    tendered_minor: invoice.total_minor,
  });

  // 4. Collect: accession ID and label.
  await page.reload();
  await expect(row.getByRole("button", { name: "Collect sample" })).toBeEnabled({
    timeout: 90_000,
  });
  await row.getByRole("button", { name: "Collect sample" }).click();
  const label = page.getByLabel("Label", { exact: true });
  await expect(label).toContainText(/LAB-\d{8}-\d{4}/, { timeout: 60_000 });
  await expect(label).toContainText(patientName);
  await page
    .getByRole("dialog", { name: "Specimen label" })
    .getByRole("button", { name: "Close", exact: true })
    .click();

  // 5. Sample processing: received, in processing, then rejected.
  await page.getByRole("tab", { name: "Sample Processing" }).click();
  const table = page.getByRole("table", { name: "Sample processing" });
  const sample = table.getByRole("row").filter({ hasText: patientName });
  await sample.getByRole("button", { name: "Mark received" }).click();
  await sample.getByRole("button", { name: "Mark in processing" }).click({ timeout: 60_000 });
  await expect(sample).toContainText("In processing");
  await sample.getByRole("button", { name: "Reject" }).click();
  const reject = page.getByRole("dialog", { name: /Reject LAB-/ });
  await reject.getByLabel("Rejection reason").selectOption("hemolyzed");
  await reject.getByRole("button", { name: "Reject sample" }).click();
  await expect(page.getByText(/recollection requested/i).first()).toBeVisible();

  // 6. The recollection waits in Incoming Orders; the doctor was notified.
  await page.getByRole("tab", { name: "Incoming Orders" }).click();
  await expect(
    incoming.getByRole("listitem").filter({ hasText: patientName }).first(),
  ).toContainText("Recollection requested", { timeout: 60_000 });
  const notes = await api<{ items: { event_type: string; body: string }[] }>(
    request,
    doctor,
    "get",
    "/notifications",
  );
  const rejected = notes.items.find((item) => item.event_type === "lab.sample_rejected");
  expect(rejected?.body).toContain("Hemolyzed");
  expect(rejected?.body).not.toContain(`Glucose ${suffix}`);

  // 7. Billing views label the invoice as a lab order.
  const billed = await api<{ invoice_kind: string }>(
    request,
    cashier,
    "get",
    `/invoices/${invoice.id}`,
  );
  expect(billed.invoice_kind).toBe("lab_order");
});
