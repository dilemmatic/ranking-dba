# MySQL y MariaDB

RankingDBA ofrece entradas separadas para **MySQL** y **MariaDB**. Ambos usan `performance_schema` y el conector Python `PyMySQL` (con `cryptography` para autenticación moderna y TLS). La aplicación no habilita `performance_schema`, no instala plugins ni cambia parámetros del servidor.

## 1. Requisitos del servidor

### MySQL

- `performance_schema=ON` (habitualmente activo por defecto en MySQL 8).
- Consumer `statements_digest` habilitado (`performance_schema.setup_consumers`).
- Opcional: consumer `events_statements_cpu` y columna `SUM_CPU_TIME` para capturar CPU. Si no están disponibles, la aplicación no muestra métricas de CPU y usa `N/D`; nunca inventa un cero.
- Tabla `performance_schema.events_statements_summary_by_program` para la fuente adicional **Programa almacenado** (MySQL 8 la incluye).

### MariaDB

- `performance_schema=ON` y consumer `statements_digest` habilitado. En algunas instalaciones MaríaDB viene con `performance_schema` desactivado; actívalo en la configuración del servidor y reinicia cuando corresponda.
- Tabla `performance_schema.events_statements_summary_by_program` para la fuente **Programa almacenado** (MariaDB 10.11 la incluye).
- MariaDB no expone `SUM_CPU_TIME` en el resumen por digest en las versiones probadas; la aplicación detecta esa ausencia y omite CPU.

La aplicación detecta en tiempo de conexión la versión, columnas disponibles y consumers. Si falta una columna opcional, degrada las capacidades sin fallar; si falta `performance_schema` o el consumer `statements_digest`, la consulta de capturas sigue funcionando pero **Capturar ahora** muestra un mensaje explicativo.

## 2. Instalación de objetos y permisos

Ejecuta los scripts en orden desde `Scripts_SQL/MySQL/` o `Scripts_SQL/MariaDB/` con un administrador:

| Script | Función |
|---|---|
| `01_Crear_objetos.sql` | Crea la base `rankingdba`, la tabla `rankingdba.fullprocesos` y la tabla de configuración `rankingdba.configuracion` con retención inicial de 24 días. |
| `02_Permisos_lectura.sql` | Crea el rol `rankingdba_lector` y le concede `SELECT` sobre `rankingdba.fullprocesos`. |
| `03_Permisos_captura.sql` | Crea el rol `rankingdba_capturador` y le concede `SELECT`, `INSERT`, `DELETE` sobre la tabla de capturas, lectura de configuración y lectura de las vistas/consumer de `performance_schema` necesarios. |
| `04_Funcion_captura.sql` | Crea el procedimiento `rankingdba.capturar_fullprocesos()` y concede `EXECUTE` al rol de captura. |
| `05_Indices.sql` | Crea índices para fecha, fuente y huella de forma idempotente. |
| `06_Captura_inicial.sql` | Ejecuta una captura y verifica filas por fecha. |

Los scripts se pueden volver a ejecutar sobre una instalación existente (el procedimiento se recrea y los índices/objetos se comprueban antes de crearse).

### Crear usuarios de login y activar roles

MySQL permite varios roles activos por usuario:

```sql
CREATE USER 'rankingdba_app'@'%' IDENTIFIED BY '...';
GRANT 'rankingdba_lector' TO 'rankingdba_app'@'%';
SET DEFAULT ROLE 'rankingdba_lector' TO 'rankingdba_app'@'%';
```

Para una cuenta que además capture:

```sql
CREATE USER 'rankingdba_capture'@'%' IDENTIFIED BY '...';
GRANT 'rankingdba_lector', 'rankingdba_capturador' TO 'rankingdba_capture'@'%';
SET DEFAULT ROLE ALL TO 'rankingdba_capture'@'%';
```

MariaDB solo mantiene un rol activo por sesión. El rol `rankingdba_capturador` ya incluye `SELECT` sobre `rankingdba.fullprocesos`, así que una cuenta que consulte y capture puede usar solo ese rol como predeterminado:

```sql
CREATE USER 'rankingdba_app'@'%' IDENTIFIED BY '...';
GRANT rankingdba_lector TO 'rankingdba_app'@'%';
SET DEFAULT ROLE rankingdba_lector FOR 'rankingdba_app'@'%';

CREATE USER 'rankingdba_capture'@'%' IDENTIFIED BY '...';
GRANT rankingdba_capturador TO 'rankingdba_capture'@'%';
SET DEFAULT ROLE rankingdba_capturador FOR 'rankingdba_capture'@'%';
```

El rol de captura ejecuta el procedimiento con `SQL SECURITY INVOKER`, por lo que necesita los permisos de `03`/`04` (incluida la lectura de las tablas de `performance_schema`). Una cuenta solo con `rankingdba_lector` puede consultar/exportar y no capturar.

## 3. Conectar desde la aplicación

Instala el extra:

```bash
python -m pip install -e ".[sqlserver,postgresql,mysql]"
```

Selecciona **MySQL** o **MariaDB** en el diálogo inicial y completa:

- Host, puerto (por defecto `3306`), base de datos (por defecto `rankingdba`), usuario y contraseña.
- Modo TLS: `disabled`, `preferred`, `required`, `verify_ca` o `verify_identity`.
- `CA TLS` cuando se usan modos de verificación de certificado (`verify_ca`/`verify_identity`).

La contraseña nunca se guarda en el JSON. Los datos no secretos se guardan en el perfil del proveedor dentro de la configuración versionada.

## 4. Métricas, fuentes y semántica

- **Fuente `Sentencia/digest`**: agrupa por `huella` derivada del `DIGEST` de `performance_schema.events_statements_summary_by_digest` (o MD5 del texto si no hay digest). El detalle se agrupa por esquema (`SCHEMA_NAME`) y el historial de sentencia por `fecha_captura` exacta.
- **Fuente `Programa almacenado`**: aparece cuando se detecta `events_statements_summary_by_program` o hay capturas de programas. Agrupa por tipo/esquema/nombre del objeto (`PROCEDURE`, `FUNCTION`, `TRIGGER`, `EVENT`) y evita mezclar esos contadores con los del digest.
- **Métrica de ranking predeterminada**: Tiempo/ejec. (ms). También se puede ordenar por Filas examinadas/ejec. y, si MySQL expone CPU y el consumer `events_statements_cpu` está activo, por CPU/ejec. (ms).
- **Tiempo**: los timers de `performance_schema` se convierten explícitamente de picosegundos a milisegundos (`/ 1e9`).
- **Promedios diarios ponderados**: `SUM(total) / NULLIF(SUM(llamadas), 0)`, no promedio de promedios.
- **Filas examinadas**: se muestran como total y promedio por ejecución; no se renombran como IO.
- **CPU/IO**: CPU solo se captura si la columna y el consumer existen; IO por sentencia no se expone en resúmenes digest de estas versiones y no se presenta un valor inventado. Los valores ausentes son `NULL`/`N/D`, nunca cero.
- **Plan más antiguo**: no tiene equivalente fiable y se muestra `N/D`.
- Varias capturas del mismo día se suman; los contadores son acumulados, no deltas.

## 5. Captura manual, CLI y programación

- Botón **Capturar ahora** en la aplicación (confirmación previa, actualización de fechas/ranking/metadatos).
- CLI con el perfil guardado:

  ```bash
  rankingdba-capture --provider mysql
  rankingdba-capture --provider mariadb
  # Sin interacción para cron/systemd, usando credenciales seguras del sistema:
  rankingdba-capture --provider mysql --no-password
  ```

  La contraseña se solicita con `getpass` o se omite con `--no-password`; nunca se pasa como argumento visible ni se guarda en el JSON.

- La retención se configura en `rankingdba.configuracion`:

  ```sql
  UPDATE rankingdba.configuracion SET dias_retencion = 30 WHERE id = 1;
  ```

- Programación opcional: Event Scheduler del servidor o cron/systemd del sistema operativo. Consulta `Scripts_SQL/MySQL/07_Programacion_opcional.sql` y `Scripts_SQL/MariaDB/07_Programacion_opcional.sql`. No se activa automáticamente.

## Solución de problemas

- **`performance_schema está deshabilitado`**: habilita `performance_schema=ON` en la configuración y reinicia el servidor.
- **`El consumer statements_digest ... no está habilitado`**: habilita el consumer en `performance_schema.setup_consumers` como administrador.
- **`No se encontró rankingdba.fullprocesos` o el procedimiento**: ejecuta los scripts `01` a `06` en el servidor/base correctos.
- **`Base de datos no encontrada`**: revisa el campo de base de datos; los scripts crean `rankingdba`.
- **`Permisos insuficientes`**: el usuario necesita el rol activo adecuado; en MariaDB solo hay un rol activo por sesión (usa `rankingdba_capturador` si la cuenta debe consultar y capturar).
- **`Autenticación fallida`**: revisa usuario, contraseña y que el usuario pueda conectar desde el host cliente.
- **Error TLS/SSL**: revisa `ssl_mode` y la ruta `ssl_ca` para `verify_ca`/`verify_identity`.
