import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { GuardPage } from "./guard";

function reply(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

describe("guard authorization", () => {
  it("sends approval and its reason to the backend", async () => {
    const lot = { id: 2, campus_id: 1, name: "Central", code: "CENTRAL", kind: "PARKING", capacity: 3,
      reservable_capacity: 1, access_policy: "GUARDED", reservations_enabled: true, visitors_enabled: true,
      operational_status: "OPEN", is_active: true, location: null, description: null };
    const event = { id: 7, external_event_id: "event-7", parking_lot_id: 2, access_point_id: 4, direction: "ENTRY",
      observed_plate: "ABCD12", normalized_plate: "ABCD12", reading_status: "READ", confidence: null,
      decision: "PENDING_GUARD", reason: "GUARD_APPROVAL_REQUIRED", command_status: "NOT_SENT",
      passage_confirmed_at: null, parking_session_id: null, barrier_state: "CLOSED", observed_at: "2026-10-11T12:00:00Z" };
    let pending = [event];
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/parking-lots")) return reply([lot]);
      if (path.endsWith("/guard/my-assignments")) return reply([{ parking_lot_id: 2, can_approve_exceptions: true }]);
      if (path.endsWith("/guard/access-requests")) return reply(pending);
      if (path.endsWith("/guard/access-requests/7/approve") && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toEqual({ reason: "Patente verificada" });
        pending = [];
        return reply({ ...event, decision: "ALLOW", reason: "GUARD_APPROVED" });
      }
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><GuardPage/></QueryClientProvider>);
    await screen.findByText("ABCD12");
    fireEvent.click(screen.getByRole("button", { name: "Aprobar" }));
    fireEvent.change(within(screen.getByRole("dialog")).getByLabelText("Motivo"), { target: { value: "Patente verificada" } });
    fireEvent.click(screen.getByRole("button", { name: "Guardar decisión" }));
    await waitFor(() => expect(fetcher.mock.calls.some(([path]) => String(path).endsWith("/guard/access-requests/7/approve"))).toBe(true));
    expect(await screen.findByText("Sin solicitudes pendientes")).toBeInTheDocument();
  });

  it("registers an incident using the assigned-lot endpoint", async () => {
    const lot = { id: 2, campus_id: 1, name: "Central", code: "CENTRAL", kind: "PARKING", capacity: 3,
      reservable_capacity: 1, access_policy: "GUARDED", reservations_enabled: true, visitors_enabled: true,
      operational_status: "OPEN", is_active: true, location: null, description: null };
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/parking-lots/2/incidents") && init?.method === "POST") {
        expect(JSON.parse(String(init.body))).toEqual({ description: "Vehículo bloquea la salida", parking_session_id: null });
        return reply({ id: 12, status: "OPEN" }, 201);
      }
      if (path.endsWith("/parking-lots")) return reply([lot]);
      if (path.endsWith("/guard/my-assignments")) return reply([{ parking_lot_id: 2, can_approve_exceptions: false }]);
      if (path.endsWith("/guard/access-requests")) return reply([]);
      if (path.endsWith("/parking-lots/2/sessions")) return reply([]);
      if (path.endsWith("/parking-lots/2/access-points")) return reply([]);
      if (path.endsWith("/parking-lots/2/occupancy")) return reply({ parking_lot_id: 2, capacity: 3, recorded: 0, external_confirmed: null, effective: 0, unreserved_capacity: 3 });
      if (path.includes("/simulator/events?")) return reply([]);
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><GuardPage/></QueryClientProvider>);
    await screen.findByRole("heading", { name: "Registrar incidencia" });
    fireEvent.change(screen.getByLabelText("Estacionamiento"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Descripción"), { target: { value: "Vehículo bloquea la salida" } });
    fireEvent.click(screen.getByRole("button", { name: "Registrar incidencia" }));
    await waitFor(() => expect(fetcher.mock.calls.some(([path]) => String(path).endsWith("/parking-lots/2/incidents"))).toBe(true));
    expect(await screen.findByText("Incidencia #12 registrada.")).toBeInTheDocument();
  });

  it("offers camera QR scanning with manual-token fallback for bicycle lots", async () => {
    const lot = { id: 2, campus_id: 1, name: "Bicicletero", code: "BIKE", kind: "BICYCLE", capacity: 12,
      reservable_capacity: 0, access_policy: "OPEN", reservations_enabled: false, visitors_enabled: true,
      operational_status: "OPEN", is_active: true, location: null, description: null };
    const point = { id: 4, parking_lot_id: 2, name: "Entrada", code: "IN", direction: "ENTRY",
      device_reference: null, operational_status: "ACTIVE", barrier_mode: "NORMAL", barrier_state: "CLOSED",
      is_active: true, integration_config: null };
    vi.stubGlobal("fetch", vi.fn(async (input: string) => {
      const path = String(input);
      if (path.endsWith("/parking-lots")) return reply([lot]);
      if (path.endsWith("/guard/my-assignments")) return reply([{ parking_lot_id: 2, can_approve_exceptions: false }]);
      if (path.endsWith("/guard/access-requests")) return reply([]);
      if (path.endsWith("/parking-lots/2/access-points")) return reply([point]);
      if (path.endsWith("/parking-lots/2/occupancy")) return reply({ parking_lot_id: 2, capacity: 12, recorded: 0, external_confirmed: null, effective: 0, unreserved_capacity: 12 });
      if (path.endsWith("/parking-lots/2/sessions") || path.includes("/simulator/events?")) return reply([]);
      throw new Error(`Unexpected request: ${path}`);
    }));
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><GuardPage/></QueryClientProvider>);
    await screen.findByRole("heading", { name: "Lectura QR de bicicleta" });
    expect(screen.getByLabelText("Token QR")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Usar cámara para escanear" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("ingresar el token manualmente");
  });
});
