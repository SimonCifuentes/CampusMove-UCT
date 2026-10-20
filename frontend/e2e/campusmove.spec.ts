import { expect, test, type Page } from "@playwright/test";
import { randomUUID } from "node:crypto";

const password = process.env.UCT_E2E_PASSWORD || "";
const actors = [
  { role: "USER", email: "user@campusmove.test", name: "E2E Usuario", title: "Hola, E2E" },
  { role: "GUARD", email: "guard@campusmove.test", name: "E2E Guardia", title: "Panel de guardia" },
  { role: "MANAGER", email: "manager@campusmove.test", name: "E2E Encargado", title: "Panel de encargado" },
  { role: "ADMIN", email: "admin@campusmove.test", name: "E2E Administrador", title: "Administración" },
] as const;

async function signIn(page: Page, email: string) {
  if (!password) throw new Error("Set UCT_E2E_PASSWORD before running Playwright E2E tests");
  await page.goto("/login");
  await page.getByLabel("Correo electrónico").fill(email);
  await page.getByLabel("Contraseña").fill(password);
  await page.getByRole("button", { name: "Iniciar sesión" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
}

async function api<T>(page: Page, path: string, method = "GET", body?: unknown): Promise<T> {
  const response = await page.request.fetch(`/api/backend/${path}`, {
    method,
    ...(body === undefined ? {} : { data: body }),
  });
  const text = await response.text();
  if (!response.ok()) throw new Error(`${method} ${path}: ${response.status()} ${text}`);
  return (text ? JSON.parse(text) : null) as T;
}

test.describe("sesiones de los cuatro actores", () => {
  for (const actor of actors) {
    test(`${actor.role} inicia sesión y recibe su módulo`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width: 1365, height: 900 });
      await signIn(page, actor.email);
      if (actor.role === "GUARD") await page.goto("/guard");
      if (actor.role === "MANAGER") await page.goto("/manager");
      await expect(page.getByRole("link", { name: new RegExp(actor.name) })).toBeVisible();
      await expect(page.locator("main").getByRole("heading", { name: actor.title })).toBeVisible();
      await page.screenshot({ path: testInfo.outputPath(`role-${actor.role.toLowerCase()}.png`), fullPage: true });
      if (actor.role === "USER") {
        await expect(page.getByRole("link", { name: /Mis reservas/ })).toBeVisible();
        await expect(page.getByRole("link", { name: /Mis bicicletas/ })).toBeVisible();
        await page.setViewportSize({ width: 390, height: 844 });
        await page.screenshot({ path: testInfo.outputPath("role-user-mobile.png"), fullPage: false });
      }
      if (actor.role === "GUARD") await expect(page.getByText("Solicitudes de autorización")).toBeVisible();
      if (actor.role === "MANAGER") await expect(page.getByText("Recinto asignado")).toBeVisible();
      if (actor.role === "ADMIN") await expect(page.getByText("Usuarios y roles").first()).toBeVisible();
    });
  }
});

test("USER registra vehículo y bicicleta, crea y cancela una reserva; otros usuarios no acceden a ADMIN", async ({ page }) => {
  await signIn(page, "user@campusmove.test");

  const plate = `EE${String(Date.now() % 10_000).padStart(4, "0")}`;
  await page.goto("/vehicles");
  await page.getByRole("button", { name: /Registrar vehículo/ }).click();
  await page.getByLabel("Patente").fill(plate);
  await page.getByRole("dialog").getByRole("button", { name: "Registrar" }).click();
  await expect(page.getByRole("cell", { name: plate })).toBeVisible();

  const bicycleId = `E2E-BIKE-${randomUUID().slice(0, 8)}`;
  await page.goto("/bicycles");
  await page.getByRole("button", { name: /Registrar bicicleta/ }).click();
  await page.getByLabel("Identificador").fill(bicycleId);
  await page.getByRole("dialog").getByRole("button", { name: "Registrar" }).click();
  await expect(page.getByRole("cell", { name: bicycleId })).toBeVisible();

  const campuses = await api<Array<{ id: number; name: string }>>(page, "campuses");
  const lots = await api<Array<{ id: number; campus_id: number; name: string; reservations_enabled: boolean }>>(page, "parking-lots");
  const vehicles = await api<Array<{ id: number; plate: string }>>(page, "vehicles");
  const campus = campuses.find((item) => item.name === "CampusMove E2E Hospital")!;
  const lot = lots.find((item) => item.name === "E2E Estacionamiento")!;
  const vehicle = vehicles.find((item) => item.plate === "ZZ9999")!;
  await page.goto("/reservations");
  await page.getByRole("button", { name: /Nueva reserva/ }).click();
  await page.getByLabel("Campus").selectOption(String(campus.id));
  await page.getByLabel("Recinto").selectOption(String(lot.id));
  await page.getByLabel("Vehículo o bicicleta").selectOption(`vehicle:${vehicle.id}`);
  const start = new Date(Date.now() + 60 * 60_000);
  const end = new Date(start.getTime() + 60 * 60_000);
  const localDateTime = (value: Date) => {
    const two = (part: number) => String(part).padStart(2, "0");
    return `${value.getFullYear()}-${two(value.getMonth() + 1)}-${two(value.getDate())}T${two(value.getHours())}:${two(value.getMinutes())}`;
  };
  await page.getByLabel("Inicio").fill(localDateTime(start));
  await page.getByLabel("Término").fill(localDateTime(end));
  await page.getByRole("dialog").getByRole("button", { name: "Confirmar reserva" }).click();
  await expect(page.getByText("Reserva confirmada.")).toBeVisible();

  const reservations = await api<Array<{ id: number; vehicle_id: number | null; status: string }>>(page, "reservations");
  const reservation = reservations.find((item) => item.vehicle_id === vehicle.id && item.status === "CONFIRMED")!;
  await page.getByRole("row").filter({ hasText: "ZZ9999" }).getByRole("button", { name: "Cancelar" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar reserva" }).click();
  await expect(page.getByText("Reserva cancelada.")).toBeVisible();
  const cancelled = await api<{ status: string }>(page, `reservations/${reservation.id}`);
  expect(cancelled.status).toBe("CANCELLED");
  const forbidden = await page.request.get("/api/backend/users");
  expect(forbidden.status()).toBe(403);
});

test("GUARD procesa acceso permitido, lectura rechazada y confirma entrada/salida y ocupación", async ({ page }) => {
  await signIn(page, "guard@campusmove.test");
  await page.goto("/guard");
  await expect(page.locator("main").getByRole("heading", { name: "Panel de guardia" })).toBeVisible();
  const lots = await api<Array<{ id: number; name: string }>>(page, "parking-lots");
  const lot = lots.find((item) => item.name === "E2E Estacionamiento")!;
  const points = await api<Array<{ id: number; direction: string }>>(page, `parking-lots/${lot.id}/access-points`);
  const entry = points.find((item) => item.direction === "ENTRY")!;
  const exit = points.find((item) => item.direction === "EXIT")!;

  await page.evaluate(() => {
    const state = window as Window & { __campusMoveEvents?: string[]; __campusMoveStream?: EventSource };
    state.__campusMoveEvents = [];
    state.__campusMoveStream = new EventSource("/api/backend/events/stream");
    state.__campusMoveStream.addEventListener("access", (event) => state.__campusMoveEvents?.push((event as MessageEvent).data));
  });

  const arrival = await api<{ id: number; decision: string }>(page, "simulator/lpr-events", "POST", {
    external_event_id: randomUUID(), parking_lot_id: lot.id, access_point_id: entry.id,
    direction: "ENTRY", observed_plate: "ZZ9999",
  });
  expect(arrival.decision).toBe("ALLOW");
  await page.waitForFunction(() => (window as Window & { __campusMoveEvents?: string[] }).__campusMoveEvents?.some((item) => item.includes("access.")));
  expect((await api<{ effective: number }>(page, `parking-lots/${lot.id}/occupancy`)).effective).toBe(0);
  const entered = await api<{ occupancy: number }>(page, `simulator/events/${arrival.id}/confirm-passage`, "POST");
  expect(entered.occupancy).toBe(1);

  const rejected = await api<{ id: number; decision: string }>(page, "simulator/lpr-events", "POST", {
    external_event_id: randomUUID(), parking_lot_id: lot.id, access_point_id: entry.id,
    direction: "ENTRY", observed_plate: null, scenario: "READ_ERROR",
  });
  expect(rejected.decision).toBe("MANUAL_REVIEW");
  const failedDevice = await api<{ command_status: string }>(page, "simulator/lpr-events", "POST", {
    external_event_id: randomUUID(), parking_lot_id: lot.id, access_point_id: entry.id,
    direction: "ENTRY", observed_plate: `YY${String(Date.now() % 10_000).padStart(4, "0")}`,
    scenario: "BARRIER_ERROR",
  });
  expect(failedDevice.command_status).toBe("ERROR");
  const departure = await api<{ id: number; decision: string }>(page, "simulator/lpr-events", "POST", {
    external_event_id: randomUUID(), parking_lot_id: lot.id, access_point_id: exit.id,
    direction: "EXIT", observed_plate: "ZZ9999",
  });
  expect(departure.decision).toBe("ALLOW");
  expect((await api<{ occupancy: number }>(page, `simulator/events/${departure.id}/confirm-passage`, "POST")).occupancy).toBe(0);
  await page.evaluate(() => (window as Window & { __campusMoveStream?: EventSource }).__campusMoveStream?.close());

  const reportResponse = await page.request.post("/api/backend/admin/reservations/expire");
  expect(reportResponse.status()).toBe(403);
  const noSession = await page.request.get("/api/backend/admin/simulator");
  expect(noSession.status()).toBe(403);
});

test("USER emite QR seguro y GUARD lo valida por ingreso manual; las credenciales se revocan al salir", async ({ page }, testInfo) => {
  await signIn(page, "user@campusmove.test");
  const bicycles = await api<Array<{ id: number; identifier: string }>>(page, "bicycles");
  const bicycle = bicycles.find((item) => item.identifier === "E2E-BIKE-USER")!;
  const credential = await api<{ qr_token: string }>(page, `bicycles/${bicycle.id}/qr-credentials`, "POST", { valid_hours: 24 });
  const owner = await api<Array<{ id: string }>>(page, `bicycles/${bicycle.id}/qr-credentials`);
  await page.request.post("/api/session/logout");
  await signIn(page, "guard@campusmove.test");
  const lots = await api<Array<{ id: number; name: string }>>(page, "parking-lots");
  const bikeLot = lots.find((item) => item.name === "E2E Bicicletero")!;
  const points = await api<Array<{ id: number; direction: string }>>(page, `parking-lots/${bikeLot.id}/access-points`);
  const entry = points.find((item) => item.direction === "ENTRY")!;

  await page.goto("/guard");
  await page.getByLabel("Estacionamiento").selectOption(String(bikeLot.id));
  await expect(page.getByText("Lectura QR de bicicleta")).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("role-guard-bicycle-qr.png"), fullPage: true });
  const scan = await api<{ id: number; decision: string }>(page, "guard/bicycle-qr/read", "POST", {
    qr_token: credential.qr_token, external_event_id: randomUUID(), parking_lot_id: bikeLot.id,
    access_point_id: entry.id, direction: "ENTRY",
  });
  expect(scan.decision).toBe("ALLOW");
  await page.request.post("/api/session/logout");
  await signIn(page, "user@campusmove.test");
  const revoked = await page.request.delete(`/api/backend/bicycles/${bicycle.id}/qr-credentials/${owner[0].id}`);
  expect(revoked.status()).toBe(204);
});

test("ADMIN gestiona asignaciones, reportes, auditoría y simulador; MANAGER concilia solo el recinto asignado", async ({ page }) => {
  await signIn(page, "admin@campusmove.test");
  await page.goto("/users");
  await expect(page.getByRole("heading", { name: "Usuarios y roles" })).toBeVisible();
  const assignments = await api<Array<{ manager_user_id: number; parking_lot_id: number }>>(page, "manager-assignments");
  expect(assignments.length).toBeGreaterThan(0);
  const lots = await api<Array<{ id: number; name: string }>>(page, "parking-lots");
  const parking = lots.find((item) => item.name === "E2E Estacionamiento")!;
  const restrictedLot = lots.find((item) => item.name === "E2E Solo entradas")!;
  const managers = await api<Array<{ id: number; email: string }>>(page, "users?limit=100");
  const manager = managers.find((user) => user.email === "manager@campusmove.test")!;
  const assignment = await api<{ can_adjust_occupancy: boolean }>(page,
    `manager-assignments/${parking.id}/${manager.id}`, "PUT", {
      can_view_operations: true, can_manage_schedule: true, can_manage_closures: true,
      can_manage_capacity: true, can_view_reports: true, can_review_incidents: true,
      can_adjust_occupancy: true,
    });
  expect(assignment.can_adjust_occupancy).toBe(true);
  const start = new Date(Date.now() - 24 * 60 * 60_000).toISOString();
  const end = new Date(Date.now() + 24 * 60 * 60_000).toISOString();
  const report = await api<{ simulation_included: boolean; occupancy_history: unknown[] }>(page, `admin/reports/operations?start=${encodeURIComponent(start)}&end=${encodeURIComponent(end)}`);
  expect(report.simulation_included).toBe(true);
  await expect(page.getByRole("link", { name: "Reportes" })).toBeVisible();
  const audit = await api<Array<unknown>>(page, "audit-logs?limit=20");
  expect(Array.isArray(audit)).toBe(true);
  const notices = await api<Array<{ type: string }>>(page, "notifications?limit=100");
  expect(notices.some((notice) => notice.type === "VIRTUAL_DEVICE_FAILURE")).toBe(true);
  await page.goto("/reports");
  await page.getByRole("button", { name: "Consultar PostgreSQL" }).click();
  await expect(page.getByText("Movimientos confirmados por hora UTC")).toBeVisible();
  const run = await api<{ status: string; run: { id: number; status: string } }>(page, "admin/simulator/start", "POST", {
    parking_lot_id: parking.id, scenario: "NORMAL", seed: 314159, max_movements: 500,
  });
  expect(run.status).toBe("RUNNING");
  await api(page, `admin/simulator/${run.run.id}/pause`, "POST", {});
  await api(page, `admin/simulator/${run.run.id}/stop`, "POST", {});

  await page.request.post("/api/session/logout");
  await signIn(page, "manager@campusmove.test");
  await page.goto("/manager");
  await expect(page.locator("main").getByRole("heading", { name: "Panel de encargado" })).toBeVisible();
  const denied = await page.request.get(`/api/backend/manager/parking-lots/${lots.find((item) => item.name === "E2E Sin asignación")!.id}/reconciliation`);
  expect(denied.status()).toBe(403);
  const reconciliation = await api<{ sessions: Array<{ id: number }> }>(page, `manager/parking-lots/${restrictedLot.id}/reconciliation`);
  const stale = reconciliation.sessions.find((session) => session.id);
  expect(stale).toBeTruthy();
  const reconciled = await page.request.post(`/api/backend/manager/parking-lots/${restrictedLot.id}/reconciliation/manual-exits`, {
    data: { parking_session_id: stale!.id, reason: "Prueba E2E autorizada" },
  });
  expect(reconciled.status()).toBe(201);
});
