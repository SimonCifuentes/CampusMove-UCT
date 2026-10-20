import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AutonomousPanel } from "./simulator";

const user = { id: 7, email: "admin@uct.cl", full_name: "Admin UCT", is_active: true, roles: ["ADMIN"] };
const campus = { id: 1, name: "Campus Norte", code: "NORTE", address: null, description: null, is_active: true };
const lot = { id: 2, campus_id: 1, name: "Estacionamiento Demo", code: "DEMO", kind: "PARKING", capacity: 10,
  reservable_capacity: 2, access_policy: "OPEN", reservations_enabled: true, visitors_enabled: true,
  operational_status: "OPEN", is_active: true, location: null, description: null };
const point = { id: 3, parking_lot_id: 2, name: "Entrada simulada", code: "ENTRADA", direction: "ENTRY",
  operational_status: "OPEN", barrier_mode: "MOCK", barrier_state: "CLOSED", is_active: true };
const state = { status: "IDLE", worker_available: true,
  scenarios: [{ id: "NORMAL", name: "Tráfico normal" }, { id: "VISITORS", name: "Visitantes externos" }], run: null };

function reply(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

describe("autonomous simulator console", () => {
  it("starts an automatic backend scenario with chosen lot and seed", async () => {
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/admin/simulator")) return reply(state);
      if (path.endsWith("/campuses")) return reply([campus]);
      if (path.endsWith("/parking-lots")) return reply([lot]);
      if (path.endsWith("/parking-lots/2/access-points")) return reply([point]);
      if (path.endsWith("/admin/simulator/start") && init?.method === "POST") return reply(state, 201);
      throw new Error(`Unexpected request: ${path}`);
    });
    vi.stubGlobal("fetch", fetcher);
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={queryClient}><AutonomousPanel user={user}/></QueryClientProvider>);
    fireEvent.change(await screen.findByLabelText("Campus"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Escenario"), { target: { value: "VISITORS" } });
    fireEvent.change(screen.getByLabelText("Estacionamiento"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Semilla reproducible"), { target: { value: "42" } });
    const start = screen.getByRole("button", { name: /iniciar simulación/i });
    await waitFor(() => expect(start).toBeEnabled());
    fireEvent.click(start);
    await waitFor(() => expect(fetcher).toHaveBeenCalledWith("/api/backend/admin/simulator/start", expect.objectContaining({ method: "POST" })));
    const request = fetcher.mock.calls.find(([path, init]) => String(path).endsWith("/admin/simulator/start") && init?.method === "POST");
    expect(JSON.parse(String(request?.[1]?.body))).toMatchObject({ parking_lot_id: 2, seed: 42, scenario: "VISITORS" });
    vi.unstubAllGlobals();
  });
});
