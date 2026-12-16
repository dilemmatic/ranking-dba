# Oracle

RankingDBA se conecta a Oracle con `python-oracledb` en modo **Thin**, sin necesitar Oracle Instant Client. Se soporta Oracle Database 12.1 o superior; la implementación fue validada contra la imagen gratuita Oracle Free 23ai/26ai (versión de base 23.0.0.0.0).

La aplicación no usa AWR ni requiere licencia Diagnostics Pack. No concede privilegios de administrador: la captura lee vistas dinámicas de rendimiento (`V$SQL` o `V$SQLSTATS`) y las tablas propias de RankingDBA.

## 1. Crear esquema, usuario y roles

Ejecuta como DBA/SYSDBA en el PDB o base de datos donde vivirá RankingDBA (por ejemplo `FREEPDB1` en Oracle Free). Crea el usuario propietario del esquema y los roles de grupo:

```sql
CREATE USER RANKINGDBA IDENTIFIED BY "<password_rankingdba>";
GRANT CREATE SESSION TO RANKINGDBA;

CREATE ROLE RANKINGDBA_LECTOR;
CREATE ROLE RANKINGDBA_CAPTURADOR;
```

Después crea usuarios de login separados según necesidad:

```sql
CREATE USER RANKINGDBA_APP IDENTIFIED BY "<password_app>";
GRANT CREATE SESSION TO RANKINGDBA_APP;
GRANT RANKINGDBA_CAPTURADOR TO RANKINGDBA_APP;

CREATE USER RANKINGDBA_READER IDENTIFIED BY "<password_reader>";
GRANT CREATE SESSION TO RANKINGDBA_READER;
GRANT RANKINGDBA_LECTOR TO RANKINGDBA_READER;
```

Los roles quedan activos por defecto. `RANKINGDBA_CAPTURADOR` incluye `SELECT` sobre las capturas, por lo que una cuenta que consulte y capture puede usar solo ese rol. `RANKINGDBA_LECTOR` es de solo lectura.

## 2. Ejecutar los scripts

Ejecuta los scripts en orden desde `Scripts_SQL/Oracle/` con un DBA/SYSDBA conectado al contenedor/PDB correspondiente. En Oracle Free con `sqlplus`:

```sql
ALTER SESSION SET CONTAINER = FREEPDB1;
@Scripts_SQL/Oracle/01_Crear_objetos.sql
@Scripts_SQL/Oracle/02_Permisos_lectura.sql
@Scripts_SQL/Oracle/03_Permisos_captura.sql
@Scripts_SQL/Oracle/04_Funcion_captura.sql
@Scripts_SQL/Oracle/05_Indices.sql
@Scripts_SQL/Oracle/06_Captura_inicial.sql
```

| Script | Función |
|---|---|
| `01_Crear_objetos.sql` | Crea `RANKINGDBA.CONFIGURACION` y `RANKINGDBA.FULLPROCESOS` de forma idempotente y siembra la retención (24 días). |
| `02_Permisos_lectura.sql` | Crea `RANKINGDBA_LECTOR` si falta y concede `SELECT` sobre la tabla de capturas. |
| `03_Permisos_captura.sql` | Crea `RANKINGDBA_CAPTURADOR`, concede `SELECT`/`INSERT`/`DELETE` sobre capturas y lectura de configuración, y concede `SELECT` sobre `SYS.V_$SQL`, `SYS.V_$SQLSTATS` y `SYS.ALL_OBJECTS` al rol y al esquema propietario (necesario para compilar los procedimientos `AUTHID CURRENT_USER`). |
| `04_Funcion_captura.sql` | Crea `RANKINGDBA.CAPTURAR_FULLPROCESOS` (desde `V$SQL`, con asociación PL/SQL) y `RANKINGDBA.CAPTURAR_FULLPROCESOS_VSQLSTATS` (fallback desde `V$SQLSTATS`) y concede `EXECUTE` al rol de captura. |
| `05_Indices.sql` | Crea índices sobre fecha, huella y SQL_ID de forma idempotente. |
| `06_Captura_inicial.sql` | Ejecuta una captura y muestra filas por fecha. |

`01`–`05` se pueden volver a ejecutar sobre una instalación existente. La retención se cambia con:

```sql
UPDATE RANKINGDBA.CONFIGURACION SET DIAS_RETENCION = 30 WHERE ID = 1;
```

## 3. Conectar desde la aplicación

Instala el extra:

```bash
python -m pip install -e ".[sqlserver,postgresql,mysql,oracle]"
```

Selecciona **Oracle** en el diálogo inicial y completa:

- Host, puerto (por defecto `1521`) y **service name** (por ejemplo `FREEPDB1`).
- Usuario y contraseña.
- **Usar TCPS (TLS)** si el servidor usa TLS.
- Campos opcionales de **wallet Oracle**: directorio de la wallet y contraseña de la wallet cuando corresponda. La wallet requiere TCPS.

La contraseña de base y la del wallet son secretos de sesión: nunca se guardan en `connection.json`. El perfil guarda solo host, puerto, service name, usuario, opción TCPS y ruta de wallet.

## 4. Detección y origen de captura

Al conectar, el proveedor detecta qué vistas son accesibles:

- Si puede leer `V$SQL` y `ALL_OBJECTS`, captura desde `V$SQL` y asocia cada SQL con el objeto PL/SQL mediante `PROGRAM_ID = ALL_OBJECTS.OBJECT_ID` y `PROGRAM_LINE#` cuando están disponibles.
- Si `V$SQL` no está accesible pero sí `V$SQLSTATS`, usa el procedimiento fallback `CAPTURAR_FULLPROCESOS_VSQLSTATS`. En ese modo no hay `PARSING_SCHEMA_NAME` ni asociación PL/SQL y esos campos quedan `NULL`/`N/D`.
- Si no puede acceder a ninguna vista, la lectura de capturas existentes sigue funcionando, pero **Capturar ahora** muestra un error de permisos o disponibilidad con la indicación de revisar `03_Permisos_captura.sql`.

`V$SQL` agrupa en la aplicación por `SQL_ID` y `PLAN_HASH_VALUE` (`huella = SQL_ID:PLAN_HASH_VALUE`). En la captura se guardan las filas de cursores por hijo y luego se agregan por huella; se filtran sentencias con `EXECUTIONS > 0`.

## 5. Métricas y semántica

- **Métrica de ranking predeterminada**: Tiempo/ejec. (ms). También disponibles: CPU/ejec. (ms) y Buffer gets/ejec.
- **Conversión explícita**: `ELAPSED_TIME` y `CPU_TIME` de Oracle están en microsegundos y se dividen entre `1000` al capturar para almacenarse en milisegundos.
- **Buffer gets**: lecturas lógicas de buffer; se muestran como total y promedio por ejecución, sin renombrarse como IO de disco.
- **Promedios ponderados**: `SUM(total) / NULLIF(SUM(llamadas), 0)`.
- **Texto SQL**: se guarda `SQL_FULLTEXT` como CLOB para mostrar la sentencia completa en el panel de detalle; el resumen de tabla se limita a 4000 caracteres. En Oracle, una cadena vacía equivale a `NULL`; no se transforma en cero.
- **Detalle**: agrupa por esquema de parseo y objeto PL/SQL (`OWNER.OBJECT_NAME`, tipo y línea cuando está disponible). Si el objeto no se identifica, muestra el esquema de parseo o `(sin esquema)`.
- **Historial de sentencia**: agrupa por `FECHA_CAPTURA` exacta y conserva la comparación por contexto de esquema/objeto. El historial diario de la sentencia calcula la posición sobre todas las huellas antes de filtrar.
- **Antigüedad del plan**: no se usa `FIRST_LOAD_TIME` como si fuera una fecha fiable de plan; se muestra `N/D`. Valores ausentes se muestran `N/D`, nunca cero.
- Varias capturas del mismo día se suman; los contadores son acumulados, no deltas.

## 6. Captura manual, CLI y programación

- Botón **Capturar ahora** en la aplicación.
- CLI con el perfil guardado:

  ```bash
  rankingdba-capture --provider oracle
  rankingdba-capture --provider oracle --no-password
  ```

  La contraseña se solicita con `getpass` o se omite con `--no-password` cuando se usa una wallet/autenticación segura sin contraseña interactiva. Nunca se pasa como argumento visible ni se guarda en JSON.

- Programación recomendada: `DBMS_SCHEDULER` dentro de la base, ejecutando el procedimiento de captura (los permisos son del propietario del job/esquema adecuado). Ejemplo comentado en `Scripts_SQL/Oracle/07_Programacion_opcional.sql`. También se puede usar cron/systemd con el CLI y un mecanismo de credenciales seguro. La programación no se activa automáticamente.

## Solución de problemas

- **`ORA-01017: invalid username/password`**: revisa usuario, contraseña y service name.
- **`ORA-12541` / `ORA-12514`**: no hay listener o el service name no existe en el PDB; verifica el puerto y el nombre del servicio (`FREEPDB1` en Oracle Free por defecto).
- **`ORA-01031` / `ORA-00942` sobre `V$SQL`/`V$SQLSTATS`**: faltan los grants de `03_Permisos_captura.sql`. Ejecuta el script como DBA/SYSDBA y vuelve a conectar.
- **`No se encontró RANKINGDBA.FULLPROCESOS` o el procedimiento**: ejecuta `01` a `06` en el PDB/esquema correcto.
- **Error de compilación `PLS-00160`**: los procedimientos deben declarar `AUTHID CURRENT_USER` (no `AUTHID INVOKER`); usa la versión actual de `04_Funcion_captura.sql`.
- **Wallet**: la wallet requiere `Usar TCPS (TLS)`; comprueba la ruta del directorio y la contraseña de wallet.
- **`python-oracledb` no encontrado**: instala el extra `.[oracle]`; el modo Thin no requiere Instant Client.
