# Respaldo y recuperación PostgreSQL

Los comandos siguientes usan variables y no imprimen credenciales. Guarda los respaldos en una ubicación privada fuera del repositorio y fuera de carpetas sincronizadas públicamente. No incluyas `.env` ni el archivo de respaldo en Git.

## Crear un respaldo consistente

En PowerShell, desde la raíz del proyecto:

```powershell
$backup = Join-Path $env:USERPROFILE "CampusMove-backups\campusmove-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
New-Item -ItemType Directory -Force (Split-Path $backup) | Out-Null
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc -f /tmp/campusmove-backup.dump'
if ($LASTEXITCODE -ne 0) { throw "pg_dump falló" }
docker compose cp db:/tmp/campusmove-backup.dump $backup
if ($LASTEXITCODE -ne 0) { throw "No se pudo copiar el respaldo" }
docker compose exec -T db rm -f /tmp/campusmove-backup.dump
```

El contenedor expone sus variables de base sin mostrarlas. Protege el archivo con permisos y cifrado adecuados a la política UCT. Conserva además una copia fuera del equipo local, según la política institucional.

## Comprobar y restaurar

Primero revisa el catálogo del dump sin restaurar:

```powershell
docker compose cp $backup db:/tmp/campusmove-backup-check.dump
docker compose exec -T db pg_restore -l /tmp/campusmove-backup-check.dump
docker compose exec -T db rm -f /tmp/campusmove-backup-check.dump
```

Para recuperación, crea una base PostgreSQL nueva y aislada y restaura allí con `pg_restore --no-owner --no-privileges --dbname=<base_de_recuperacion>`. Configura autenticación por `.pgpass` temporal protegido o mecanismo equivalente; no pongas contraseñas en historial de comandos. Comprueba `alembic current`, salud de la aplicación, conteos de tablas y una muestra funcional antes de cualquier cambio de producción.

No se ejecutó restauración en este trabajo. Nunca se ha de validar un respaldo sobrescribiendo la base activa. `docker compose down` conserva el volumen; `docker compose down -v`, `docker volume rm` y truncados destruyen datos y no forman parte del procedimiento de actualización.
