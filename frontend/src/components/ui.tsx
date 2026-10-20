"use client";
import { AlertCircle, Inbox, X } from "lucide-react";
import { cloneElement, isValidElement, useEffect, useId, useState } from "react";

export function Heading({ kicker, title, description, actions }: { kicker: string; title: string; description?: string; actions?: React.ReactNode }) {
  return <div className="page-heading"><div><p className="eyebrow">{kicker}</p><h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="heading-actions">{actions}</div>}</div>;
}
export function Panel({ title, subtitle, action, children, className = "" }: { title?: string; subtitle?: string; action?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return <section className={`panel ${className}`}>{title && <div className="panel-head"><div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>}<div className="panel-body">{children}</div></section>;
}
export function Status({ value }: { value: string | null | undefined }) {
  const text = value || "SIN DATOS";
  const type = ["ALLOW", "APPROVED", "CONFIRMED", "OPEN", "ACTIVE", "READ", "USED"].includes(text) ? "success" :
    ["DENY", "DENIED", "ERROR", "INACTIVE", "CANCELLED", "CLOSED", "FULL"].includes(text) ? "danger" :
    ["PENDING", "PENDING_GUARD", "MANUAL_REVIEW", "MAINTENANCE", "EXPIRED"].includes(text) ? "warning" : "neutral";
  return <span className={`badge badge-${type}`}>{text.replaceAll("_", " ")}</span>;
}
export function Empty({ title = "Sin registros", text = "Todavía no hay información disponible para mostrar." }: { title?: string; text?: string }) {
  return <div className="empty"><span className="empty-icon"><Inbox size={22}/></span><strong>{title}</strong><p>{text}</p></div>;
}
export function Loading() { return <div className="panel panel-plain" aria-label="Cargando"><div className="skeleton skeleton-card"/><div className="skeleton"/><div className="skeleton"/><div className="skeleton"/></div>; }
export function ErrorBox({ error }: { error: unknown }) {
  return <div role="alert" className="info-strip error-strip"><AlertCircle size={17}/>{error instanceof Error ? error.message : "No se pudo cargar la información."}</div>;
}
export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: React.ReactNode }) {
  useEffect(() => { const fn = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); }; document.addEventListener("keydown", fn); return () => document.removeEventListener("keydown", fn); }, [onClose]);
  return <div className="dialog-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}><div className="dialog" role="dialog" aria-modal="true" aria-label={title}>
    <div className="dialog-head"><h2>{title}</h2><button className="icon-button" aria-label="Cerrar" onClick={onClose}><X size={20}/></button></div><div className="dialog-body">{children}</div>
  </div></div>;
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
