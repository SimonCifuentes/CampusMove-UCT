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
    const invalidate = (...keys: string[]) => {
      for (const key of keys) void client.invalidateQueries({ queryKey: [key] });
    };
    stream.addEventListener("access", (message) => {
      let type = "";
      try { type = JSON.parse(message.data).type || ""; } catch { /* Ignore malformed event payloads. */ }
      if (type.startsWith("smartcampus.")) {
        invalidate("smartcampus-events", "smartcampus-occupancy", "manager-smartcampus-events", "manager-smartcampus-occupancy");
      } else {
        invalidate("sim-events", "sessions", "occupancy", "guard-requests", "guard-lot-summary", "guard-bike-occupancy", "my-access-history", "manager-movements", "manager-occupancy", "manager-report", "admin-dashboard-operations");
      }
    });
    stream.addEventListener("domain", (message) => {
      let type = "";
      try { type = JSON.parse(message.data).type || ""; } catch { /* Ignore malformed event payloads. */ }
      if (type.startsWith("simulator.")) invalidate("autonomous-simulation", "guard-simulation-flow");
      else if (type.startsWith("reservation.")) invalidate("reservations", "availability", "guard-lot-summary", "admin-reservations", "manager-reservations");
      else if (type.startsWith("smartcampus.")) invalidate("smartcampus-events", "smartcampus-occupancy", "manager-smartcampus-events", "manager-smartcampus-occupancy");
      else if (type.startsWith("barrier.")) invalidate("autonomous-simulation", "sim-events", "points");
      else if (type.startsWith("session.") || type.startsWith("occupancy.")) invalidate("sessions", "occupancy", "user-occupancy-snapshots", "manager-occupancy", "manager-report", "admin-dashboard-operations");
      else if (type.startsWith("access.")) invalidate("sim-events", "sessions", "occupancy", "user-occupancy-snapshots", "guard-requests", "my-access-history", "manager-movements", "manager-occupancy");
    });
    stream.addEventListener("notification", () => invalidate("notifications"));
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
