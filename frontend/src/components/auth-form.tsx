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

const loginSchema = z.object({ email: z.email("Correo no válido"), password: z.string().min(1, "Ingresa la contraseña") });
const registerSchema = loginSchema.extend({ full_name: z.string().min(2, "Ingresa tu nombre"), password: z.string().min(12, "Mínimo 12 caracteres") });
type Login = z.infer<typeof loginSchema>;
type Register = z.infer<typeof registerSchema>;

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const login = useForm<Login>({ resolver: zodResolver(loginSchema) });
  const register = useForm<Register>({ resolver: zodResolver(registerSchema) });
  async function send(path: string, body: unknown) {
    const response = await fetch(`/api/session/${path}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new ApiError(response.status, payload.detail);
    return payload;
  }
  async function submit(data: Register) {
    setError(""); setLoading(true);
    try {
      if (mode === "register") await send("register", data);
      const user = userSchema.parse(await send("login", { email: data.email, password: data.password }));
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
    <form onSubmit={mode === "login" ? login.handleSubmit((data) => submit(data as Register)) : register.handleSubmit(submit)}>
      {mode === "register" && <Field label="Nombre completo" error={register.formState.errors.full_name?.message}><input autoComplete="name" {...register.register("full_name")}/></Field>}
      <Field label="Correo electrónico" error={mode === "login" ? login.formState.errors.email?.message : register.formState.errors.email?.message}><input type="email" autoComplete="email" {...(mode === "login" ? login.register("email") : register.register("email"))}/></Field>
      <Field label="Contraseña" error={mode === "login" ? login.formState.errors.password?.message : register.formState.errors.password?.message}><input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} {...(mode === "login" ? login.register("password") : register.register("password"))}/></Field>
      {error && <div role="alert" className="info-strip error-strip" style={{ marginBottom: 14 }}>{error}</div>}
      <button className="button button-primary button-full" disabled={loading}>{loading ? "Procesando…" : mode === "login" ? "Iniciar sesión" : "Registrarme"}</button>
    </form>
    <div className="auth-bottom">{mode === "login" ? <>¿Aún no tienes cuenta? <Link href="/register">Regístrate</Link></> : <>¿Ya tienes cuenta? <Link href="/login">Inicia sesión</Link></>}</div>
  </div></div></div>;
}
