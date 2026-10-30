"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";
import {
  Activity, ArrowLeftRight, BarChart3, Bike, Building2, CalendarDays, Camera, CarFront, DoorOpen,
  Bell, ChevronRight, ClipboardList, Home, LogOut, Menu, ShieldCheck, UserRound, Users, X,
} from "lucide-react";
import type { User } from "@/lib/api";
import { sections } from "@/lib/navigation";
import { Providers } from "./providers";

const icons: Record<string, React.ComponentType<{ size?: number; strokeWidth?: number }>> = {
  dashboard: BarChart3, lots: Building2, vehicles: CarFront, bicycles: Bike,
  reservations: CalendarDays, accesses: DoorOpen, simulator: ArrowLeftRight, guard: ShieldCheck, manager: ClipboardList,
  campuses: Building2, "admin-lots": Building2, users: Users, "admin-assets": CarFront,
  "admin-reservations": ClipboardList, audit: Activity, integrations: Camera, profile: UserRound,
  notifications: Bell, reports: BarChart3,
};

export function AppShell({ user, children }: { user: User; children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const isAdmin = user.roles.includes("ADMIN");
  const isGuard = user.roles.includes("GUARD");
  const isManager = user.roles.includes("MANAGER");
  const isUserApp = user.roles.includes("USER") && !isAdmin && !isGuard && !isManager;
  const isOperations = !isAdmin && !isUserApp;
  const layout = isAdmin ? "admin" : isUserApp ? "user" : "operations";
  const adminKeys = ["dashboard", "users", "admin-lots", "admin-assets", "admin-reservations", "integrations", "simulator", "audit", "campuses", "reports"];
  const adminLabels: Record<string, string> = {
    dashboard: "Resumen", users: "Usuarios y roles", "admin-lots": "Estacionamientos",
    "admin-assets": "Recursos", "admin-reservations": "Reservas",
    integrations: "Cámaras e integraciones", simulator: "Barreras y accesos",
    audit: "Auditoría", campuses: "Parámetros del sistema", reports: "Reportes",
  };
  const visible = isAdmin
    ? sections.filter((item) => adminKeys.includes(item.key)).map((item) => ({ ...item, label: adminLabels[item.key] || item.label, group: "ADMINISTRADOR" }))
    : sections.filter((item) => item.roles.some((role) => user.roles.includes(role)));
  const current = sections.find((item) => pathname === `/${item.key}`);
  async function logout() {
    await fetch("/api/session/logout", { method: "POST" });
    router.replace("/login");
    router.refresh();
  }
  return <Providers><div className={`app-frame app-frame-${layout}`}>
    <aside className={`sidebar ${isAdmin ? "sidebar-admin" : ""} ${open ? "sidebar-open" : ""}`}>
      <div className="sidebar-top"><Link href="/dashboard" className="brand" onClick={() => setOpen(false)}>
        <span className="brand-mark"><ShieldCheck size={21}/></span><span><strong>CampusMove</strong><small>Movilidad UCT</small></span>
      </Link><button className="icon-button sidebar-close" aria-label="Cerrar menú" onClick={() => setOpen(false)}><X size={20}/></button></div>
      <div className="sidebar-school"><span className="school-line"/>UNIVERSIDAD CATÓLICA DE TEMUCO</div>
      <nav aria-label="Navegación principal" className="nav-list">
        {[...new Set(visible.map((item) => item.group))].map((group) => <div key={group} className="nav-group">
          <p className="nav-group-label">{group}</p>
          {visible.filter((item) => item.group === group).map((item) => {
            const Icon = icons[item.key]; const active = pathname === `/${item.key}`;
            return <Link key={item.key} href={`/${item.key}`} onClick={() => setOpen(false)} aria-current={active ? "page" : undefined}
              className={`nav-link ${active ? "nav-link-active" : ""}`}><Icon size={18} strokeWidth={1.8}/><span>{item.label}</span>{active && <ChevronRight size={15} className="ml-auto"/>}</Link>;
          })}
        </div>)}
      </nav>
      <div className="sidebar-footer"><span className="mock-dot"/> Hikvision simulado <span className="version">FASE 9</span></div>
    </aside>
    {open && <button className="sidebar-overlay" aria-label="Cerrar menú" onClick={() => setOpen(false)}/>}
    <div className="main-column"><header className={`topbar topbar-${layout}`}>
      <div className="topbar-left">
        {isAdmin && <span className="breadcrumb">CampusMove <ChevronRight size={14}/> <strong>{current?.label || "Resumen"}</strong></span>}
        {isOperations && <Link href="/dashboard" className="brand topbar-brand"><span className="brand-mark"><ShieldCheck size={19}/></span><span><strong>CampusMove</strong><small>{isGuard ? "Panel Guardia" : "Panel Encargado"}</small></span></Link>}
        {isUserApp && <><button className="icon-button menu-button" aria-label="Abrir menú" onClick={() => setOpen(true)}><Menu size={22}/></button><Link href="/dashboard" className="brand topbar-brand"><span className="brand-mark"><ShieldCheck size={19}/></span><span><strong>CampusMove</strong><small>Campus Principal</small></span></Link></>}
        {isAdmin && <button className="icon-button menu-button" aria-label="Abrir menú" onClick={() => setOpen(true)}><Menu size={22}/></button>}
      </div>
      {isOperations && <nav className="console-nav" aria-label="Navegación de operaciones">{visible.filter((item) => ["dashboard", "guard", "manager", "simulator", "lots"].includes(item.key)).map((item) => <Link key={item.key} href={`/${item.key}`} aria-current={pathname === `/${item.key}` ? "page" : undefined}>{item.label}</Link>)}</nav>}
      <div className="topbar-right"><span className="environment-badge"><span/> MODO SIMULADO</span>
        <Link href="/notifications" className="icon-button" aria-label="Notificaciones" title="Notificaciones"><Bell size={18}/></Link>
        <Link href="/profile" className="account-chip"><span className="avatar">{user.full_name.charAt(0).toUpperCase()}</span><span className="account-text"><strong>{user.full_name}</strong><small>{user.roles.join(" · ")}</small></span></Link>
        <button className="icon-button" aria-label="Cerrar sesión" title="Cerrar sesión" onClick={logout}><LogOut size={18}/></button></div>
    </header><main className="content">{children}</main>
      {isUserApp && <nav className="user-bottom-nav" aria-label="Navegación móvil">
        {[["/dashboard", "Inicio", Home], ["/reservations", "Reservas", CalendarDays], ["/accesses", "Accesos", DoorOpen], ["/profile", "Perfil", UserRound]].map(([href, label, Icon]) => {
          const IconComponent = Icon as typeof Home; const active = pathname === href;
          return <Link key={href as string} href={href as string} aria-current={active ? "page" : undefined} className={active ? "user-bottom-active" : ""}><IconComponent size={19}/><span>{label as string}</span></Link>;
        })}
      </nav>}
    </div>
  </div></Providers>;
}
