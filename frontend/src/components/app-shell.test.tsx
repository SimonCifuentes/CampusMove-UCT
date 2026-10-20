import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AppShell } from "./app-shell";

const replace = vi.fn(); const refresh = vi.fn();
vi.mock("next/navigation", () => ({ usePathname: () => "/dashboard", useRouter: () => ({ replace, refresh }) }));

describe("session navigation", () => {
  it("logs out through the server and hides privileged links", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(null, { status: 204 })));
    render(<AppShell user={{ id: 1, email: "user@uct.cl", full_name: "Usuario UCT", is_active: true, roles: ["USER"] }}><div>Contenido</div></AppShell>);
    expect(screen.queryByText("Simulador de acceso")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cerrar sesión" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/login"));
    expect(fetch).toHaveBeenCalledWith("/api/session/logout", { method: "POST" });
  });
});
