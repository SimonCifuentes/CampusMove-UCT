import { describe, expect, it, vi } from "vitest";
import { api, ApiError, eventSchema, listSchema, userSchema } from "./api";
import { allowed } from "./navigation";

const user = { id: 1, email: "user@uct.cl", full_name: "Usuario", is_active: true, roles: ["USER"] };

describe("API client and authorization", () => {
  it("validates backend responses", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify([user]), { status: 200 })));
    expect(await api("users", { schema: listSchema(userSchema) })).toEqual([user]);
  });
  it("reports 401 and 409 without exposing credentials", async () => {
    const fetcher = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify({ detail: "Invalid credentials" }), { status: 401 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "NO_RESERVABLE_CAPACITY" }), { status: 409 }));
    vi.stubGlobal("fetch", fetcher);
    await expect(api("users")).rejects.toMatchObject({ status: 401 });
    await expect(api("reservations", { method: "POST", body: {} })).rejects.toMatchObject({ status: 409 });
    expect(fetcher.mock.calls[0][0]).toBe("/api/backend/users");
  });
  it("rejects malformed simulator events", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ decision: "ALLOW" }), { status: 200 })));
    await expect(api("simulator/events", { schema: listSchema(eventSchema) })).rejects.toBeInstanceOf(ApiError);
  });
  it("hides simulator routes from ordinary users", () => {
    expect(allowed(user, "simulator")).toBe(false);
    expect(allowed({ ...user, roles: ["GUARD"] }, "simulator")).toBe(true);
    expect(allowed({ ...user, roles: ["ADMIN"] }, "users")).toBe(true);
    expect(allowed(user, "users")).toBe(false);
  });
});
