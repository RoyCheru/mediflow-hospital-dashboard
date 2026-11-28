import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * BIL-18: one billing state, shown the same by reception and the cashier.
 * A voided bill on a completed visit is listed under Unbilled visits and is not
 * payable; after an admin reissues it, it leaves that list and is ready for
 * payment, with the old and new invoices linked.
 */

const API_URL = "http://localhost:5001/api/v1";

type Session = { access_token: string; refresh_token: string; user: { id: string; role: string } };

async function login(request: APIRequestContext, email: string, password: string) {
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok()).toBeTruthy();
  return (await response.json()).data as Session;
}

const ROLES = {
  admin: ["admin@mediflow.test", "Admin12345!"],
  reception: ["reception@mediflow.test", "Reception12345!"],
  cashier: ["cashier@mediflow.test", "Cashier12345!"],
  doctor: ["doctor@mediflow.test", "Doctor12345!"],
} as const;

async function signIn(page: Page, request: APIRequestContext, role: keyof typeof ROLES) {
  const session = await login(request, ...ROLES[role]);
  await page.evaluate(() => window.localStorage.clear()).catch(() => undefined);
  await page.addInitScript((tokens) => {
    window.localStorage.setItem("mediflow.access_token", tokens.access_token);
    window.localStorage.setItem("mediflow.refresh_token", tokens.refresh_token);
    window.localStorage.setItem("mediflow.user", JSON.stringify(tokens.user));
  }, session);
}

/** A completed walk-in visit (its bill finalized), then that bill voided by an admin. */
async function voidedCompletedVisit(request: APIRequestContext, lastName: string) {
  const reception = await login(request, ...ROLES.reception);
  const doctor = await login(request, ...ROLES.doctor);
  const admin = await login(request, ...ROLES.admin);
  const as = (session: Session) => ({ Authorization: `Bearer ${session.access_token}` });

  const doctors = (
    await (await request.get(`${API_URL}/doctors`, { headers: as(reception) })).json()
  ).data.items as { id: string; user_id: string }[];
  const services = (
    await (await request.get(`${API_URL}/services`, { headers: as(reception) })).json()
  ).data.items as { id: string; code: string }[];
  const walkIn = await request.post(`${API_URL}/appointments/walk-in`, {
    headers: as(reception),
    data: {
      doctor_id: doctors.find((item) => item.user_id === doctor.user.id)?.id,
      service_id: services.find((item) => item.code === "CONS-GEN")?.id,
      patient: {
        first_name: "Amina",
        last_name: lastName,
        date_of_birth: "1988-03-03",
        sex: "FEMALE",
        phone: `07${Date.now().toString().slice(-8)}`,
      },
    },
  });
  expect(walkIn.status(), await walkIn.text()).toBe(201);
  const appointmentId = (await walkIn.json()).data.id as string;
  const visit = await request.post(`${API_URL}/appointments/${appointmentId}/visits`, {
    headers: as(doctor),
    data: { presenting_complaint: "Headache" },
  });
  const visitId = (await visit.json()).data.id as string;
  const completed = await request.post(`${API_URL}/visits/${visitId}/complete`, {
    headers: as(doctor),
  });
  expect(completed.ok()).toBeTruthy();
  const invoice = (await completed.json()).data.invoice as { id: string; invoice_number: string };

  const voidRequest = await request.post(`${API_URL}/invoices/${invoice.id}/void-requests`, {
    headers: as(reception),
    data: { reason: "Billed under the wrong service" },
  });
  expect(voidRequest.status()).toBe(201);
  const decided = await request.post(
    `${API_URL}/void-requests/${(await voidRequest.json()).data.id}/decision`,
    { headers: as(admin), data: { approve: true, reason: "Confirmed with the desk" } },
  );
  expect(decided.ok()).toBeTruthy();
  return { visitId, invoice, as, reception, cashier: await login(request, ...ROLES.cashier) };
}

async function openUnbilled(page: Page) {
  await page.goto("/receptionist/billing?tab=ready");
  await expect(page.getByRole("heading", { name: "Billing & Payments" })).toBeVisible({
    timeout: 90_000,
  });
}

async function cashierRow(page: Page, lastName: string) {
  await page.goto("/cashier/invoices");
  await expect(page.getByRole("heading", { name: "Invoices" }).first()).toBeVisible({
    timeout: 90_000,
  });
  await page.getByLabel("Status").selectOption("All");
  await page.getByLabel("Search invoices").fill(lastName);
}

test("a voided bill is unbilled and not payable until an admin reissues it", async ({
  page,
  request,
}) => {
  test.setTimeout(300_000);
  const lastName = `Reissue${Date.now().toString().slice(-6)}`;
  const { visitId, invoice, as, cashier } = await voidedCompletedVisit(request, lastName);

  // Reception: listed under Unbilled visits, read-only, with the void reason.
  await signIn(page, request, "reception");
  await openUnbilled(page);
  const unbilled = page.getByRole("row").filter({ hasText: lastName });
  await expect(unbilled.getByText("Needs reissue")).toBeVisible();
  await expect(
    unbilled.getByText("Invoice was voided. Waiting for an admin to reissue it."),
  ).toBeVisible();
  await expect(unbilled.getByText(/Void reason: Billed under the wrong service/)).toBeVisible();
  await expect(unbilled.getByRole("button", { name: "Reissue invoice" })).toHaveCount(0);
  await expect(page.getByText(/cancelled|force-completes/i)).toHaveCount(0);

  // Cashier: the voided invoice is shown as voided, with no way to take money.
  await signIn(page, request, "cashier");
  await cashierRow(page, lastName);
  const voidedRow = page.getByRole("row").filter({ hasText: invoice.invoice_number });
  await expect(voidedRow.getByText("Voided", { exact: true })).toBeVisible();
  await voidedRow.getByRole("button", { name: "Open" }).click();
  const voidedDialog = page.getByRole("dialog", { name: invoice.invoice_number });
  await expect(voidedDialog.getByRole("button", { name: "Collect payment" })).toHaveCount(0);
  await expect(voidedDialog.getByRole("button", { name: "Pay via SHA" })).toHaveCount(0);
  await voidedDialog.getByRole("button", { name: "Close" }).first().click();
  const reissueAsCashier = await request.post(
    `${API_URL}/admin/visits/${visitId}/reissue-invoice`,
    { headers: as(cashier), data: { reason: "Cashier should not be able to do this" } },
  );
  expect(reissueAsCashier.status()).toBe(403);

  // Admin: Needs attention lists the visit; the reissue needs a reason.
  await signIn(page, request, "admin");
  await page.goto("/admin/billing");
  await page.getByRole("button", { name: "Needs attention" }).click({ timeout: 90_000 });
  const attention = page.getByRole("row").filter({ hasText: lastName });
  await attention.getByRole("button", { name: "Reissue invoice" }).click();
  const form = page.getByRole("form", { name: "Reissue invoice" });
  await form.getByRole("button", { name: "Reissue" }).click();
  await expect(page.getByText(/Give a reason of at least 10 characters/)).toBeVisible();
  await form.getByLabel("Reason (required)").fill("Voided in error; the patient was seen");
  await form.getByRole("button", { name: "Reissue" }).click();
  await expect(
    page.getByText(/Invoice INV-\d{4}-\d+ reissued and ready for payment/),
  ).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: lastName })).toHaveCount(0);

  // The API links the old and new invoices, and both screens agree.
  const state = (
    await (
      await request.get(`${API_URL}/visits/${visitId}/billing-state`, {
        headers: as(cashier),
      })
    ).json()
  ).data as {
    billing_state: string;
    active_invoice_id: string;
    invoices: { id: string; replaces_invoice_id: string | null }[];
  };
  expect(state.billing_state).toBe("ready_for_payment");
  const replacement = state.invoices.find((item) => item.id === state.active_invoice_id);
  expect(replacement?.replaces_invoice_id).toBe(invoice.id);

  await signIn(page, request, "reception");
  await openUnbilled(page);
  await expect(page.getByRole("row").filter({ hasText: lastName })).toHaveCount(0);

  await signIn(page, request, "cashier");
  await cashierRow(page, lastName);
  await page.getByLabel("Status").selectOption("PAYABLE");
  const ready = page.getByRole("row").filter({ hasText: lastName });
  await expect(ready).toHaveCount(1);
  await expect(ready.getByText("Ready for payment", { exact: true })).toBeVisible();
  await ready.getByRole("button", { name: "Open" }).click();
  await expect(page.getByRole("button", { name: "Collect payment" })).toBeVisible();
});
