"use client";
import type { User } from "@/lib/api";
import type { Section } from "@/lib/navigation";
import { Dashboard } from "./pages/dashboard";
import { LotsPage } from "./pages/lots";
import { AssetsPage } from "./pages/assets";
import { ReservationsPage } from "./pages/reservations";
import { SimulatorPage } from "./pages/simulator";
import { GuardPage } from "./pages/guard";
import { CampusesPage, AdminLotsPage, UsersPage, AdminAssetsPage, AdminReservationsPage, AuditPage } from "./pages/admin";
import { ProfilePage } from "./pages/profile";
import { IntegrationsPage } from "./pages/integrations";
import { ManagerPage } from "./pages/manager";
import { NotificationsPage } from "./pages/notifications";
import { ReportsPage } from "./pages/reports";
import { AccessHistoryPage } from "./pages/accesses";

export function Workspace({ section, user }: { section: Section; user: User }) {
  switch (section) {
    case "dashboard": return <Dashboard user={user}/>;
    case "lots": return <LotsPage/>;
    case "vehicles": return <AssetsPage kind="vehicles"/>;
    case "bicycles": return <AssetsPage kind="bicycles"/>;
    case "reservations": return <ReservationsPage/>;
    case "accesses": return <AccessHistoryPage/>;
    case "simulator": return <SimulatorPage user={user}/>;
    case "guard": return <GuardPage/>;
    case "manager": return <ManagerPage/>;
    case "campuses": return <CampusesPage/>;
    case "admin-lots": return <AdminLotsPage/>;
    case "users": return <UsersPage/>;
    case "admin-assets": return <AdminAssetsPage/>;
    case "admin-reservations": return <AdminReservationsPage/>;
    case "audit": return <AuditPage/>;
    case "integrations": return <IntegrationsPage/>;
    case "profile": return <ProfilePage user={user}/>;
    case "notifications": return <NotificationsPage/>;
    case "reports": return <ReportsPage/>;
  }
}
