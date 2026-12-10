import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * LAB-15..LAB-17: release a report, review/share it with the patient, amend it,
 * and confirm the patient sees the current amended report plus the superseded
 * earlier version.
 */

const API_URL = "http://localhost:5001/api/v1";
const PASSWORD = "LabUser12345!";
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

async function staffUser(request: APIRequestContext, admin: Session, role: string, suffix: string) {
  const email = `${role.toLowerCase()}.p4${suffix}@mediflow.test`;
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

test("report, doctor sharing, patient view and amendment", async ({ page, request }) => {
  test.setTimeout(600_000);
  const suffix = Date.now().toString().slice(-7);
  const code = `P4${suffix}`;
  const testName = `Phase four potassium ${suffix}`;
  const admin = await login(request, "admin@mediflow.test", "Admin12345!");
  const doctor = await login(request, "doctor@mediflow.test", "Doctor12345!");
  const reception = await login(request, "reception@mediflow.test", "Reception12345!");
  const cashier = await login(request, "cashier@mediflow.test", "Cashier12345!");
  const manager = await login(request, "labmanager@mediflow.test", "LabManager12345!");
  const technician = await login(request, "labtech@mediflow.test", "LabTech12345!");
  const senior = await login(request, "senior.lab@mediflow.test", "SeniorLab12345!");
  const senior2 = await staffUser(request, admin, "SENIOR_LAB_TECHNOLOGIST", suffix);

  await api(request, admin, "patch", "/admin/hospital-profile", {
    name: "E2E Hospital",
    address: "1 Test Road",
    phone: "0700000000",
    email: "lab@example.test",
  });

  // Patient with a portal account, registered and verified.
  const patientEmail = `phase4-${suffix}@example.com`;
  const patientPhone = `07${Date.now().toString().slice(-8)}`;
  const registration = await api<{
    id: string;
    verification_token: string;
  }>(request, admin, "post", "/patients/self-registration", {
    email: patientEmail,
    phone: patientPhone,
    password: "Phase4Patient123!",
    first_name: "Phase",
    last_name: `Four${suffix}`,
    date_of_birth: "1995-05-05",
    sex: "FEMALE",
    whatsapp_consent: true,
    email_consent: true,
  });
  await api(request, admin, "post", "/auth/verify", {
    token: registration.verification_token,
  });
  const patient = await login(request, patientEmail, "Phase4Patient123!");

  // Approved and priced test.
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
    name: `Lab phase four ${suffix}`,
    code: `LABP4${suffix}`,
    amount_minor: 30000,
  });
  await api(request, admin, "put", `/lab/tests/${labTest.id}/billing`, {
    service_id: service.id,
  });

  // Walk-in for the registered patient, visit, signed/paid lab order.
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
  const walkIn = await api<{ id: string }>(request, reception, "post", "/appointments/walk-in", {
    doctor_id: doctors.items.find((item) => item.user_id === doctor.user.id)?.id,
    service_id: services.items.find((item) => item.code === "CONS-GEN")?.id,
    patient_id: registration.id,
  });
  const visit = await api<{ id: string }>(
    request,
    doctor,
    "post",
    `/appointments/${walkIn.id}/visits`,
    { presenting_complaint: "Routine check" },
  );
  const draft = await api<{ id: string }>(request, doctor, "post", "/lab/orders", {
    visit_id: visit.id,
    priority: "routine",
    items: [{ kind: "test", id: labTest.id }],
  });
  const order = await api<{
    id: string;
    reference: string;
    invoice: { id: string; invoice_number: string; total_minor: number };
    specimens: { id: string }[];
    items: { id: string }[];
  }>(request, doctor, "post", `/lab/orders/${draft.id}/sign`);
  await api(request, cashier, "post", `/invoices/${order.invoice.id}/transactions`, {
    method: "CASH",
    amount_minor: order.invoice.total_minor,
    tendered_minor: order.invoice.total_minor,
  });
  for (const step of ["collect", "receive", "process"]) {
    await api(request, technician, "post", `/lab/specimens/${order.specimens[0]!.id}/${step}`);
  }
  const itemId = order.items[0]!.id;
  await api(request, technician, "put", `/lab/items/${itemId}/results`, {
    results: [{ code: "k", value: 4.2 }],
  });
  await api(request, technician, "post", `/lab/items/${itemId}/submit`);
  await api(request, senior, "post", `/lab/items/${itemId}/verify`);
  const report = await api<{ id: string; reference: string; version_number: number }>(
    request,
    doctor,
    "get",
    `/lab/orders/${order.id}/report`,
  );

  // Lab: Completed and Reports now offers PDF, Print and Amend.
  await signIn(page, senior);
  await page.goto("/lab/worklist");
  await page.getByRole("tab", { name: "Completed and Reports" }).click();
  const completed = page.getByRole("row").filter({ hasText: testName });
  await expect(completed).toContainText(report.reference, { timeout: 90_000 });
  await expect(completed.getByRole("button", { name: "PDF" })).toBeEnabled();
  await expect(completed.getByRole("button", { name: "Print" })).toBeEnabled();

  // Doctor: review and share with the patient.
  await signIn(page, doctor);
  await page.goto(`/doctor/consultations/${visit.id}`);
  await expect(page.getByRole("list", { name: "Lab orders" })).toContainText(testName, {
    timeout: 90_000,
  });
  await page.getByRole("button", { name: "Review & share" }).click();
  const review = page.getByRole("dialog", { name: `Review lab order ${order.reference}` });
  await expect(review).toContainText(report.reference);
  await review
    .getByLabel("Comment for the patient (optional)")
    .fill("Please review at your next visit.");
  await review.getByRole("button", { name: "Share with patient" }).click();
  await page
    .getByRole("dialog", { name: "Confirm sharing with the patient" })
    .getByRole("button", { name: "Confirm and share" })
    .click();
  await expect(page.getByText("Report shared with the patient")).toBeVisible();

  // Patient: the report appears with the doctor's comment.
  await signIn(page, patient);
  await page.goto("/patient/results");
  await expect(page.getByRole("heading", { name: "Lab results", exact: true })).toBeVisible({
    timeout: 90_000,
  });
  const shared = page.getByRole("list", { name: "Shared lab reports" }).getByRole("listitem");
  await expect(shared).toHaveCount(1);
  await expect(shared).toContainText(report.reference);
  await expect(shared).toContainText(testName);
  await expect(shared).toContainText("Please review at your next visit.");

  // Senior starts and enters an amendment.
  await signIn(page, senior);
  await page.goto("/lab/worklist");
  await page.getByRole("tab", { name: "Completed and Reports" }).click();
  const amendRow = page.getByRole("row").filter({ hasText: testName });
  await amendRow.getByRole("button", { name: "Amend" }).click();
  const amend = page.getByRole("dialog", { name: `Amend ${testName}` });
  await amend.getByLabel("Amendment reason code").selectOption("transcription_error");
  await amend
    .getByRole("textbox", { name: "Amendment reason" })
    .fill("The original value was transcribed incorrectly");
  await amend.getByRole("button", { name: "Start amendment" }).click();
  await expect(page).toHaveURL(/\/lab\/amendments\//, { timeout: 90_000 });
  const amendmentId = page.url().split("/").pop() as string;
  const value = page.getByLabel("Potassium value");
  await value.fill("4.4");
  await value.press("Enter");
  await expect(page.getByText("Saving…")).toHaveCount(0, { timeout: 30_000 });
  await page.getByRole("button", { name: "Submit for verification" }).click();
  await expect(page.getByText(/entry is now locked/i)).toBeVisible({ timeout: 30_000 });

  // A different senior verifies the amendment.
  await api(request, senior2, "post", `/lab/amendments/${amendmentId}/verify`);

  // Patient: latest report is amended and current; the earlier one is superseded.
  await signIn(page, patient);
  await page.goto("/patient/results");
  const items = page.getByRole("list", { name: "Shared lab reports" }).getByRole("listitem");
  await expect(items).toHaveCount(2, { timeout: 90_000 });
  await expect(items.first()).toContainText("AMENDED");
  await expect(items.first()).toContainText("Current");
  await expect(items.last()).toContainText("Superseded");
  await expect(items.last()).toContainText(report.reference);
});
