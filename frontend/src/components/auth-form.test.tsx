import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AuthForm } from "./auth-form";

const replace = vi.fn(); const refresh = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, refresh }) }));

describe("authentication form", () => {
  it("sends credentials to the session route and redirects", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: 1, email: "user@uct.cl", full_name: "Usuario", roles: ["USER"], is_active: true }), { status: 200 })));
    render(<AuthForm mode="login"/>);
    fireEvent.change(screen.getByLabelText("Correo electrónico"), { target: { value: "user@uct.cl" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "valid-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Iniciar sesión" }));
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/dashboard"));
    expect(fetch).toHaveBeenCalledWith("/api/session/login", expect.objectContaining({ method: "POST" }));
  });
  it("shows a rejected login", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Invalid credentials" }), { status: 401 })));
    render(<AuthForm mode="login"/>);
    fireEvent.change(screen.getByLabelText("Correo electrónico"), { target: { value: "user@uct.cl" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "wrong-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Iniciar sesión" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid credentials");
  });
  it("registers only the fields allowed by the public backend", async () => {
    const fetcher = vi.fn().mockResolvedValue(new Response(JSON.stringify({ id: 2, email: "new@uct.cl", full_name: "Nueva Persona", roles: ["USER"], is_active: true }), { status: 200 }));
    vi.stubGlobal("fetch", fetcher);
    render(<AuthForm mode="register"/>);
    fireEvent.change(screen.getByLabelText("Nombre completo"), { target: { value: "Nueva Persona" } });
    fireEvent.change(screen.getByLabelText("Correo electrónico"), { target: { value: "new@uct.cl" } });
    fireEvent.change(screen.getByLabelText("Contraseña"), { target: { value: "long-password-123" } });
    fireEvent.change(screen.getByLabelText("RUT"), { target: { value: "12.345.678-5" } });
    fireEvent.change(screen.getByLabelText("Carrera"), { target: { value: "Ingeniería de prueba" } });
    fireEvent.click(screen.getByRole("button", { name: "Registrarme" }));
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
    expect(fetcher.mock.calls[0][0]).toBe("/api/session/register");
    expect(JSON.parse(fetcher.mock.calls[0][1].body)).not.toHaveProperty("role");
  });
});
