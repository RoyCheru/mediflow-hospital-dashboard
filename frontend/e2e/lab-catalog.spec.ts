import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * LAB-1..5: a lab manager builds a test (parameters, a range, a calculated
 * field), previews flags, submits and approves it, puts it in a panel, then
 * edits it as a new draft while the approved version stays unchanged. The
 * admin sees it read-only, a doctor can search it, a technician cannot edit.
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
  return { status: response.status(), body: (await response.json()).data as T };
}

async function labUser(request: APIRequestContext, admin: Session, role: string, suffix: string) {
  const email = `${role.toLowerCase()}.${suffix}@mediflow.test`;
  const created = await api(request, admin, "post", "/admin/users", {
    email,
    phone: `07${(Math.floor(Math.random() * 1e8) + "").padStart(8, "0")}`,
    password: PASSWORD,
    first_name: "Lab",
    last_name: role,
    role,
  });
  expect(created.status, `create ${role}`).toBe(201);
  return login(request, email, PASSWORD);
}

test("lab manager builds, previews, approves and revises a test; others are read-only", async ({
  page,
  request,
}) => {
  test.setTimeout(600_000);
  const suffix = Date.now().toString().slice(-7);
  const code = `LIP${suffix}`;
  const admin = await login(request, "admin@mediflow.test", "Admin12345!");
  const manager = await labUser(request, admin, "LAB_MANAGER", suffix);
  const technician = await labUser(request, admin, "LAB_TECHNICIAN", suffix);
  const doctor = await login(request, "doctor@mediflow.test", "Doctor12345!");

  // 1. Create the test from the catalog.
  await signIn(page, manager);
  await page.goto("/lab/catalog");
  await page.getByRole("button", { name: "New test" }).click({ timeout: 90_000 });
  const create = page.getByRole("form", { name: "New test" });
  await create.getByLabel("Code").fill(code);
  await create.getByLabel("Name").fill(`Mini lipid ${suffix}`);
  await create.getByLabel("Department").selectOption({ label: "Biochemistry" });
  await create.getByLabel("Specimen type").selectOption({ label: "Serum" });
  await page.getByRole("button", { name: "Create draft" }).click();
  await expect(page).toHaveURL(/\/lab\/tests\//, { timeout: 90_000 });
  const testId = page.url().split("/lab/tests/")[1]!.split("?")[0]!;

  // 2. Parameters: total cholesterol and HDL, and a calculated non-HDL.
  await page.getByRole("tab", { name: "Parameters" }).click();
  for (const [pcode, name, type] of [
    ["tc", "Total cholesterol", "numeric"],
    ["hdl", "HDL cholesterol", "numeric"],
    ["non_hdl", "Non-HDL cholesterol", "calculated"],
  ] as const) {
    await page.getByRole("button", { name: "Add parameter" }).click();
    const form = page.getByRole("form", { name: "Parameter" });
    await form.getByLabel("Code (formula variable)").fill(pcode);
    await form.getByLabel("Name").fill(name);
    await form.getByLabel("Result type").selectOption(type);
    await form.getByRole("combobox", { name: /^Unit\b/ }).selectOption("mmol/L");
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await expect(page.getByRole("list", { name: "Parameters" })).toContainText(name);
  }

  // 3. A range with a critical limit for total cholesterol.
  await page.getByRole("tab", { name: "Reference ranges" }).click();
  await page
    .getByRole("region", { name: "Ranges for tc" })
    .getByRole("button", { name: "Add range" })
    .click();
  const range = page.getByRole("form", { name: "Reference range" });
  await range.getByLabel("High", { exact: true }).fill("5.2");
  await range.getByLabel("Critical high (≥)").fill("12");
  await page.getByRole("button", { name: "Save range" }).click();
  await expect(page.getByRole("region", { name: "Ranges for tc" })).toContainText("5.2");

  // 4. The calculated field, with a test case (required before approval).
  await page.getByRole("tab", { name: "Calculated fields" }).click();
  const formula = page.getByRole("form", { name: "Formula non_hdl" });
  await formula.getByLabel("Expression").fill("tc - hdl");
  await formula.getByRole("button", { name: "Save formula" }).click();
  await expect(page.getByText("Formula saved as draft")).toBeVisible();
  const addCase = page.getByRole("form", { name: "Add test case non_hdl" });
  await addCase.getByLabel("Inputs (JSON)").fill('{"tc": 5.2, "hdl": 1.3}');
  await addCase.getByLabel("Expected (empty = not calculable)").fill("3.9");
  await addCase.getByRole("button", { name: "Add test case" }).click();
  await expect(page.getByRole("list", { name: "Test cases non_hdl" })).toContainText("3.9");

  // 5. Preview: flags and the calculated value, exactly as the engine returns them.
  const preview = page.getByRole("form", { name: "Preview" });
  await preview.getByLabel("tc (mmol/L)").fill("6.4");
  await preview.getByLabel("hdl (mmol/L)").fill("1.2");
  await preview.getByRole("button", { name: "Preview" }).click();
  const result = page.getByLabel("Preview result");
  await expect(result.getByRole("row").filter({ hasText: "Total cholesterol" })).toContainText("H");
  await expect(result.getByRole("row").filter({ hasText: "Non-HDL" })).toContainText("5.2");

  // 6. Submit and approve.
  await page.getByRole("button", { name: "Submit for approval" }).click();
  await expect(page.getByText("Submitted for approval")).toBeVisible();
  await page.getByRole("button", { name: "Approve", exact: true }).click();
  await expect(page.getByText(/Approved: a new immutable version/)).toBeVisible();

  // 7. Put it in a panel and approve the panel (API, the builder is covered by the page).
  const departments = (
    await api<{ departments: { id: string; code: string }[] }>(
      request,
      manager,
      "get",
      "/lab/reference-data",
    )
  ).body.departments;
  const panel = await api<{ id: string }>(request, manager, "post", "/lab/panels", {
    code: `PNL${suffix}`,
    name: `Mini panel ${suffix}`,
    department_id: departments.find((item) => item.code === "BIOCHEM")!.id,
    test_ids: [testId],
  });
  expect(panel.status).toBe(201);
  expect((await api(request, manager, "post", `/lab/panels/${panel.body.id}/submit`)).status).toBe(
    200,
  );
  expect((await api(request, manager, "post", `/lab/panels/${panel.body.id}/approve`)).status).toBe(
    201,
  );

  // 8. Edit again: a new draft; version 1 stays as approved.
  await page.getByRole("tab", { name: "Basics" }).click();
  await page
    .getByRole("form", { name: "Basics" })
    .getByLabel("Name")
    .fill(`Mini lipid ${suffix} v2`);
  await page.getByRole("button", { name: "Save basics" }).click();
  await expect(page.getByText("Saved as draft", { exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Versions" }).click();
  await expect(page.getByRole("list", { name: "Versions" })).toContainText("v1");
  await expect(page.getByLabel("Changes").first()).toContainText(`Mini lipid ${suffix} v2`);
  const v1 = await api<{ snapshot: { name: string } }>(
    request,
    manager,
    "get",
    `/lab/tests/${testId}/versions/1`,
  );
  expect(v1.body.snapshot.name).toBe(`Mini lipid ${suffix}`);

  // 9. The admin sees it read-only.
  await signIn(page, admin);
  await page.goto(`/lab/tests/${testId}`);
  await expect(page.getByText("Read-only for your role")).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("button", { name: "Submit for approval" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Duplicate" })).toHaveCount(0);
  expect((await api(request, admin, "patch", `/lab/tests/${testId}`, { name: "x" })).status).toBe(
    403,
  );

  // 10. Approved but unpriced items are not offered to doctors (UAT POT-1).
  const search = () =>
    api<{ items: { code: string; parameters?: unknown }[] }>(
      request,
      doctor,
      "get",
      `/lab/search?q=${suffix}`,
    );
  expect((await search()).body.items).toEqual([]);
  // Once the admin links priced services, a doctor finds them; no ranges or formulas.
  const departmentList = await api<{ items: { id: string }[] }>(
    request,
    admin,
    "get",
    "/departments",
  );
  for (const [kind, id, svc] of [
    ["tests", testId, `SVCT${suffix}`],
    ["panels", panel.body.id, `SVCP${suffix}`],
  ] as const) {
    const service = await api<{ id: string }>(request, admin, "post", "/admin/services", {
      department_id: departmentList.body.items[0]!.id,
      name: `Lab ${svc}`,
      code: svc,
      amount_minor: 30000,
    });
    expect(
      (
        await api(request, admin, "put", `/lab/${kind}/${id}/billing`, {
          service_id: service.body.id,
        })
      ).status,
    ).toBe(200);
  }
  const found = await search();
  expect(found.body.items.map((item) => item.code).sort()).toEqual([code, `PNL${suffix}`].sort());
  expect(found.body.items.every((item) => item.parameters === undefined)).toBe(true);

  // 11. A technician cannot edit.
  await signIn(page, technician);
  await page.goto("/lab/catalog");
  await expect(page.getByRole("heading", { name: "Test catalog" })).toBeVisible({
    timeout: 90_000,
  });
  await expect(page.getByRole("button", { name: "New test" })).toHaveCount(0);
  expect(
    (await api(request, technician, "patch", `/lab/tests/${testId}`, { name: "x" })).status,
  ).toBe(403);
  await page.goto("/lab/settings");
  await expect(page).toHaveURL(/\/unauthorized/, { timeout: 90_000 });
});
