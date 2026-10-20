import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AssetsPage } from "./assets";

function reply(data: unknown, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { "Content-Type": "application/json" } });
}

describe("vehicle registry", () => {
  it("registers a vehicle through the API and refreshes the list", async () => {
    let vehicles: unknown[] = [];
    const fetcher = vi.fn(async (input: string, init?: RequestInit) => {
      expect(String(input)).toMatch(/\/vehicles$/);
      if (init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body.plate).toBe("ABCD12");
        vehicles = [{ id: 3, ...body, is_active: true }];
        return reply(vehicles[0], 201);
      }
      return reply(vehicles);
    });
    vi.stubGlobal("fetch", fetcher);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><AssetsPage kind="vehicles"/></QueryClientProvider>);
    fireEvent.click(screen.getByRole("button", { name: /Registrar vehículo/ }));
    fireEvent.change(screen.getByLabelText("Patente"), { target: { value: "ABCD12" } });
    fireEvent.click(screen.getByRole("button", { name: "Registrar" }));
    await waitFor(() => expect(fetcher.mock.calls.some(([, init]) => init?.method === "POST")).toBe(true));
    expect(await screen.findByText("ABCD12")).toBeInTheDocument();
  });
});
