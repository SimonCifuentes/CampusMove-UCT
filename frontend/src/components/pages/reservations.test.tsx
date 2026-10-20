import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ReservationsPage } from "./reservations";

function reply(data: unknown, status = 200) { return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } }); }

describe("reservation form", () => {
  it("shows a real backend capacity conflict", async () => {
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      const path = String(input);
      if (path.endsWith("/users/me/access-history")) return reply([]);
      if (path.endsWith("/reservations") && init?.method === "POST") return reply({ detail: "NO_RESERVABLE_CAPACITY" }, 409);
      if (path.endsWith("/reservations")) return reply([]);
      if (path.endsWith("/parking-lots")) return reply([{ id: 2, campus_id: 1, name: "Central", code: "CENTRAL", kind: "PARKING", capacity: 1, reservable_capacity: 1, access_policy: "OPEN", reservations_enabled: true, visitors_enabled: true, operational_status: "OPEN", is_active: true, location: null, description: null }]);
      if (path.endsWith("/campuses")) return reply([{ id: 1, name: "San Francisco", code: "SF", address: null, description: null, is_active: true }]);
      if (path.endsWith("/vehicles")) return reply([{ id: 3, plate: "ABCD12", vehicle_type: "CAR", brand: null, model: null, color: null, description: null, is_active: true }]);
      if (path.endsWith("/bicycles")) return reply([]);
      throw new Error(`Unexpected ${path}`);
    });
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><ReservationsPage/></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: "Nueva reserva" }));
    await screen.findByText("San Francisco");
    fireEvent.change(screen.getByLabelText("Campus"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Recinto"), { target: { value: "2" } });
    fireEvent.change(screen.getByLabelText("Vehículo o bicicleta"), { target: { value: "vehicle:3" } });
    fireEvent.change(screen.getByLabelText("Inicio"), { target: { value: "2026-10-15T10:00" } });
    fireEvent.change(screen.getByLabelText("Término"), { target: { value: "2026-10-15T11:00" } });
    fireEvent.click(screen.getByRole("button", { name: /Confirmar reserva/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("NO_RESERVABLE_CAPACITY");
    expect(fetcher.mock.calls.some(([path, init]) => String(path).endsWith("/reservations") && init?.method === "POST")).toBe(true);
  });
});
