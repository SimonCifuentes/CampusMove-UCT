import { cookies } from "next/headers";
import { NextResponse } from "next/server";
import { backend, COOKIE_NAME, responseBody } from "@/lib/server-api";

export async function GET() {
  const token = (await cookies()).get(COOKIE_NAME)?.value;
  if (!token) return NextResponse.json({ detail: "Sesión requerida" }, { status: 401 });
  const response = await backend("auth/me", token);
  return NextResponse.json(await responseBody(response), { status: response.status });
}
