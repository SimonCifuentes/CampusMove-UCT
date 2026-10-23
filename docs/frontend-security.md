# Seguridad de dependencias frontend

Revisión realizada el 23 de octubre de 2026. La versión fijada anteriormente era Next.js `16.4.0`, incluida con el rango `^16.4.0`; se fijó Next.js `16.4.2` exactamente y se actualizó `package-lock.json`. El parche `16.4.1` de Next.js aborda los avisos publicados el 14 de octubre de 2026; `16.4.2` es el parche estable posterior en la rama 16.4. La app no usa `next/image`; de todos modos se actualizó el framework completo para mantenerlo en una versión corregida.

Se actualizó también Vitest `4.1.11` a `4.1.12` en respuesta a dos avisos moderados de la versión anterior. `npm audit fix` encontró un error interno de npm («Cannot read properties of null (reading 'edgesOut')»), por lo que las dos dependencias directas se actualizaron a versiones parcheadas con instalación controlada. Después de ese cambio, `npm audit` reportó cero vulnerabilidades.

Versiones finales fijadas:

- `next`: `16.4.2`
- `vitest`: `4.1.12`

Antes del despliegue, ejecutar en Node.js compatible `npm ci`, `npm run typecheck`, `npm run lint`, `npm run test`, `npm run build` y `npm audit`. La rama Next 16 declara Node `>=20.9`; una herramienta de lint transitiva requiere Node `^20.19.0 || ^22.13.0 || >=24`, por lo que el equipo local debe usar Node 20.19+ o 22.13+ para evitar incompatibilidad de motor.

Referencias oficiales:

- [Actualización de seguridad Next.js del 14 de octubre de 2026](https://nextjs.org/blog/nextjs-security-update-october-14-2026)
- [Release estable Next.js 16.4.2](https://github.com/vercel/next.js/releases/tag/v16.4.2)
- [Avisos de seguridad de Vitest](https://github.com/vitest-dev/vitest/security/advisories)
