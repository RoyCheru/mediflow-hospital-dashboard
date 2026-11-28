import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

/**
 * NTF-6..NTF-9: live notifications per role, and the admin channel/settings
 * centre. Every assertion reads the API that backs the UI; nothing here relies
 * on fixture notification rows.
 */

const API_URL = "http://localhost:5001/api/v1";

type Session = { access_token: string; refresh_token: string; user: { id: string; role: string } };

async function login(request: APIRequestContext, email: string, password: string) {
  const response = await request.post(`${API_URL}/auth/login`, { data: { email, password } });
  expect(response.ok(), await response.text()).toBeTruthy();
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
  await page.addInitScript((tokens) => {
    window.localStorage.setItem("mediflow.access_token", tokens.access_token);
    window.localStorage.setItem("mediflow.refresh_token", tokens.refresh_token);
    window.localStorage.setItem("mediflow.user", JSON.stringify(tokens.user));
  }, session);
  return session;
}

function headers(session: Session) {
  return { Authorization: `Bearer ${session.access_token}` };
}

test("a real check-in reaches the doctor bell and inbox, and reading it sticks", async ({
  page,
  request,
}) => {
  test.setTimeout(240_000);
  const lastName = `Notif${Date.now().toString().slice(-6)}`;
  const reception = await login(request, ...ROLES.reception);
  const doctor = await login(request, ...ROLES.doctor);
  const admin = await login(request, ...ROLES.admin);

  const doctors = (
    await (await request.get(`${API_URL}/doctors`, { headers: headers(reception) })).json()
  ).data.items as { id: string; user_id: string }[];
  const services = (
    await (await request.get(`${API_URL}/services`, { headers: headers(reception) })).json()
  ).data.items as { id: string; code: string }[];
  const walkIn = await request.post(`${API_URL}/appointments/walk-in`, {
    headers: headers(reception),
    data: {
      doctor_id: doctors.find((item) => item.user_id === doctor.user.id)?.id,
      service_id: services.find((item) => item.code === "CONS-GEN")?.id,
      patient: {
        first_name: "Live",
        last_name: lastName,
        date_of_birth: "1990-05-05",
        sex: "FEMALE",
        phone: `07${Date.now().toString().slice(-8)}`,
      },
    },
  });
  expect(walkIn.status(), await walkIn.text()).toBe(201);
  const appointmentId = (await walkIn.json()).data.id as string;

  const list = (
    await (
      await request.get(`${API_URL}/notifications?page_size=50`, { headers: headers(doctor) })
    ).json()
  ).data.items as {
    id: string;
    event_type: string;
    entity_id: string;
    body: string;
    is_read: boolean;
  }[];
  const notification = list.find(
    (item) => item.event_type === "queue.checked_in" && item.entity_id === appointmentId,
  );
  expect(notification, "the assigned doctor receives the check-in event").toBeTruthy();
  expect(notification?.body).toContain(lastName);
  expect(notification?.is_read).toBe(false);

  await signIn(page, request, "doctor");
  await page.goto("/doctor");
  await page.getByRole("button", { name: "Notifications" }).click();
  await page.getByRole("link").filter({ hasText: lastName }).first().click();
  await expect(page).toHaveURL(/\/doctor\/appointments/, { timeout: 30_000 });

  await expect
    .poll(
      async () => {
        const refreshed = (
          await (
            await request.get(`${API_URL}/notifications?page_size=50`, {
              headers: headers(doctor),
            })
          ).json()
        ).data.items as { id: string; is_read: boolean }[];
        return refreshed.find((item) => item.id === notification?.id)?.is_read;
      },
      { timeout: 20_000 },
    )
    .toBe(true);

  await page.goto("/doctor/notifications");
  await expect(page.getByRole("heading", { name: "Notifications", exact: true })).toBeVisible({
    timeout: 90_000,
  });
  await expect(page.getByText(lastName, { exact: false })).toBeVisible();

  // RBAC: staff cannot read the admin notification centre.
  for (const path of [
    "/admin/notification-channels",
    "/admin/notification-rules",
    "/admin/notification-settings",
    "/admin/notification-deliveries",
  ]) {
    const denied = await request.get(`${API_URL}${path}`, { headers: headers(doctor) });
    expect(denied.status(), path).toBe(403);
  }

  // Every staff role has a working inbox backed by the same API.
  for (const role of ["reception", "cashier", "admin"] as const) {
    await signIn(page, request, role);
    await page.goto(`/${role === "reception" ? "receptionist" : role}/notifications`);
    await expect(page.getByRole("heading", { name: "Notifications", exact: true })).toBeVisible({
      timeout: 90_000,
    });
    await expect(page.getByText("Could not load this data")).toHaveCount(0);
  }
  expect(admin.user.role).toBe("ADMIN");
});

test("admin configures a channel, sends a test and sees the delivery log", async ({
  page,
  request,
}) => {
  test.setTimeout(240_000);
  const admin = await login(request, ...ROLES.admin);
  const updated = await request.patch(`${API_URL}/admin/notification-channels/EMAIL`, {
    headers: headers(admin),
    data: { provider: "console", enabled: true, settings: { from_name: "MediFlow" } },
  });
  expect(updated.ok(), await updated.text()).toBeTruthy();

  await signIn(page, request, "admin");
  await page.goto("/admin/settings");
  await page.getByRole("main").getByRole("button", { name: "Notifications", exact: true }).click();

  const emailPanel = page
    .locator("section")
    .filter({ has: page.getByRole("heading", { name: "Email" }) });
  await expect(emailPanel).toBeVisible({ timeout: 90_000 });
  await emailPanel.getByRole("button", { name: "Save settings" }).click();
  await expect(page.getByText("Email settings saved")).toBeVisible();

  await emailPanel.getByRole("button", { name: "Test connection" }).click();
  await expect(page.getByText("Console provider is ready (development only)")).toBeVisible();

  await emailPanel.getByPlaceholder("Test recipient").fill("notifications@example.test");
  await emailPanel.getByRole("button", { name: "Send test" }).click();
  await expect(page.getByText("Test message queued")).toBeVisible();

  await page.getByRole("button", { name: "Rules", exact: true }).click();
  await expect(page.getByText("queue.checked_in", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Delivery settings", exact: true }).click();
  await expect(page.getByText("Queue warning (minutes)")).toBeVisible();

  await page.getByRole("button", { name: "Delivery log", exact: true }).click();
  await expect(page.getByText("test_message", { exact: true }).first()).toBeVisible({
    timeout: 30_000,
  });

  await page.goto("/admin/notifications");
  await expect(
    page.getByRole("heading", { name: "Notifications", exact: true, level: 1 }),
  ).toBeVisible({ timeout: 90_000 });
  await expect(page.getByRole("button", { name: "Delivery log" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Templates" })).toBeVisible();
});
