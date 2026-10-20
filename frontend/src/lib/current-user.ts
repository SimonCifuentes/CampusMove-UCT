import "server-only";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { backend, COOKIE_NAME, responseBody } from "@/lib/server-api";
import { userSchema } from "@/lib/api";

export async function currentUser() {
  const token = (await cookies()).get(COOKIE_NAME)?.value;
  if (!token) redirect("/login");
  const response = await backend("auth/me", token);
  if (!response.ok) redirect("/login");
  const parsed = userSchema.safeParse(await responseBody(response));
  if (!parsed.success) redirect("/login");
  return parsed.data;
}
