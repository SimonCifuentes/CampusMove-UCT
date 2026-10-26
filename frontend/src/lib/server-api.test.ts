import { describe, expect, it } from "vitest";
import { requestOriginAllowed } from "./request-origin";

describe("requestOriginAllowed", () => {
  it("accepts the same browser origin when Next receives an internal container URL", () => {
    const request = new Request("http://frontend:3000/api/session/login", {
      method: "POST",
      headers: {
        origin: "http://172.20.10.2:3000",
        host: "172.20.10.2:3000",
      },
    });

    expect(requestOriginAllowed(request)).toBe(true);
  });

  it("rejects a different browser origin even if it sends the local host header", () => {
    const request = new Request("http://frontend:3000/api/session/login", {
      method: "POST",
      headers: {
        origin: "http://attacker.example",
        host: "172.20.10.2:3000",
      },
    });

    expect(requestOriginAllowed(request)).toBe(false);
  });

  it("uses the forwarded host and protocol when present", () => {
    const request = new Request("http://frontend:3000/api/session/login", {
      method: "POST",
      headers: {
        origin: "https://campusmove.example",
        host: "frontend:3000",
        "x-forwarded-host": "campusmove.example",
        "x-forwarded-proto": "https",
      },
    });

    expect(requestOriginAllowed(request)).toBe(true);
  });
});
