import { redirect } from "next/navigation";
import { currentUser } from "@/lib/current-user";
import { allowed, type Section } from "@/lib/navigation";
import { Workspace } from "@/components/workspace";

export default async function SectionPage({ params }: { params: Promise<{ section: string }> }) {
  const { section } = await params;
  const user = await currentUser();
  if (!allowed(user, section)) redirect("/dashboard");
  return <Workspace section={section as Section} user={user} />;
}
