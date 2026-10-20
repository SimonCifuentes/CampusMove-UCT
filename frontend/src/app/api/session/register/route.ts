import { NextRequest, NextResponse } from "next/server";
import { backend, requestOriginAllowed, responseBody } from "@/lib/server-api";

export async function POST(request: NextRequest) {
  if (!requestOriginAllowed(request)) return NextResponse.json({ detail: "Origen no permitido" }, { status: 403 });
  const response = await backend("auth/register", undefined, { method: "POST", body: await request.text() });
  return NextResponse.json(await responseBody(response), { status: response.status });
}
