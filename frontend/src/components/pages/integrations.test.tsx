import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { IntegrationsPage } from "./integrations";

describe("HikCentral integration status", () => {
  it("shows the real backend mode and keeps physical operations disabled", async () => {
    const fetcher = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const path = String(input);
      const payload = path.includes("integrations/smartcampus/status") ? {
        mode: "disabled", demo_available: true, read_only: true, network_enabled: false, connection_checked: false,
        full_plate_identity_enabled: false, physical_barrier_control: false,
        missing_configuration: ["Contrato institucional pendiente"],
      } : path.includes("admin/simulator") ? { status: "IDLE", run: null } : path.includes("integrations/smartcampus/events") || path.includes("parking-lots") ? [] : {
        mode: "mock", catalog: "Artemis / HikCentral Professional V3.1.0.0 (UCT supplied)",
        read_only: true, read_configured: false, connection_checked: false,
        live_lpr_ingestion: false, physical_barrier_control: false,
        occupancy_source: "campusmove-estimate-from-confirmed-passages",
        missing_configuration: ["HTTPS base URL", "read-only technical userId", "authenticationMode=1 provider verified with UCT"],
      };
      return Promise.resolve(new Response(JSON.stringify(payload), {
        status: 200, headers: { "Content-Type": "application/json" },
      }));
    });
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><IntegrationsPage/></QueryClientProvider>);
    expect((await screen.findAllByText("Simulación")).length).toBeGreaterThan(0);
    expect((await screen.findAllByText("Deshabilitado")).length).toBeGreaterThan(0);
    expect(screen.getByText("HTTPS base URL")).toBeInTheDocument();
    expect(fetcher).toHaveBeenCalledWith("/api/backend/integrations/hikcentral/status", expect.any(Object));
  });

  it("links the continuous mock source to the active autonomous run", async () => {
    const payload = (path: string) => {
      if (path.endsWith("integrations/smartcampus/status")) return {
        mode: "disabled", demo_available: true, read_only: true, network_enabled: false,
        connection_checked: false, full_plate_identity_enabled: false,
        physical_barrier_control: false, missing_configuration: [],
      };
      if (path.endsWith("admin/simulator")) return { status: "RUNNING", run: {
        id: 12, seed: 99, speed_percent: 150, intensity: 3, parking_lot_id: 5,
        parking_lot_name: "Central", campus_name: "Campus Principal",
        smartcampus_demo: { enabled: false, entry_access_point_id: null,
          exit_access_point_id: null, pending_delivery: 0 },
      } };
      if (path.includes("access-points")) return [{ id: 21, parking_lot_id: 5,
        name: "Acceso norte", code: "ANPR-01", direction: "ENTRY",
        operational_status: "ACTIVE", barrier_mode: "NORMAL", barrier_state: "CLOSED",
        is_active: true }];
      if (path.includes("integrations/smartcampus/events") || path.includes("parking-lots")) return [];
      return { mode: "mock", catalog: "Artemis", read_only: true, read_configured: false,
        connection_checked: false, live_lpr_ingestion: false, physical_barrier_control: false,
        occupancy_source: "campusmove-estimate", missing_configuration: [] };
    };
    const fetcher = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input).replace("/api/backend/", "");
      const result = path.endsWith("/smartcampus") && init?.method === "PUT"
        ? { status: "RUNNING", run: { id: 12 } }
        : payload(path);
      return Promise.resolve(new Response(JSON.stringify(result), {
        status: path.endsWith("/smartcampus") && init?.method === "PUT" ? 200 : 200,
        headers: { "Content-Type": "application/json" },
      }));
    });
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><IntegrationsPage/></QueryClientProvider>);
    fireEvent.change(await screen.findByLabelText("Cámara de entrada"), { target: { value: "21" } });
    fireEvent.change(screen.getByLabelText("Sentido observado al entrar"), { target: { value: "alejandose" } });
    fireEvent.change(screen.getAllByLabelText("Interpretar ese sentido como")[0], { target: { value: "ENTRY" } });
    fireEvent.click(screen.getByRole("button", { name: "Vincular a sesión activa" }));
    await waitFor(() => expect(fetcher).toHaveBeenCalledWith("/api/backend/admin/simulator/12/smartcampus", expect.objectContaining({
      method: "PUT",
      body: expect.stringContaining('"entry_camera_sense":"alejandose"'),
    })));
  });
});
