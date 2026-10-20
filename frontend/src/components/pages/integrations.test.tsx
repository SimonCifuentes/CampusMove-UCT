import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { IntegrationsPage } from "./integrations";

describe("HikCentral integration status", () => {
  it("shows the real backend mode and keeps physical operations disabled", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({
      mode: "mock", catalog: "Artemis / HikCentral Professional V3.1.0.0 (UCT supplied)",
      read_only: true, read_configured: false, connection_checked: false,
      live_lpr_ingestion: false, physical_barrier_control: false,
      occupancy_source: "campusmove-estimate-from-confirmed-passages",
      missing_configuration: ["HTTPS base URL", "read-only technical userId", "authenticationMode=1 provider verified with UCT"],
    }), { status: 200, headers: { "Content-Type": "application/json" } }));
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><IntegrationsPage/></QueryClientProvider>);
    expect(await screen.findByText("Simulación")).toBeInTheDocument();
    expect(screen.getByText("Deshabilitado")).toBeInTheDocument();
    expect(screen.getByText("HTTPS base URL")).toBeInTheDocument();
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(fetcher.mock.calls[0][0]).toBe("/api/backend/integrations/hikcentral/status");
  });
});
