# RankingDBA v1.1.0

RankingDBA es una aplicación de escritorio para analizar el ranking diario de consumo de bases de datos: muestra qué procedimientos o sentencias consumen más recursos, compara con la captura anterior disponible, permite abrir el detalle de cada elemento, consultar su historial, generar gráficos y exportar los resultados a CSV.

Esta versión **v1.1.0** es una extensión y evolución de **RankingDBA** original, creado por **mpradovorpahl-droid**:

- Repositorio original: <https://github.com/mpradovorpahl-droid/RankingDBA>
- Creador original: <https://www.youtube.com/@elpelaodb>

La versión original que sirvió de base fue **RankingDBA v1.0.13**, una aplicación de un solo archivo (`ranking.py`) para Windows y SQL Server. RankingDBA v1.1.0 conserva su flujo y comportamiento en SQL Server, y lo amplía a Linux, a otros motores de base de datos, a captura manual/CLI y a una arquitectura mantenible con pruebas.

## Proveedores soportados

| Proveedor | Fuente de captura / agrupación | Métricas principales | Valores no disponibles | Guía |
|---|---|---|---|---|
| SQL Server | `bd_binn.dbo.FullProcesos_2300`; ranking por `NombreSP`, detalle por `TextoSQL` | IO lógico y CPU total/promedio | `—` en la interfaz; `N/D` donde no hay dato | Sección SQL Server y `docs/pruebas-manuales.md` |
| PostgreSQL 13+ | `pg_stat_statements`; sentencia/fingerprint (`huella`), detalle por base/usuario | Tiempo y bloques compartidos | CPU y antigüedad del plan `N/D` | `docs/postgresql.md` |
| MySQL | `performance_schema`; digest y, si existe, fuente adicional `Programa almacenado` | Tiempo, filas examinadas y CPU solo si la versión/consumer lo expone | IO por sentencia y antigüedad `N/D`; CPU `N/D` si no está disponible | `docs/mysql-mariadb.md` |
| MariaDB | `performance_schema`; digest y, si existe, fuente adicional `Programa almacenado` | Tiempo y filas examinadas | CPU, IO por sentencia y antigüedad `N/D` | `docs/mysql-mariadb.md` |
| Oracle 12.1+ | `V$SQL` con asociación a objetos PL/SQL cuando están disponibles los identificadores; fallback `V$SQLSTATS`; agrupación por `SQL_ID:PLAN_HASH_VALUE` | Tiempo, CPU y buffer gets (microsegundos convertidos explícitamente a ms) | Antigüedad `N/D`; campos PL/SQL `N/D` en modo fallback | `docs/oracle.md` |

Todas las capturas mantienen la semántica original de contadores acumulados: varias capturas del mismo día se suman; no son deltas ni invocaciones reales. Los promedios se calculan dividiendo la suma de contadores entre la suma de llamadas o ejecuciones.

## Instalación rápida

Requisitos: Python 3.10 o superior con Tkinter. Las dependencias se declaran en `pyproject.toml` mediante extras por proveedor:

```fish
# Linux (Fedora, fish)
python3 -m venv .venv
source .venv/bin/activate.fish
# En bash: source .venv/bin/activate
python -m pip install -e ".[sqlserver,postgresql,mysql,oracle]"
python ranking.py
```

```powershell
# Windows
py -m venv .venv
.venv\Scripts\activate
py -m pip install -e ".[sqlserver,postgresql,mysql,oracle]"
py ranking.py
```

Instalación por proveedor:

- SQL Server: `python -m pip install -e ".[sqlserver]"` y Microsoft ODBC Driver 18 for SQL Server instalado en el sistema.
- PostgreSQL: `python -m pip install -e ".[postgresql]"` y extensión `pg_stat_statements` habilitada.
- MySQL/MariaDB: `python -m pip install -e ".[mysql]"` (instala `PyMySQL` y `cryptography`) y `performance_schema` activo.
- Oracle: `python -m pip install -e ".[oracle]"`; `python-oracledb` en modo Thin no necesita Oracle Instant Client.

Guías detalladas: `docs/instalacion-linux.md`, `docs/postgresql.md`, `docs/mysql-mariadb.md` y `docs/oracle.md`.

Al abrir la aplicación aparece un diálogo para seleccionar el proveedor y conectar. La ventana principal solo se abre tras una conexión correcta; cancelar cierra la aplicación sin dejar una ventana vacía. La configuración no secreta se guarda por proveedor y nunca se guardan contraseñas ni contraseñas de wallet.

## Operación, scripts y permisos

### SQL Server

1. Instala Microsoft ODBC Driver 18 for SQL Server en el sistema. En Windows, un usuario vacío usa autenticación integrada de Windows; en Linux se requiere usuario y contraseña SQL. Para certificados autofirmados, activa la confianza en el certificado solo si conoces y autorizas el servidor.
2. En SSMS, con permisos de administración y en la instancia correcta, ejecuta `Scripts_SQL/01` a `04` en orden. Los scripts `02` y `03` son para instalación inicial: si los objetos ya existen, no los recrees sin revisar el impacto.
3. El job `MP_CapturaFullProcesos` usa como propietario el login que lo crea (debe ser un administrador autorizado), captura diariamente a las 23:30 y requiere SQL Server Agent iniciado. En SQL Server Express no hay Agent: ejecuta `05` manualmente.
4. Ejecuta `05` para generar una primera captura y verificar filas. Repite en días distintos para comparar rankings diarios. Varias capturas del mismo día se suman; no son deltas ni invocaciones reales del procedimiento.
5. Permisos mínimos:
   - Lectura de la aplicación: `SELECT` sobre `dbo.FullProcesos_2300` en `bd_binn`.
   - Captura: `VIEW SERVER STATE` o `VIEW SERVER PERFORMANCE STATE` (SQL Server 2022+) y escritura/borrado sobre la tabla.
6. La antigüedad de planes usa `DATEDIFF_BIG` (requiere SQL Server 2016+).

### PostgreSQL

1. Añade `pg_stat_statements` a `shared_preload_libraries` y reinicia PostgreSQL cuando corresponda.
2. Como administrador, ejecuta `Scripts_SQL/PostgreSQL/00_Habilitar_pg_stat_statements.sql` (o `CREATE EXTENSION IF NOT EXISTS pg_stat_statements`) y después `01` a `06` en orden.
3. Los scripts crean los roles `rankingdba_lector` y `rankingdba_capturador`; crea usuarios de login y asígnales el rol correspondiente. El rol de captura necesita `pg_read_all_stats` para leer estadísticas de otros usuarios.
4. Lectura: `SELECT` sobre `rankingdba.fullprocesos` mediante `rankingdba_lector`. Captura: `rankingdba_capturador` (`EXECUTE` + `INSERT`/`DELETE` + `pg_read_all_stats`).
5. La retención predeterminada es de 24 días y puede cambiarse al invocar `rankingdba.capturar_fullprocesos(dias)`. Detalles en `docs/postgresql.md`.

### MySQL y MariaDB

1. Activa `performance_schema` y el consumer `statements_digest`. La tabla `events_statements_summary_by_program` permite la fuente adicional `Programa almacenado`; en MySQL, el consumer `events_statements_cpu` y la columna `SUM_CPU_TIME` habilitan las métricas de CPU.
2. Ejecuta `Scripts_SQL/MySQL/01` a `06` o `Scripts_SQL/MariaDB/01` a `06` en orden como DBA. Los scripts crean la base `rankingdba`, la tabla de configuración de retención (24 días por defecto) y los roles `rankingdba_lector`/`rankingdba_capturador`.
3. Crea usuarios de login y activa el rol correspondiente. En MariaDB solo hay un rol activo por sesión; para una cuenta que consulte y capture usa `rankingdba_capturador` como rol predeterminado, ya que incluye `SELECT`.
4. Lectura: rol `rankingdba_lector`. Captura: rol `rankingdba_capturador` (`SELECT`/`INSERT`/`DELETE`, `EXECUTE` y lectura de las vistas/consumer de `performance_schema`).
5. La retención se cambia en `rankingdba.configuracion.dias_retencion`. Detalles en `docs/mysql-mariadb.md`.

### Oracle

1. Como DBA/SYSDBA, crea el usuario `RANKINGDBA` con `CREATE SESSION` y los roles `RANKINGDBA_LECTOR` y `RANKINGDBA_CAPTURADOR`.
2. Ejecuta `Scripts_SQL/Oracle/01` a `06` en orden en el PDB/service correcto. Los scripts crean objetos idempotentes, permisos mínimos sobre `SYS.V_$SQL`, `SYS.V_$SQLSTATS` y `SYS.ALL_OBJECTS`, y los procedimientos `AUTHID CURRENT_USER` de captura principal y fallback.
3. Crea usuarios de login y concédeles el rol correspondiente. Lectura: `RANKINGDBA_LECTOR` (`SELECT` sobre `RANKINGDBA.FULLPROCESOS`). Captura: `RANKINGDBA_CAPTURADOR` (`SELECT`/`INSERT`/`DELETE`, `EXECUTE` y acceso a vistas fijas).
4. La retención se cambia en `RANKINGDBA.CONFIGURACION.DIAS_RETENCION`. Soporta TCPS y wallet opcionales (la wallet requiere TCPS). Detalles en `docs/oracle.md`.

### Seguridad y datos sensibles

Las capturas incluyen texto SQL y pueden contener información sensible de la instancia o base de datos. Protege la base de capturas y los CSV exportados. No incluyas datos ni credenciales de producción en el repositorio. Todas las capturas eliminan registros más antiguos que la retención configurada (24 días por defecto). La aplicación no instala extensiones, no reinicia motores ni modifica parámetros del servidor.

## Comportamiento y conceptos clave

- Las consultas diarias usan un rango desde medianoche inclusive hasta la medianoche siguiente exclusiva; `NULLIF` evita división por cero.
- Los totales son contadores acumulados de sentencias, no deltas ni invocaciones reales; varias capturas del mismo día se suman.
- El CSV exporta las filas filtradas/visibles de la grilla.
- En el detalle, una variación positiva en el ranking indica que el elemento bajó de puesto; una mejora positiva de IO indica menor IO promedio. Sin comparación o con denominador cero se muestra `—` (SQL Server) o `N/D` (resto de proveedores).
- Las sentencias ausentes en la captura actual no aparecen; los textos modificados se consideran nuevos.
- Al navegar por fechas en el detalle se actualizan ranking y comparación en la misma ventana; si el SP no aparece en una fecha se muestra la grilla vacía.
- La posición histórica se calcula sobre todos los elementos antes de filtrar al seleccionado, usando el mismo orden que el ranking diario. Al pasar el mouse por un punto del gráfico de posición se muestra `Puesto N` y desaparece al alejarse.
- La barra inferior muestra filas históricas aproximadas (metadatos), filas exactas del día y antigüedad máxima del plan respecto de `FechaCaptura`. Detecta nombres habituales de columna de creación; si no existe, indica que no está disponible y no modifica el esquema.
- Al volver a abrir la aplicación se precarga el último proveedor y sus datos no secretos, pero no se conecta automáticamente ni guarda contraseñas.

## Cambios y mejoras respecto a la versión original (v1.0.13)

### 1. Portabilidad a Linux y empaquetado multiplataforma

La versión original era un único `ranking.py` pensado para Windows, con `requirements.txt` y `crear_exe.bat`.

- Se separó la aplicación en el paquete `rankingdba/` (`app.py`, `config.py`, `models.py`, `capture.py`, `ui/`, `providers/`), dejando `ranking.py` como lanzador compatible.
- Se añadió soporte para ejecutar en Linux (Fedora y Ubuntu/Debian) además de Windows.
- La configuración usa rutas por plataforma:
  - Windows: `%LOCALAPPDATA%\RankingDBA\connection.json`.
  - Linux: `${XDG_CONFIG_HOME:-~/.config}/rankingdba/connection.json`.
  - Escritura atómica y permisos `0600` en POSIX.
- En Linux, SQL Server exige usuario/contraseña SQL; ya no se asume autenticación integrada de Windows.
- `pyproject.toml` es la fuente única de dependencias, con extras `sqlserver`, `postgresql`, `mysql`, `oracle`, `dev` y `build`.
- Se añadió `scripts/build.py` como build común de PyInstaller, `crear_binario.sh` para Linux y el `crear_exe.bat` actualizado para Windows. El ejecutable conserva el nombre `dist\RankingDBA.exe` en Windows y genera `dist/RankingDBA` en Linux.
- Se eliminó `requirements.txt` en favor de `pyproject.toml`.

### 2. Arquitectura de proveedores y nueva interfaz de inicio

La versión original estaba acoplada a SQL Server dentro de `App`.

- Se introdujo un contrato común de proveedor (`BaseProvider`) y un registro de proveedores (`providers/registry.py`).
- La interfaz dejó de construir SQL, cadenas de conexión y lógica de métricas específicas de SQL Server.
- Nuevo diálogo inicial de proveedor y conexión:
  - Selector de SQL Server, PostgreSQL, MySQL, MariaDB u Oracle.
  - Formulario dinámico con campos según el proveedor.
  - Prueba de conexión en segundo plano; la ventana principal se abre solo si la conexión es correcta.
  - Cancelar cierra la aplicación sin abrir una ventana principal vacía.
  - Precarga el último proveedor y datos no secretos al volver a abrir.
- Los drivers se importan de forma diferida; la aplicación y las pruebas pueden abrirse sin todos los drivers instalados y muestran un mensaje claro si falta el de un proveedor.
- Nuevo botón **Cambiar conexión/proveedor** en la ventana principal.

### 3. Interfaz generalizada según capacidades del motor

- Columnas, títulos, etiquetas de búsqueda, notas y gráficos se generan dinámicamente según el proveedor y la fuente activa.
- Se añadió selector de **fuente de agrupación** (`Agrupar por`) cuando el proveedor ofrece más de una, como `Sentencia/digest` y `Programa almacenado` en MySQL/MariaDB.
- Se añadió selector de **métrica de ranking** cuando el motor ofrece varias métricas (tiempo, filas examinadas, CPU, buffer gets, etc.).
- Los historiales muestran solo los gráficos disponibles para el proveedor; por ejemplo, PostgreSQL no muestra CPU y Oracle añade buffer gets.
- Los valores no disponibles se muestran como `N/D` (PostgreSQL, MySQL, MariaDB, Oracle) o `—` (SQL Server, para preservar el original), nunca como ceros.
- Se añadió control de sesiones: al cambiar de proveedor se descartan respuestas pendientes de workers anteriores, se limpian fechas/ranking/caché y se cierran las ventanas de detalle/historial abiertas.

### 4. Configuración versionada y seguridad

- La configuración pasó a un formato versionado con el último proveedor y un perfil no secreto por motor.
- El archivo plano anterior de SQL Server se migra automáticamente como perfil de SQL Server.
- Se guardan solo campos no secretos; nunca contraseñas, contraseñas de wallet ni otros secretos.
- El diálogo admite múltiples campos secretos (por ejemplo, contraseña de base y contraseña de wallet Oracle).
- Los errores de autenticación, permisos, TLS/SSL, dependencia faltante y configuración incompleta se traducen a mensajes claros y excepciones comunes de proveedor.

### 5. SQL Server: comportamiento original preservado

La implementación de SQL Server se conservó como `providers/sqlserver.py` manteniendo:

- Base fija `bd_binn` y tabla `dbo.FullProcesos_2300`.
- Ranking diario por `NombreSP`, orden `io_avg DESC, NombreSP`.
- Comparación con la fecha de captura anterior disponible y signos originales de variación/mejora.
- Detalle por `TextoSQL`, navegación por fechas, historiales de SP y de sentencia por `FechaCaptura` exacta.
- Tres gráficos históricos, etiquetas originales, formato CSV con `;` y `utf-8-sig`, y símbolo `—` para valores ausentes.
- Las consultas SQL originales, incluido el filtro `CONVERT(nvarchar(max), ...)` para textos largos ODBC y el manejo de `NULL`.
- Scripts `Scripts_SQL/01`–`05` existentes.
- Se añadió captura manual desde la interfaz (**Capturar ahora**) y por CLI, además de pruebas de regresión con fixtures.

### 6. PostgreSQL

- Nuevo proveedor completo con `psycopg` importado de forma diferida.
- Conexión por host, puerto, base, usuario, contraseña y `sslmode` validado.
- Captura y consulta desde `pg_stat_statements`:
  - Ranking por sentencia/fingerprint (`huella`).
  - Métricas de tiempo de ejecución y bloques compartidos (`shared_blks_hit + shared_blks_read`).
  - CPU y antigüedad del plan como `N/D`, sin valores inventados.
  - Detalle por base de datos y usuario.
  - Historial de sentencia agrupado por marca de tiempo exacta de captura.
  - Posición histórica calculada sobre todo el universo de sentencias antes de filtrar.
- Nuevos scripts `Scripts_SQL/PostgreSQL/00`–`07`:
  - Extensión `pg_stat_statements`, esquema/tabla/configuración, permisos por roles `rankingdba_lector` y `rankingdba_capturador`, función de captura transaccional, índices, captura inicial y programación opcional.
  - Retención configurable mediante el argumento `dias_retencion` (24 días por defecto).
- Documentación completa en `docs/postgresql.md`.
- Validado en vivo con PostgreSQL 16.

### 7. MySQL y MariaDB

- Nuevos proveedores separados `MySQLProvider` y `MariaDBProvider`, con base común.
- Conector `PyMySQL` + `cryptography` (se eligió por compatibilidad con Python 3.15; no se usa `mysql-connector-python`).
- Detección en tiempo de conexión de versión, columnas disponibles y consumers de `performance_schema`:
  - Fuente `Sentencia/digest` basada en `events_statements_summary_by_digest`.
  - Fuente opcional `Programa almacenado` cuando existe `events_statements_summary_by_program`; sus contadores no se mezclan con los de digest.
- Métricas:
  - Tiempo/ejecución con conversión explícita de picosegundos a milisegundos (`/ 1e9`).
  - Filas examinadas totales y promedio por ejecución.
  - CPU solo si la versión expone `SUM_CPU_TIME` y el consumer `events_statements_cpu` está habilitado; en MariaDB las versiones probadas no la exponen y se degrada a `N/D` sin columnas/gráficos de CPU.
  - IO por sentencia no se expone y se evita presentarlo como un valor inventado.
- TLS con modos `disabled`, `preferred`, `required`, `verify_ca` y `verify_identity`, y ruta `ssl_ca` para verificación.
- Detalle por esquema, historial exacto por captura y fuente de programas separada.
- Nuevos scripts independientes en `Scripts_SQL/MySQL/` y `Scripts_SQL/MariaDB/` (01–07):
  - Base `rankingdba`, tabla de configuración de retención (24 días por defecto), roles `rankingdba_lector`/`rankingdba_capturador`, procedimiento de captura con degradación de columnas opcionales, índices idempotentes, captura inicial y programación opcional.
  - En MariaDB se documenta que solo hay un rol activo por sesión y que el rol de captura incluye `SELECT` para permitir una sola cuenta de lectura y captura.
- Documentación completa en `docs/mysql-mariadb.md`.
- Validado en vivo con MySQL 8.0.46 y MariaDB 10.11.20.

### 8. Oracle

- Nuevo proveedor con `python-oracledb` en modo **Thin**, sin Oracle Instant Client y sin usar AWR.
- Conexión por host, puerto, `service_name`, usuario/contraseña; opciones de TCPS y wallet Oracle (directorio y contraseña de wallet) con validación de que wallet requiere TCPS.
- Detección de acceso a `V$SQL`, `V$SQLSTATS` y `ALL_OBJECTS`:
  - Captura preferente desde `V$SQL` agrupando por `SQL_ID:PLAN_HASH_VALUE`.
  - Asociación con objetos PL/SQL mediante `PROGRAM_ID = ALL_OBJECTS.OBJECT_ID` y `PROGRAM_LINE#` cuando están disponibles.
  - Fallback automático a `V$SQLSTATS` si `V$SQL` no está accesible, dejando los campos de esquema/PLSQL como `N/D`.
- Métricas de tiempo y CPU con conversión explícita de microsegundos a milisegundos (`/ 1000`) y buffer gets.
- Detalle por esquema/objeto PL/SQL, historial de sentencia por `FECHA_CAPTURA` exacta.
- Texto SQL completo desde `SQL_FULLTEXT`/CLOB (verificado con textos de más de 4000 caracteres).
- Nuevos scripts `Scripts_SQL/Oracle/01`–`07`:
  - Objetos idempotentes, retención configurable, roles `RANKINGDBA_LECTOR`/`RANKINGDBA_CAPTURADOR`, permisos mínimos sobre `SYS.V_$SQL`, `SYS.V_$SQLSTATS` y `SYS.ALL_OBJECTS`, procedimientos `AUTHID CURRENT_USER` (captura principal y fallback) e índices idempotentes.
- Documentación completa en `docs/oracle.md`.
- Validado en vivo con Oracle Free 23ai/26ai (versión de base 23.0.0.0.0).

### 9. Captura manual, CLI y operación

- Nuevo botón **Capturar ahora** con confirmación previa, estado ocupado, mensaje sobre la semántica de suma diaria y actualización de fechas/ranking/metadatos al finalizar.
- Nuevo CLI `rankingdba-capture --provider <sqlserver|postgresql|mysql|mariadb|oracle>`:
  - Solicita secretos con `getpass`.
  - Admite `--no-password` para autenticación del sistema, `.pgpass`, wallet o credenciales seguras sin interacción.
  - Nunca acepta contraseñas como argumento visible ni las guarda en JSON.
- Nuevo `scripts/smoke_provider.py` para verificar una conexión real por proveedor (ranking, detalle, historial y metadatos) usando el perfil guardado.
- La aplicación no instala extensiones, no habilita consumers, no reinicia motores ni modifica parámetros del servidor; los scripts SQL son operados por el administrador.
- Retención configurable: argumento en PostgreSQL, tabla `rankingdba.configuracion` en MySQL/MariaDB y `RANKINGDBA.CONFIGURACION` en Oracle.

### 10. Pruebas, CI y documentación

- Suite de pruebas automatizadas:
  - Pruebas unitarias de configuración/migración, sesiones, contrato de proveedores, consultas parametrizadas, degradación de métricas, CSV y errores.
  - Fixtures de regresión de SQL Server.
  - Pruebas de interfaz Tk en `tests/ui` (se omiten limpiamente si no hay display).
- Se pasó de no tener pruebas a **123 pruebas** (116 unitarias + 7 de interfaz), con validación en vivo adicional de PostgreSQL, MySQL, MariaDB y Oracle en contenedores.
- Nuevo `compose.yaml` de desarrollo con PostgreSQL, MySQL, MariaDB, Oracle Free y SQL Server (credenciales solo de laboratorio; scripts montados para PostgreSQL/MySQL/MariaDB).
- Nuevo workflow de CI `.github/workflows/ci.yml` con pruebas unitarias en Ubuntu, Windows y Fedora (contenedor), pruebas UI en Ubuntu con `xvfb-run` y compilación de binarios en Linux/Windows/Fedora.
- Documentación añadida/actualizada:
  - `README.md` (este archivo).
  - `docs/instalacion-linux.md`.
  - `docs/postgresql.md`.
  - `docs/mysql-mariadb.md`.
  - `docs/oracle.md`.
  - `docs/pruebas-manuales.md`.
  - `docs/matriz-pruebas.md`.

## Qué se conservó de la versión original

- El propósito y flujo principal de RankingDBA: ranking diario por entidad, comparación con la captura anterior disponible, detalle, historiales, gráficos y exportación CSV.
- El comportamiento y las consultas de SQL Server, incluidas sus etiquetas, orden, CSV y tratamiento de `NULL`/denominadores cero.
- La semántica de contadores acumulados y suma de capturas del mismo día.
- Los scripts SQL Server originales y el historial de comportamiento original incluido en este README.
- La configuración local sin almacenamiento de contraseñas.

## Historial de versiones originales

Notas de las versiones que precedieron a la extensión v1.1.0:

- **v1.0.4:** ranking diario por `NombreSP`, doble clic con historial diario y caché local; CSV exporta filas filtradas.
- **v1.0.5:** doble clic abre el ranking por `TextoSQL` del SP para la fecha seleccionada y la anterior disponible; historial del SP mediante botón. Seleccionar una fila muestra el SQL completo; el CSV de detalle incluye fechas y texto completo. Variación positiva = baja en ranking; mejora IO positiva = menor IO promedio. Sentencias ausentes en la captura actual no aparecen; textos modificados se consideran nuevos. Sin comparación o denominador cero se muestra `—`.
- **v1.0.8:** historial simplificado a dos gráficos verticales (IO y CPU promedio por ejecución); consulta directa del SP agrupada por día sin reconstruir rankings históricos. Fechas sin datos como huecos. Doble clic en una sentencia del ranking interno abre su historial por `FechaCaptura` exacta con exportación CSV. Corrección: conversión explícita a `nvarchar(max)` en ambos lados del filtro `TextoSQL` para parámetros ODBC largos.
- **v1.0.9:** flechas en detalle para navegar por las fechas disponibles del motor, actualizando ranking y comparación en la misma ventana; si el SP no aparece en una fecha, grilla vacía.
- **v1.0.10:** tercer gráfico de posición histórica por IO promedio, mismo orden que el ranking diario (`IO DESC`, `NombreSP`); posiciones calculadas sobre todos los SP antes de filtrar; etiquetas inicial/final con universo diario; sin cambios de esquema.
- **v1.0.11:** elimina etiquetas fijas del ranking histórico; al pasar el mouse sobre un punto muestra solo `Puesto N` y desaparece al alejarse; sin cambios SQL ni dependencias.
- **v1.0.12:** barra inferior con filas históricas aproximadas (metadatos), filas exactas del día y edad máxima del plan respecto de `FechaCaptura`; se actualiza al consultar una fecha y no en cada cambio de página; detecta nombres habituales de columna de creación y, si no existe, indica que no está disponible; sin cambios de esquema.
- **v1.0.13 (edición original para miembros del canal):** primera apertura con Conectar e indicación de la propia instancia SQL Server; las siguientes aperturas precargan el último servidor, driver, usuario y opción de certificado cuya consulta de capturas fue exitosa. No se conecta automáticamente ni guarda la contraseña. Configuración local original `%LOCALAPPDATA%\RankingDBA\connection.json`; base fija `bd_binn`.

## Estado de validación

- **Verificado localmente en Fedora 45 (Python 3.15):**
  - 123 pruebas pasaron con display (116 unitarias + 7 UI); sin display, 117 pasaron y 6 UI se omitieron limpiamente.
  - Compilación Linux con PyInstaller y arranque de `dist/RankingDBA` con todos los drivers incluidos.
  - Conexiones y operaciones reales en contenedores: PostgreSQL 16, MySQL 8.0.46, MariaDB 10.11.20 y Oracle Free 23ai/26ai (23.0.0.0.0).
- **Preparado pero pendiente de ejecución real en infraestructura externa:**
  - Pruebas en Windows y en Ubuntu/Debian (definidas en `.github/workflows/ci.yml`).
  - Conexión real contra una instancia SQL Server (los scripts y la regresión unitaria están cubiertos; el servicio está incluido en `compose.yaml`).
  - Prueba de conexión real desde el `.exe` de Windows firmado/empaquetado en una máquina Windows.

La matriz detallada está en `docs/matriz-pruebas.md` y los pasos manuales por motor en `docs/pruebas-manuales.md`.

## Estructura del proyecto

```text
ranking.py                         # Lanzador compatible
rankingdba/
├── app.py                         # Ventana principal, vistas y gráficos
├── capture.py                     # CLI de captura
├── config.py                      # Configuración versionada y migración
├── models.py                      # Modelos y utilidades comunes
├── ui/connection.py               # Diálogo de proveedor y conexión
└── providers/
    ├── base.py                    # Contrato de proveedor
    ├── registry.py                # Registro de proveedores
    ├── sqlserver.py
    ├── postgresql.py
    ├── mysql_common.py
    ├── mysql.py
    ├── mariadb.py
    └── oracle.py
Scripts_SQL/                       # Scripts SQL Server y de PostgreSQL/MySQL/MariaDB/Oracle
tests/unit/                        # Pruebas unitarias
tests/ui/                          # Pruebas de interfaz Tk
docs/                              # Guías de instalación y matrices de pruebas
compose.yaml                       # Entorno de desarrollo con los cinco motores
scripts/build.py                   # Build común con PyInstaller
scripts/smoke_provider.py          # Smoke test de conexión real
```
