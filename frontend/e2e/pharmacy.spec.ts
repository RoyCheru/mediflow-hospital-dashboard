import { execFileSync } from "node:child_process";
import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * PHM-1..8, ADM-6, ADM-7: a pharmacist receives stock and dispenses against a
 * prescription (stock drops, the log records it); an admin changes a price and an
 * earlier invoice is unchanged; low-stock alerts reach pharmacist and admin; an
 * expired batch is never dispensed; non-pharmacists and non-admins are kept out.
 */

const API_URL = "http://localhost:5001/api/v1";
const DATABASE_URL = process.env.E2E_DATABASE_URL ?? "sqlite+pysqlite:////tmp/mediflow-e2e.db";

const USERS = {
  admin: ["admin@mediflow.test", "Admin12345!"],
  doctor: ["doctor@mediflow.test", "Doctor12345!"],
  reception: ["reception@mediflow.test", "Reception12345!"],
  pharmacist: ["pharmacist@mediflow.test", "Pharmacist12345!"],
} as const;
type Who = keyof typeof USERS;
type Session = { access_token: string; refresh_token: string; user: { id: string } };

async function login(request: APIRequestContext, who: Who) {
  const [email, password] = USERS[who];
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok(), `${who} login`).toBeTruthy();
  return (await response.json()).data as Session;
}

async function signIn(page: Page, request: APIRequestContext, who: Who) {
  const session = await login(request, who);
  await page.evaluate(() => window.localStorage.clear()).catch(() => undefined);
  await page.addInitScript((tokens) => {
    window.localStorage.setItem("mediflow.access_token", tokens.access_token);
    window.localStorage.setItem("mediflow.refresh_token", tokens.refresh_token);
    window.localStorage.setItem("mediflow.user", JSON.stringify(tokens.user));
  }, session);
}

async function call<T>(
  request: APIRequestContext,
  who: Who,
  method: "get" | "post" | "patch",
  path: string,
  data?: unknown,
) {
  const session = await login(request, who);
  const response = await request[method](`${API_URL}${path}`, {
    headers: { Authorization: `Bearer ${session.access_token}` },
    ...(data === undefined ? {} : { data }),
  });
  expect(response.ok(), `${method} ${path}: ${await response.text()}`).toBeTruthy();
  return (await response.json()).data as T;
}

const inDays = (days: number) => {
  const date = new Date(Date.now() + days * 86_400_000);
  return date.toISOString().slice(0, 10);
};

/** A completed visit with a catalog prescription; returns the finalized invoice too. */
async function prescribedVisit(request: APIRequestContext, drugId: string, quantity: number) {
  const doctor = await login(request, "doctor");
  const doctors = await call<{ items: { id: string; user_id: string }[] }>(
    request,
    "reception",
    "get",
    "/doctors",
  );
  const services = await call<{ items: { id: string; code: string }[] }>(
    request,
    "reception",
    "get",
    "/services",
  );
  const walkIn = await call<{ id: string }>(request, "reception", "post", "/appointments/walk-in", {
    doctor_id: doctors.items.find((item) => item.user_id === doctor.user.id)?.id,
    service_id: services.items.find((item) => item.code === "CONS-GEN")?.id,
    patient: {
      first_name: "Pharm",
      last_name: `E2E${Date.now().toString().slice(-6)}`,
      date_of_birth: "1985-05-05",
      sex: "MALE",
      phone: `07${Date.now().toString().slice(-8)}`,
    },
  });
  const visit = await call<{ id: string }>(
    request,
    "doctor",
    "post",
    `/appointments/${walkIn.id}/visits`,
    {
      presenting_complaint: "Sore throat",
    },
  );
  const prescription = await call<{ id: string; items: { id: string }[] }>(
    request,
    "doctor",
    "post",
    `/visits/${visit.id}/prescriptions`,
    {
      items: [
        { drug_id: drugId, dose: "1", frequency: "Twice daily", duration: "5 days", quantity },
      ],
    },
  );
  const completed = await call<{ invoice: { id: string; total_minor: number } }>(
    request,
    "doctor",
    "post",
    `/visits/${visit.id}/complete`,
  );
  return { prescription, invoice: completed.invoice };
}

test("pharmacist receives and dispenses; admin price change leaves the invoice alone", async ({
  page,
  request,
}) => {
  test.setTimeout(600_000);
  const name = `E2Ecillin${Date.now().toString().slice(-6)}`;
  const drug = await call<{ id: string; display_name: string }>(
    request,
    "admin",
    "post",
    "/pharmacy/drugs",
    {
      generic_name: name,
      strength: "250 mg",
      dosage_form: "capsule",
      price_minor: 2000,
      reorder_level: 5,
    },
  );
  const { prescription, invoice } = await prescribedVisit(request, drug.id, 8);

  // 1. The pharmacist receives a batch from the Inventory page.
  await signIn(page, request, "pharmacist");
  await page.goto("/pharmacy");
  await expect(page.getByRole("heading", { name: "Inventory", exact: true })).toBeVisible({
    timeout: 90_000,
  });
  await page.getByLabel("Search drugs").fill(name);
  const row = page.getByRole("row").filter({ hasText: name });
  await expect(row.getByText("Out of stock")).toBeVisible();
  await row.getByRole("button", { name: "Receive" }).click();
  const receive = page.getByRole("form", { name: "Receive stock" });
  await receive.getByLabel("Batch number").fill("E2E-B1");
  await receive.getByLabel("Quantity").fill("10");
  await receive.getByLabel("Expiry date").fill(inDays(365));
  await page
    .getByRole("dialog", { name: "Receive stock" })
    .getByRole("button", { name: "Receive", exact: true })
    .click();
  await expect(page.getByText(/Received 10 into batch E2E-B1/)).toBeVisible();
  await expect(page.getByLabel(`${drug.display_name} available`)).toContainText("10");

  // An expired batch of the same drug is never offered.
  execFileSync(
    ".venv/bin/python",
    ["-m", "tests.e2e_fixtures", "expired-batch", drug.id, "E2E-OLD", "50"],
    {
      cwd: "../backend",
      env: { ...process.env, DATABASE_URL },
    },
  );

  // 2. Dispense from the queue: the batch plan is FEFO and excludes the expired one.
  await page.goto("/pharmacy/dispensing");
  const item = page.getByRole("listitem", { name: drug.display_name });
  await expect(item).toBeVisible({ timeout: 90_000 });
  await item.getByRole("button", { name: "Dispense" }).click();
  const form = page.getByRole("form", { name: "Dispense" });
  await expect(form.getByRole("region", { name: "Batches to use" })).toContainText("E2E-B1");
  await expect(form.getByRole("region", { name: "Batches to use" })).not.toContainText("E2E-OLD");
  await form.getByLabel("Quantity").fill("8");
  await page.getByRole("button", { name: "Confirm dispense" }).click();
  await expect(page.getByText(/Dispensed 8 \(8 from E2E-B1\)/)).toBeVisible();

  // Stock dropped and the log has the entry.
  await page.goto("/pharmacy");
  await page.getByLabel("Search drugs").fill(name);
  await expect(page.getByLabel(`${drug.display_name} available`)).toContainText("2");
  await expect(
    page.getByRole("row").filter({ hasText: name }).getByText("Low stock"),
  ).toBeVisible();
  await page.goto("/pharmacy/log");
  const logRow = page.getByRole("row").filter({ hasText: drug.display_name }).first();
  await expect(logRow).toContainText("E2E-B1", { timeout: 90_000 });
  await expect(logRow).toContainText("Faith Achieng");

  // 3. The low-stock alert reaches the pharmacist (and the admin, below).
  await page.goto("/pharmacy/alerts");
  await expect(page.getByRole("list", { name: "Low stock" })).toContainText(drug.display_name, {
    timeout: 90_000,
  });

  // A nothing-left-to-dispense prescription is not offered again.
  const again = await request.post(`${API_URL}/pharmacy/dispense`, {
    headers: {
      Authorization: `Bearer ${(await login(request, "pharmacist")).access_token}`,
      "Idempotency-Key": `e2e-${Date.now()}`,
    },
    data: { prescription_item_id: prescription.items[0]?.id, quantity: 1 },
  });
  expect(again.status()).toBe(409);
  expect((await again.json()).error.code).toBe("EXCEEDS_PRESCRIBED");

  // 4. The admin changes the price with a reason; the earlier invoice is unchanged.
  await signIn(page, request, "admin");
  await page.goto("/admin/settings");
  await page.getByRole("button", { name: "Drug prices" }).click({ timeout: 90_000 });
  await page.getByLabel("Search drug prices").fill(name);
  await page
    .getByRole("row")
    .filter({ hasText: name })
    .getByRole("button", { name: "Change price" })
    .click();
  const price = page.getByRole("form", { name: "Change price" });
  await price.getByLabel("New price (KES)").fill("35");
  await page.getByRole("button", { name: "Save price" }).click();
  await expect(page.getByRole("alert")).toContainText("reason");
  await price.getByLabel("Reason (required)").fill("Supplier price increase");
  await page.getByRole("button", { name: "Save price" }).click();
  await expect(page.getByText(/price updated/)).toBeVisible();
  const after = await call<{ total_minor: number }>(
    request,
    "admin",
    "get",
    `/invoices/${invoice.id}`,
  );
  expect(after.total_minor).toBe(invoice.total_minor);

  await page.goto("/admin/pharmacy?tab=alerts");
  await expect(page.getByRole("list", { name: "Low stock" })).toContainText(drug.display_name, {
    timeout: 90_000,
  });
});

test("only pharmacists open the pharmacy area; only admins see drug prices and MinIO", async ({
  page,
  request,
}) => {
  test.setTimeout(300_000);
  await signIn(page, request, "reception");
  await page.goto("/pharmacy");
  await expect(page).toHaveURL(/\/unauthorized/, { timeout: 90_000 });
  await page.goto("/admin/settings");
  await expect(page).toHaveURL(/\/unauthorized/, { timeout: 90_000 });

  await signIn(page, request, "pharmacist");
  await page.goto("/admin/settings");
  await expect(page).toHaveURL(/\/unauthorized/, { timeout: 90_000 });
  const pharmacist = await login(request, "pharmacist");
  for (const path of ["/admin/integrations/storage", "/admin/pharmacy-settings"]) {
    const response = await request.get(`${API_URL}${path}`, {
      headers: { Authorization: `Bearer ${pharmacist.access_token}` },
    });
    expect(response.status(), path).toBe(403);
  }

  // The admin sees the MinIO card, with secrets write-only.
  await signIn(page, request, "admin");
  await page.goto("/admin/settings");
  await page.getByRole("button", { name: "Integrations" }).click({ timeout: 90_000 });
  const minio = page.getByRole("form", { name: "MinIO storage" });
  await expect(minio).toBeVisible();
  await expect(minio.getByLabel(/^Secret key/)).toHaveValue("");
});
