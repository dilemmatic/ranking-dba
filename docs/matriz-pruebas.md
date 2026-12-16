# Matriz de pruebas y entorno de desarrollo

## Comandos de verificación

```bash
# Pruebas unitarias (sin base de datos ni display)
python -m pytest tests/unit -q

# Pruebas de interfaz Tk en Linux sin monitor
xvfb-run -a python -m pytest tests/ui -q

# Suite completa (las pruebas UI se omiten si no hay display)
python -m pytest -q

# Compilación nativa (PyInstaller no compila de forma cruzada)
python scripts/build.py
./crear_binario.sh        # Linux -> dist/RankingDBA
crear_exe.bat             # Windows -> dist\RankingDBA.exe

# Smoke de un proveedor con el perfil guardado (pide secretos por teclado)
python scripts/smoke_provider.py --provider postgresql
python scripts/smoke_provider.py --provider oracle --no-password
```

Las pruebas unitarias cubren configuración/migración, sesiones, contrato de proveedores, consultas parametrizadas, degradación de métricas, CSV y captura. Las pruebas UI cubren selector inicial, campos dinámicos, dependencia ausente, cancelación, conexión en segundo plano, cambio de proveedor/cierre de ventanas, captura manual y exportación Unicode.

## Matriz de proveedores

| Proveedor | Captura / agrupación | Métricas principales | Valores no disponibles | Scripts | Validación en vivo realizada |
|---|---|---|---|---|---|
| SQL Server | `bd_binn.dbo.FullProcesos_2300`; agrupa por `NombreSP`, detalle por `TextoSQL` | IO lógico y CPU total/promedio | `—` en UI; antigüedad real del plan | `Scripts_SQL/01`–`05` (existentes) | Pendiente de instancia SQL Server real en este entorno; regresión unitaria preservada y servicio incluido en `compose.yaml` |
| PostgreSQL | `pg_stat_statements`; sentencia/fingerprint (`huella`), detalle por base/usuario | Tiempo y bloques compartidos | CPU y antigüedad `N/D` | `Scripts_SQL/PostgreSQL/00`–`06` | PostgreSQL 16-alpine en Podman: scripts 00–06, captura, dos fechas, ranking, detalle, historial, permisos y retención configurable |
| MySQL | `performance_schema` digest y programa almacenado opcional | Tiempo, filas examinadas y CPU solo si `SUM_CPU_TIME` + consumer `events_statements_cpu` | IO por sentencia y antigüedad `N/D`; CPU `N/D` si no está disponible | `Scripts_SQL/MySQL/01`–`06` | MySQL 8.0.46 en Podman: scripts 01–06 idempotentes, digest+programa, CPU on/off, permisos y TLS |
| MariaDB | `performance_schema` digest y programa almacenado opcional | Tiempo y filas examinadas | CPU, IO por sentencia y antigüedad `N/D` | `Scripts_SQL/MariaDB/01`–`06` | MariaDB 10.11.20 en Podman: scripts 01–06 idempotentes, digest+programa, `performance_schema=OFF`, permisos y rol único |
| Oracle | `V$SQL` preferente con asociación PL/SQL (`PROGRAM_ID`/`PROGRAM_LINE#`); fallback `V$SQLSTATS`; agrupa por `SQL_ID:PLAN_HASH_VALUE` | Tiempo, CPU y buffer gets (µs→ms explícito) | Antigüedad `N/D`; campos PL/SQL `N/D` en fallback | `Scripts_SQL/Oracle/01`–`06` | Oracle Free 23ai/26ai (23.0.0.0.0) en Podman: scripts 01–06 idempotentes, CLOB >4000, procedimiento PL/SQL, fallback V$SQLSTATS, permisos y binds |

Todas las capturas conservan la semántica acumulada: varias capturas del mismo día se suman y los promedios se ponderan por llamadas.

## Matriz de sistemas operativos y empaquetado

| Plataforma | Pruebas unitarias | Pruebas UI | Binario | Estado en este entorno |
|---|---|---|---|---|
| Fedora 45 (Linux, Python 3.15) | Sí | Sí con `DISPLAY`/Tk | `dist/RankingDBA` + arranque verificado; PyInstaller incluye los 4 drivers | Verificado localmente: 123 pruebas pasaron (116 unitarias + 7 UI); conexiones reales a PostgreSQL, MySQL, MariaDB y Oracle mediante Podman |
| Ubuntu / Debian | Definido en CI (`ubuntu-latest`) | Definido en CI con `xvfb-run` | Build Linux en CI | Pendiente de ejecución del workflow en infraestructura GitHub; no ejecutado en este entorno |
| Windows | Definido en CI (`windows-latest`) | Manual (requiere escritorio) | `scripts/build.py` / `crear_exe.bat` -> `RankingDBA.exe` en CI | Pendiente de ejecución en Windows real/CI desde este entorno |
| Fedora CI | Definido en job contenedor `fedora:latest` | Manual/`xvfb-run` en host Linux | Build Linux en contenedor Fedora | Workflow definido en `.github/workflows/ci.yml` |

CI: `.github/workflows/ci.yml` ejecuta pruebas unitarias en Ubuntu, Windows y Fedora (contenedor), UI en Ubuntu con `xvfb-run`, y compila binarios en Ubuntu, Windows y Fedora. El binario y las conexiones reales de SQL Server/Windows/Ubuntu deben completarse en la matriz de CI o máquinas reales antes de una release pública.

## Entorno de contenedores de desarrollo

`compose.yaml` levanta los cinco motores con credenciales **solo de laboratorio**. No uses estas contraseñas fuera de desarrollo.

| Servicio | Puerto host | Credenciales de desarrollo | Inicialización |
|---|---|---|---|
| `postgres` | `55432` | usuario `rankingdba` / contraseña `rankingdba_dev` / base `rankingdba` | Monta `Scripts_SQL/PostgreSQL` (00–06) en `/docker-entrypoint-initdb.d` y precarga `pg_stat_statements` |
| `mysql` | `53306` | `root` / `root_dev` (host `%` solo dev) | Monta `Scripts_SQL/MySQL` (01–06) en `/docker-entrypoint-initdb.d` y activa `performance_schema` |
| `mariadb` | `53307` | `root` / `root_dev` | Monta `Scripts_SQL/MariaDB` (01–06) y activa `performance_schema=ON` |
| `oracle` | `51521` | `rankingdba` / `rankingdba`; service `FREEPDB1`; sysdba `oracle_dev` | Ejecutar `Scripts_SQL/Oracle/01`–`06` en `FREEPDB1` tras el arranque |
| `sqlserver` | `51433` | `sa` / `RankingDBA_Dev1!` | Ejecutar `Scripts_SQL/01`–`05` en `bd_binn` tras el arranque |

```bash
# Con Podman o Docker Compose
podman-compose up -d        # o: docker compose up -d
python scripts/smoke_provider.py --provider postgresql
```

La wallet Oracle, TCPS y certificados autofirmados se prueban en máquinas/entornos con esa configuración; no se incluyen credenciales reales ni datos de producción en el repositorio.

## Verificación manual

El checklist completo por proveedor está en `docs/pruebas-manuales.md`. Antes de publicar un binario, repetir el flujo de conexión, consulta, detalle, historial, captura manual y exportación desde el ejecutable generado en Windows, Ubuntu/Debian y Fedora, además de la conexión real a SQL Server si se publica esa plataforma.
