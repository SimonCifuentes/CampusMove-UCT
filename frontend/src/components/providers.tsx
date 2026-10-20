"use client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

function LiveUpdates() {
  const client = useQueryClient();
  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    const stream = new EventSource("/api/backend/events/stream");
    stream.addEventListener("access", () => { void client.invalidateQueries(); });
    stream.addEventListener("domain", () => { void client.invalidateQueries(); });
    stream.addEventListener("notification", () => { void client.invalidateQueries(); });
    return () => stream.close();
  }, [client]);
  return null;
}

export function Providers({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => new QueryClient({ defaultOptions: {
    queries: { staleTime: 15_000, retry: 1, refetchOnWindowFocus: true },
  } }));
  return <QueryClientProvider client={client}><LiveUpdates/>{children}</QueryClientProvider>;
}
