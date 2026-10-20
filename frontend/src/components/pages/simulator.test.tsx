import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SimulatorPage } from "./simulator";

const campus = { id: 1, name: "San Francisco", code: "SF", address: null, description: null, is_active: true };
const lot = { id: 2, campus_id: 1, name: "Estacionamiento central", code: "EC", kind: "PARKING", capacity: 3,
  reservable_capacity: 1, access_policy: "OPEN", reservations_enabled: true, visitors_enabled: true,
  operational_status: "OPEN", is_active: true, location: null, description: null };
const point = { id: 4, parking_lot_id: 2, name: "Acceso norte", code: "N", direction: "BIDIRECTIONAL",
  operational_status: "ACTIVE", barrier_mode: "NORMAL", barrier_state: "CLOSED", is_active: true };
const event = { id: 7, external_event_id: "event-7", parking_lot_id: 2, access_point_id: 4, direction: "ENTRY",
  observed_plate: "ABCD12", normalized_plate: "ABCD12", classification: "VISITOR", reservation_id: null,
  reading_status: "READ", confidence: null, decision: "ALLOW", reason: "OPEN_POLICY", command_status: "OPENED",
  passage_confirmed_at: null, parking_session_id: null, barrier_state: "OPEN", observed_at: "2026-10-11T12:00:00Z" };

function reply(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }

describe("simulator workflow", () => {
  it("updates occupancy only after separate passage confirmation", async () => {
    let occupied = 0;
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/campuses")) return reply([campus]);
      if (path.endsWith("/parking-lots")) return reply([lot]);
      if (path.endsWith("/parking-lots/2/access-points")) return reply([point]);
      if (path.endsWith("/parking-lots/2/occupancy")) return reply({ parking_lot_id: 2, capacity: 3, recorded: occupied, external_confirmed: null, effective: occupied, unreserved_capacity: 2 - occupied });
      if (path.endsWith("/parking-lots/2/sessions")) return reply(occupied ? [{ id: 9, normalized_plate: "ABCD12", identity_type: "VISITOR", entered_at: "2026-10-11T12:00:00Z", exited_at: null, reservation_id: null }] : []);
      if (path.includes("/simulator/events?")) return reply([]);
      if (path.endsWith("/simulator/lpr-events") && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        return reply(body.direction === "EXIT" ? { ...event, id: 8, direction: "EXIT", reason: "EXIT_WITH_SESSION", parking_session_id: 9 } : event, 201);
      }
      if (path.endsWith("/simulator/events/7/confirm-passage") && init?.method === "POST") { occupied = 1; return reply({ event: { ...event, passage_confirmed_at: "2026-10-11T12:01:00Z", parking_session_id: 9, barrier_state: "CLOSED" }, occupancy: 1 }); }
      if (path.endsWith("/simulator/events/8/confirm-passage") && init?.method === "POST") { occupied = 0; return reply({ event: { ...event, id: 8, direction: "EXIT", reason: "EXIT_WITH_SESSION", passage_confirmed_at: "2026-10-11T12:03:00Z", parking_session_id: 9, barrier_state: "CLOSED" }, occupancy: 0 }); }
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetcher);
    vi.stubGlobal("crypto", { randomUUID: () => "new-event-id" });
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={queryClient}><SimulatorPage/></QueryClientProvider>);
    await screen.findByText("Simulador de Control de Acceso");
    fireEvent.change(screen.getByLabelText("Campus"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Estacionamiento"), { target: { value: "2" } });
    await screen.findByText("Acceso norte · N");
    fireEvent.change(screen.getByLabelText("Punto de acceso"), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText("Patente detectada"), { target: { value: "ABCD12" } });
    fireEvent.click(screen.getByRole("button", { name: /Simular lectura LPR/ }));
    await screen.findByText(/OPEN_POLICY/);
    expect(occupied).toBe(0);
    fireEvent.click(screen.getByRole("button", { name: /Confirmar paso físico simulado/ }));
    await waitFor(() => expect(occupied).toBe(1));
    expect(fetcher.mock.calls.some(([path]) => String(path).includes("confirm-passage"))).toBe(true);
    fireEvent.change(screen.getByLabelText("Operación"), { target: { value: "EXIT" } });
    fireEvent.change(screen.getByLabelText("Punto de acceso"), { target: { value: "4" } });
    fireEvent.click(screen.getByRole("button", { name: /Simular lectura LPR/ }));
    await screen.findByText(/EXIT_WITH_SESSION/);
    fireEvent.click(screen.getByRole("button", { name: /Confirmar paso físico simulado/ }));
    await waitFor(() => expect(occupied).toBe(0));
  });
});
