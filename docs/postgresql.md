# PostgreSQL

RankingDBA soporta PostgreSQL 13 o superior mediante la extensión `pg_stat_statements`. La aplicación no instala extensiones, no reinicia el motor y no modifica parámetros del servidor.

## 1. Requisitos del servidor

1. Añade `pg_stat_statements` a `shared_preload_libraries` en `postgresql.conf` (o mediante la configuración administrada del servidor) y reinicia PostgreSQL cuando corresponda.
2. Crea la extensión en la base de datos que se va a capturar, ejecutando como administrador `Scripts_SQL/PostgreSQL/00_Habilitar_pg_stat_statements.sql` o directamente:

   ```sql
   CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
   ```

3. Comprueba que la vista `public.pg_stat_statements` existe y que el usuario de captura puede leer las estadísticas de otros usuarios. Los scripts de captura conceden el rol predefinido `pg_read_all_stats` al rol de captura, por lo que deben ejecutarse con un administrador autorizado.

La captura usa las columnas `queryid`, `query`, `calls`, `total_exec_time`, `mean_exec_time`, `rows`, `shared_blks_hit`, `shared_blks_read`, `temp_blks_*` y `blk_*_time` de PostgreSQL 13+.

## 2. Instalación de objetos y permisos

Ejecuta los scripts en orden desde `Scripts_SQL/PostgreSQL/` con un usuario administrador:

| Script | Función |
|---|---|
| `00_Habilitar_pg_stat_statements.sql` | Ejecuta `CREATE EXTENSION IF NOT EXISTS pg_stat_statements`; requiere el preload y permisos de administrador. Puede omitirse si la extensión ya existe. |
| `01_Crear_objetos.sql` | Crea el esquema `rankingdba`, la tabla `rankingdba.fullprocesos` y los roles de grupo `rankingdba_lector` / `rankingdba_capturador`. Es idempotente para objetos existentes. |
| `02_Permisos_lectura.sql` | Concede `USAGE` del esquema y `SELECT` sobre la tabla al rol de lectura. |
| `03_Permisos_captura.sql` | Concede `USAGE`, `INSERT`, `DELETE` y uso de secuencias al rol de captura, además de `pg_read_all_stats`. |
| `04_Funcion_captura.sql` | Crea `rankingdba.capturar_fullprocesos(dias_retencion integer DEFAULT 24)` y concede su ejecución. |
| `05_Indices.sql` | Crea índices para fecha, huella y origen. |
| `06_Captura_inicial.sql` | Ejecuta una primera captura y verifica filas por fecha. |

Los scripts crean roles de grupo `NOLOGIN`. Crea usuarios de login separados y asígnalos según corresponda:

```sql
CREATE ROLE rankingdba_app LOGIN PASSWORD '...';
GRANT rankingdba_lector TO rankingdba_app;

CREATE ROLE rankingdba_capture LOGIN PASSWORD '...';
GRANT rankingdba_capturador TO rankingdba_capture;
```

Para una instalación sencilla puedes asignar ambos roles a un único usuario, pero la lectura diaria solo necesita `rankingdba_lector` y no permisos de escritura. El rol de captura necesita `pg_read_all_stats` para leer estadísticas de otros usuarios.

La función de captura inserta las estadísticas acumuladas de `pg_stat_statements` y elimina las capturas con más de 24 días en la misma transacción. Puedes cambiar la retención al invocar la función, por ejemplo `SELECT rankingdba.capturar_fullprocesos(30);`, o editando el valor predeterminado en tu instalación.

## 3. Conectar desde la aplicación

Instala el extra de PostgreSQL:

```bash
python -m pip install -e ".[sqlserver,postgresql]"
```

Al abrir RankingDBA selecciona **PostgreSQL** y completa:

- Host y puerto (por defecto `5432`).
- Base de datos y usuario.
- Contraseña (no se guarda en el JSON).
- Modo SSL: `disable`, `allow`, `prefer`, `require`, `verify-ca` o `verify-full`.

Los datos no secretos se guardan en el archivo de configuración versionado de RankingDBA. El usuario de la aplicación solo necesita `SELECT` sobre `rankingdba.fullprocesos` para consultar; para pulsar **Capturar ahora** necesita además el rol de captura.

## 4. Métricas y semántica

- La agrupación principal es por **sentencia/fingerprint** (`huella`). No se inventa un nombre de procedimiento almacenado a partir del texto SQL; si no hay una relación fiable, el ranking muestra la sentencia normalizada.
- El selector de métrica permite ordenar por **Tiempo/ejec. (ms)** (predeterminado) o **Bloques/ejec.**.
- **Bloques compartidos** es la suma de `shared_blks_hit + shared_blks_read`.
- Los promedios diarios se calculan como suma de contadores dividida entre la suma de llamadas (`NULLIF(...,0)`), no como promedio simple de promedios.
- CPU y antigüedad del plan no tienen equivalente en `pg_stat_statements` y se muestran como **N/D**, nunca como cero.
- El detalle de una sentencia se agrupa por base de datos y usuario. El historial de sentencia agrupa por la marca de tiempo exacta de captura, igual que en SQL Server.
- Varias capturas del mismo día se suman; los contadores no son deltas.

## 5. Captura manual, CLI y programación

- Botón **Capturar ahora** en la aplicación: pide confirmación y actualiza fechas, ranking y metadatos al terminar.
- CLI, usando el perfil guardado:

  ```bash
  rankingdba-capture --provider postgresql
  # En un temporizador sin interacción, con .pgpass o certificados del sistema:
  rankingdba-capture --provider postgresql --no-password
  ```

  La contraseña se solicita con `getpass` o se omite con `--no-password`; nunca se pasa como argumento visible ni se guarda en el JSON.

- Programación opcional: `pg_cron` o cron/systemd del sistema operativo. Consulta `Scripts_SQL/PostgreSQL/07_Programacion_opcional.sql`. La programación no se activa automáticamente.

## Solución de problemas

- **`pg_stat_statements no está disponible`**: falta la extensión o la vista no está en `public`; revisa `shared_preload_libraries`, reinicia si es necesario y ejecuta `CREATE EXTENSION` en la base correcta.
- **`No se encontró rankingdba.fullprocesos`**: faltan los scripts `01` a `06` o se ejecutaron en otra base de datos.
- **`Permisos insuficientes`**: el usuario de la aplicación debe tener `SELECT` sobre `rankingdba.fullprocesos`; para capturar, el rol de captura necesita `EXECUTE` y los permisos de `03`/`04`.
- **`Autenticación fallida`**: revisa usuario, contraseña y `sslmode`.
- **No aparece el nombre de un procedimiento**: PostgreSQL no ofrece una relación fiable desde `pg_stat_statements`; RankingDBA agrupa por sentencia/fingerprint.
