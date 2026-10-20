import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "UCT Movilidad · Gestión de accesos",
  description: "Reservas y control de acceso de estacionamientos y bicicleteros UCT",
  icons: { icon: "/uct-mark.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="es"><body>{children}</body></html>;
}
