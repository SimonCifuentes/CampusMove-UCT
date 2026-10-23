import type { User } from "@/lib/api";

export type Section = "dashboard" | "lots" | "vehicles" | "bicycles" | "reservations" |
  "accesses" | "simulator" | "guard" | "campuses" | "admin-lots" | "users" | "admin-assets" |
  "admin-reservations" | "audit" | "integrations" | "manager" | "profile" | "notifications" | "reports";
// Notifications are private and returned only for the signed-in account.

export const sections: { key: Section; label: string; group: string; roles: string[] }[] = [
  { key: "dashboard", label: "Resumen", group: "GENERAL", roles: ["USER", "GUARD", "MANAGER", "ADMIN"] },
  { key: "lots", label: "Estacionamientos", group: "GENERAL", roles: ["USER", "GUARD", "MANAGER", "ADMIN"] },
  { key: "vehicles", label: "Mis vehículos", group: "MI ESPACIO", roles: ["USER", "GUARD", "ADMIN"] },
  { key: "bicycles", label: "Mis bicicletas", group: "MI ESPACIO", roles: ["USER", "GUARD", "ADMIN"] },
  { key: "reservations", label: "Mis reservas", group: "MI ESPACIO", roles: ["USER", "GUARD", "ADMIN"] },
  { key: "accesses", label: "Historial de accesos", group: "MI ESPACIO", roles: ["USER"] },
  { key: "simulator", label: "Simulador de acceso", group: "OPERACIÓN", roles: ["GUARD", "ADMIN"] },
  { key: "guard", label: "Panel de guardia", group: "OPERACIÓN", roles: ["GUARD"] },
  { key: "manager", label: "Panel de encargado", group: "OPERACIÓN", roles: ["MANAGER"] },
  { key: "campuses", label: "Campus", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "admin-lots", label: "Configurar recintos", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "users", label: "Usuarios y roles", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "admin-assets", label: "Recursos", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "admin-reservations", label: "Reservas", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "audit", label: "Auditoría", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "integrations", label: "Cámaras e integraciones", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
  { key: "profile", label: "Mi perfil", group: "CUENTA", roles: ["USER", "GUARD", "MANAGER", "ADMIN"] },
  { key: "notifications", label: "Notificaciones", group: "CUENTA", roles: ["USER", "GUARD", "MANAGER", "ADMIN"] },
  { key: "reports", label: "Reportes", group: "ADMINISTRACIÓN", roles: ["ADMIN"] },
];

export function allowed(user: User, section: string) {
  const item = sections.find((candidate) => candidate.key === section);
  return Boolean(item && item.roles.some((role) => user.roles.includes(role)));
}
