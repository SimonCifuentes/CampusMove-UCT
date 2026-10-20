import { currentUser } from "@/lib/current-user";
import { AppShell } from "@/components/app-shell";

export default async function ProtectedLayout({ children }: { children: React.ReactNode }) {
  const user = await currentUser();
  return <AppShell user={user}>{children}</AppShell>;
}
