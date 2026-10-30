import { z } from "zod";

const nullableString = z.string().nullable();
export const userSchema = z.object({
  id: z.number(), email: z.string(), full_name: z.string(), is_active: z.boolean(), roles: z.array(z.string()),
  rut: nullableString.optional(), career: nullableString.optional(),
});
export const campusSchema = z.object({
  id: z.number(), name: z.string(), code: z.string(), address: nullableString,
  description: nullableString, is_active: z.boolean(),
});
export const lotSchema = z.object({
  id: z.number(), campus_id: z.number(), name: z.string(), code: z.string(), kind: z.string(),
  capacity: z.number(), reservable_capacity: z.number(), access_policy: z.string(),
  reservations_enabled: z.boolean(), visitors_enabled: z.boolean(), operational_status: z.string(),
  is_active: z.boolean(), location: nullableString, description: nullableString,
});
export const pointSchema = z.object({
  id: z.number(), parking_lot_id: z.number(), name: z.string(), code: z.string(),
  direction: z.string(), operational_status: z.string(), barrier_mode: z.string(), barrier_state: z.string(),
  is_active: z.boolean(),
});
export const vehicleSchema = z.object({
  id: z.number(), plate: z.string(), vehicle_type: z.string(), brand: nullableString,
  model: nullableString, color: nullableString, description: nullableString, is_active: z.boolean(),
  user_id: z.number().optional(), owner_full_name: nullableString.optional(), owner_email: nullableString.optional(),
});
export const bicycleSchema = z.object({
  id: z.number(), identifier: z.string(), brand: nullableString, model: nullableString,
  color: nullableString, serial_number: nullableString, description: nullableString,
  is_active: z.boolean(), user_id: z.number().nullable().optional(), owner_full_name: nullableString.optional(), owner_email: nullableString.optional(),
});
export const reservationSchema = z.object({
  id: z.number(), parking_lot_id: z.number(), vehicle_id: z.number().nullable(), bicycle_id: z.number().nullable(),
  starts_at: z.string(), ends_at: z.string(), status: z.string(), cancelled_at: z.string().nullable(),
});
export const eventSchema = z.object({
  id: z.number(), external_event_id: z.string().nullable(), parking_lot_id: z.number(),
  access_point_id: z.number().nullable(), direction: z.string(), observed_plate: z.string().nullable(),
  normalized_plate: z.string().nullable(), classification: z.string().optional(), reservation_id: z.number().nullable().optional(),
  reading_status: z.string().nullable(), confidence: z.number().nullable(),
  decision: z.string().nullable(), reason: z.string().nullable(), command_status: z.string().nullable(),
  passage_confirmed_at: z.string().nullable(), parking_session_id: z.number().nullable(),
  barrier_state: z.string().nullable(), observed_at: z.string(),
});
export const occupancySchema = z.object({
  parking_lot_id: z.number(), capacity: z.number(), recorded: z.number(),
  external_confirmed: z.number().nullable(), effective: z.number(), unreserved_capacity: z.number(),
});
export const sessionSchema = z.object({
  id: z.number(), normalized_plate: z.string().nullable(), identity_type: z.string(),
  entered_at: z.string(), exited_at: z.string().nullable(), reservation_id: z.number().nullable(),
});
export const availabilitySchema = z.object({
  parking_lot_id: z.number(), is_open_for_interval: z.boolean(), capacity: z.number(),
  effective_occupancy: z.number(), reserved_peak: z.number(), reservable_remaining: z.number(),
  unreserved_capacity: z.number(),
}).passthrough();

export type User = z.infer<typeof userSchema>;
export type Campus = z.infer<typeof campusSchema>;
export type Lot = z.infer<typeof lotSchema>;
export type Point = z.infer<typeof pointSchema>;
export type Vehicle = z.infer<typeof vehicleSchema>;
export type Bicycle = z.infer<typeof bicycleSchema>;
export type Reservation = z.infer<typeof reservationSchema>;
export type AccessEvent = z.infer<typeof eventSchema>;
export type Occupancy = z.infer<typeof occupancySchema>;
export type ParkingSession = z.infer<typeof sessionSchema>;

const errorMessages: Record<number, string> = {
  401: "La sesión venció. Inicia sesión nuevamente.",
  403: "No tienes permiso para realizar esta operación.",
  404: "No se encontró el recurso solicitado.",
  409: "La operación entra en conflicto con el estado actual.",
  422: "Revisa los datos ingresados.",
};

export class ApiError extends Error {
  constructor(public status: number, detail: unknown) {
    const message = typeof detail === "string" ? detail :
      Array.isArray(detail) ? detail.map((item) => item.msg || "Dato inválido").join(" · ") :
      errorMessages[status] || "No se pudo completar la operación.";
    super(message);
    this.name = "ApiError";
  }
}

export async function api<T>(path: string, options?: {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  body?: unknown;
  schema?: z.ZodType<T>;
}): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api/backend/${path}`, {
      method: options?.method || "GET",
      headers: options?.body === undefined ? undefined : { "Content-Type": "application/json" },
      body: options?.body === undefined ? undefined : JSON.stringify(options.body),
      credentials: "same-origin",
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "No se pudo conectar con el servidor.");
  }
  const payload = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) throw new ApiError(response.status, payload?.detail);
  if (options?.schema) {
    const parsed = options.schema.safeParse(payload);
    if (!parsed.success) throw new ApiError(502, "La respuesta del servidor no tiene el formato esperado.");
    return parsed.data;
  }
  return payload as T;
}

export const listSchema = <T>(schema: z.ZodType<T>) => z.array(schema);
export const dateTime = (value: string) => new Date(value).toLocaleString("es-CL", { dateStyle: "medium", timeStyle: "short" });
export const queryString = (values: Record<string, string | number | undefined>) =>
  new URLSearchParams(Object.entries(values).filter(([, v]) => v !== undefined).map(([k, v]) => [k, String(v)])).toString();
