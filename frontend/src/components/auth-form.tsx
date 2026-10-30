"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { zodResolver } from "@hookform/resolvers/zod";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { useState } from "react";
import { ShieldCheck } from "lucide-react";
import { ApiError, userSchema } from "@/lib/api";
import { Field } from "./ui";

const loginSchema = z.object({ email: z.email("Correo no válido"), password: z.string().min(1, "Ingresa la contraseña"), remember_me: z.boolean() });
const registerSchema = z.object({ email: z.email("Correo no válido"), password: z.string().min(12, "Mínimo 12 caracteres"), full_name: z.string().min(2, "Ingresa tu nombre"), rut: z.string().min(8, "Ingresa tu RUT").max(12), career: z.string().trim().min(2, "Ingresa tu carrera").max(120) });
type Login = z.infer<typeof loginSchema>;
type Register = z.infer<typeof registerSchema>;

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const login = useForm<Login>({ resolver: zodResolver(loginSchema), defaultValues: { remember_me: false } });
  const register = useForm<Register>({ resolver: zodResolver(registerSchema) });
  async function send(path: string, body: unknown) {
    const response = await fetch(`/api/session/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new ApiError(response.status, payload.detail);
    return payload;
  }
  async function submit(data: Login | Register) {
    setError(""); setLoading(true);
    try {
      if (mode === "register") await send("register", data);
      const credentials = mode === "login" ? data as Login : { email: data.email, password: data.password, remember_me: false };
      const user = userSchema.parse(await send("login", credentials));
      router.replace(user.roles.includes("ADMIN") || user.roles.includes("GUARD") ? "/dashboard" : "/dashboard");
      router.refresh();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "No se pudo iniciar sesión."); }
    finally { setLoading(false); }
  }
  return <div className="auth-layout"><div className="auth-hero">
    <div className="brand"><span className="brand-mark"><ShieldCheck size={21}/></span><span><strong>CampusMove</strong><small>Movilidad UCT</small></span></div>
    <div className="auth-hero-content"><p className="eyebrow">PLATAFORMA INSTITUCIONAL</p><h2>Tu espacio, siempre en movimiento.</h2><p>Gestiona reservas, vehículos y accesos a estacionamientos y bicicleteros desde una sola plataforma.</p></div>
    <div className="auth-hero-bottom">UNIVERSIDAD CATÓLICA DE TEMUCO · SISTEMA DE MOVILIDAD</div>
  </div><div className="auth-form-side"><div className="auth-panel">
    <div className="auth-mark"><span/> ACCESO SEGURO</div>
    <h1>{mode === "login" ? "Bienvenido de nuevo" : "Crea tu cuenta"}</h1>
    <p>{mode === "login" ? "Ingresa tus credenciales para continuar." : "El registro público crea únicamente una cuenta de usuario."}</p>
    <form onSubmit={mode === "login" ? login.handleSubmit(submit) : register.handleSubmit(submit)}>
      {mode === "register" && <Field label="Nombre completo" error={register.formState.errors.full_name?.message}><input autoComplete="name" {...register.register("full_name")}/></Field>}
      {mode === "register" && <><Field label="RUT" error={register.formState.errors.rut?.message}><input autoComplete="off" placeholder="12.345.678-5" maxLength={12} {...register.register("rut")}/></Field><Field label="Carrera" error={register.formState.errors.career?.message}><input autoComplete="organization-title" maxLength={120} placeholder="Ej.: Ingeniería Civil" {...register.register("career")}/></Field><p className="muted small">El RUT y la carrera solo son visibles para Administración.</p></>}
      <Field label="Correo electrónico" error={mode === "login" ? login.formState.errors.email?.message : register.formState.errors.email?.message}><input type="email" autoComplete="email" {...(mode === "login" ? login.register("email") : register.register("email"))}/></Field>
      <Field label="Contraseña" error={mode === "login" ? login.formState.errors.password?.message : register.formState.errors.password?.message}><input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} {...(mode === "login" ? login.register("password") : register.register("password"))}/></Field>
      {mode === "login" && <label className="checkbox-line remember-session"><input type="checkbox" {...login.register("remember_me")}/><span><strong>Mantener sesión iniciada</strong><small>En este dispositivo por 30 días o hasta cerrar sesión.</small></span></label>}
      {error && <div role="alert" className="info-strip error-strip" style={{ marginBottom: 14 }}>{error}</div>}
      <button className="button button-primary button-full" disabled={loading}>{loading ? "Procesando…" : mode === "login" ? "Iniciar sesión" : "Registrarme"}</button>
    </form>
    <div className="auth-bottom">{mode === "login" ? <>¿Aún no tienes cuenta? <Link href="/register">Regístrate</Link></> : <>¿Ya tienes cuenta? <Link href="/login">Inicia sesión</Link></>}</div>
  </div></div></div>;
}
