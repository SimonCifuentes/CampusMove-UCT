"use client";
import { AlertCircle, Inbox, X } from "lucide-react";
import { cloneElement, isValidElement, useEffect, useId, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";

export function Heading({ kicker, title, description, actions }: { kicker: string; title: string; description?: string; actions?: React.ReactNode }) {
  return <div className="page-heading"><div><p className="eyebrow">{kicker}</p><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="heading-actions">{actions}</div>}</div>;
}
export function Panel({ title, subtitle, action, children, className = "", id }: { title?: string; subtitle?: string; action?: React.ReactNode; children: React.ReactNode; className?: string; id?: string }) {
  return <section id={id} className={`panel ${className}`}>{title && <div className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>}<div className="panel-body">{children}</div></section>;
}
export function Status({ value }: { value: string | null | undefined }) {
  const raw = value || "NO_DATA";
  const labels: Record<string, string> = {
    ALLOW: "Autorizado", APPROVED: "Aprobado", CONFIRMED: "Confirmado", OPEN: "Abierto", ACTIVE: "Activo", READ: "Leída", USED: "Utilizada",
    DENY: "Rechazado", DENIED: "Denegado", ERROR: "Error", INACTIVE: "Inactivo", CANCELLED: "Cancelado", CLOSED: "Cerrado", FULL: "Completo",
    PENDING: "Pendiente", PENDING_GUARD: "Pendiente de guardia", MANUAL_REVIEW: "Revisión manual", MAINTENANCE: "En mantenimiento", EXPIRED: "Vencido", NO_SHOW: "No se presentó",
    SIMULATOR: "Simulación", READ_ONLY: "Solo lectura", DISABLED: "Deshabilitado", LOW: "Baja", MEDIUM: "Media", HIGH: "Alta", UNKNOWN: "Sin determinar",
    ENTRY: "Entrada", EXIT: "Salida", BIDIRECTIONAL: "Bidireccional", COMPLETE: "Completa", MASKED: "Enmascarada", NULL: "Sin lectura", UNREADABLE: "Ilegible",
    READ_MASKED: "Lectura parcial", NEW: "Nueva", OPENED: "Apertura registrada", NOT_OPENED: "Sin apertura", NOT_EXECUTED: "No realizado", PENDING_INCONSISTENCY: "Inconsistencia pendiente",
    NO_DATA: "Sin datos", RECONCILED: "Conciliado", ESTIMATED: "Estimado", OUT_OF_ORDER: "Atrasado", DUPLICATE: "Duplicado",
  };
  const type = ["ALLOW", "APPROVED", "CONFIRMED", "OPEN", "ACTIVE", "READ", "USED", "SIMULATOR", "COMPLETE", "RECONCILED", "ESTIMATED"].includes(raw) ? "success" :
    ["DENY", "DENIED", "ERROR", "INACTIVE", "CANCELLED", "CLOSED", "FULL", "UNREADABLE", "NOT_OPENED", "NO_SHOW"].includes(raw) ? "danger" :
    ["PENDING", "PENDING_GUARD", "MANUAL_REVIEW", "MAINTENANCE", "EXPIRED", "LOW", "PENDING_INCONSISTENCY", "MASKED", "READ_MASKED", "NULL", "OUT_OF_ORDER", "DUPLICATE"].includes(raw) ? "warning" : "neutral";
  return <span className={`badge badge-${type}`}>{labels[raw] || raw.replaceAll("_", " ")}</span>;
}
export function Empty({ title = "Sin registros", text = "Todavía no hay información disponible para mostrar." }: { title?: string; text?: string }) {
  return <div className="empty"><span className="empty-icon"><Inbox size={22}/></span><strong>{title}</strong><p>{text}</p></div>;
}
export function Loading() { return <div className="panel panel-plain" aria-label="Cargando"><div className="skeleton skeleton-card"/><div className="skeleton"/><div className="skeleton"/><div className="skeleton"/></div>; }
export function ErrorBox({ error }: { error: unknown }) {
  return <div role="alert" className="info-strip error-strip"><AlertCircle size={17}/>{error instanceof Error ? error.message : "No se pudo cargar la información."}</div>;
}
export function Modal({ title, onClose, children, size = "default" }: { title: string; onClose: () => void; children: React.ReactNode; size?: "default" | "wide" }) {
  const mounted = useSyncExternalStore(() => () => {}, () => true, () => false);
  useEffect(() => { if (!mounted) return; const fn = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); }; document.addEventListener("keydown", fn); return () => document.removeEventListener("keydown", fn); }, [mounted, onClose]);
  useEffect(() => { if (!mounted) return; const previous = document.body.style.overflow; document.body.style.overflow = "hidden"; return () => { document.body.style.overflow = previous; }; }, [mounted]);
  if (!mounted) return null;
  return createPortal(<div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><div className={`dialog ${size === "wide" ? "dialog-wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
    <div className="dialog-head"><h2>{title}</h2><button className="icon-button" aria-label="Cerrar" onClick={onClose}><X size={20}/></button></div><div className="dialog-body">{children}</div>
  </div></div>, document.body);
}
export function useNotice() {
  const [notice, setNotice] = useState<{ message: string; error: boolean } | null>(null);
  useEffect(() => { if (!notice) return; const timer = setTimeout(() => setNotice(null), 5000); return () => clearTimeout(timer); }, [notice]);
  const notify = (message: string, error = false) => setNotice({ message, error });
  const element = notice && <div role="status" className={`toast ${notice.error ? "toast-error" : ""}`}>{notice.message}</div>;
  return { notify, notice: element };
}
export function Field({ label, children, error }: { label: string; children: React.ReactNode; error?: string }) {
  const id = useId();
  return <div className="field"><label htmlFor={id}>{label}</label>{isValidElement(children) ? cloneElement(children as React.ReactElement<{ id?: string }>, { id }) : children}{error && <span className="field-error">{error}</span>}</div>;
}
export function Metric({ label, value, footer, icon }: { label: string; value: string | number; footer?: string; icon?: React.ReactNode }) {
  return <div className="panel metric"><span className="metric-label">{label}</span><div className="metric-value">{value}</div><div className="metric-footer">{footer || "Datos actualizados"}</div><span className="metric-icon">{icon}</span></div>;
}
