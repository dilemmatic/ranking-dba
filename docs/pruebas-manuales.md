# Pruebas manuales de regresión

Estas comprobaciones cubren el flujo completo por proveedor y deben repetirse desde el **código fuente y desde el binario generado** (`dist\RankingDBA.exe` en Windows, `dist/RankingDBA` en Linux) cuando haya acceso a una instancia autorizada. La matriz de estados y el entorno de contenedores están en `docs/matriz-pruebas.md`.

## Flujo base y SQL Server

## Preparación

- Haber ejecutado `Scripts_SQL/01` a `05` en orden (sin recrear objetos existentes).
- Tener al menos dos fechas de captura con datos y un usuario con `SELECT` sobre `bd_binn.dbo.FullProcesos_2300`.
- Microsoft ODBC Driver 18 instalado y visible en `odbcinst -q -d`.
- Instalar las dependencias con `python -m pip install -e ".[sqlserver,postgresql,mysql,oracle]"` o usar el binario generado.

## Flujo principal

1. **Primera apertura**: aparece el diálogo de selección de proveedor y conexión (SQL Server / PostgreSQL), sin abrir una ventana principal vacía. Cancelar cierra la aplicación.
2. **Conexión**:
   - En Windows, con usuario vacío, usa autenticación integrada de Windows.
   - En Linux, exige usuario SQL Server y contraseña.
   - Con certificado autofirmado, solo activar la casilla de confianza si el servidor está autorizado.
   - Al conectar correctamente se abre la ventana principal, el título muestra el servidor y el combo **Captura** lista las fechas disponibles.
   - El botón superior **Cambiar conexión/proveedor** vuelve a abrir el selector.
3. **Configuración local**:
   - Windows: `%LOCALAPPDATA%\RankingDBA\connection.json`.
   - Linux: `${XDG_CONFIG_HOME:-~/.config}/rankingdba/connection.json`, con permisos `0600`.
   - El formato versionado contiene el último proveedor y un perfil no secreto por proveedor. Una configuración plana anterior se migra como perfil de SQL Server. No contiene contraseñas.
4. **Reapertura**: precarga el último proveedor y sus datos de conexión; no se conecta automáticamente y el campo contraseña aparece vacío.
5. **Consultar**: el ranking se ordena por `IO/ejec` descendente y luego por procedimiento; la comparación usa la fecha de captura anterior disponible, no necesariamente el día calendario anterior. Buscar SP filtra la grilla y **Exportar CSV** exporta solo las filas visibles.
6. **Detalle del SP** (doble clic en una fila): muestra el ranking interno por sentencia SQL, la sentencia completa al seleccionar una fila y la comparación con la captura anterior. Las flechas de fecha actualizan el detalle; si el SP no existe en la fecha elegida se muestra la grilla vacía.
7. **Navegación del detalle**: una variación positiva en el ranking indica que el SP bajó de puesto; una mejora de IO positiva indica menor IO promedio. Sin comparación o con denominador cero se muestra `—`.
8. **Historial del SP**: abre tres gráficos (IO promedio, CPU promedio y posición histórica por IO). La posición se calcula sobre todos los SP antes de filtrar; las fechas sin datos aparecen como huecos. Al pasar el mouse por un punto de posición se muestra `Puesto N` y desaparece al salir.
9. **Historial de sentencia** (doble clic en una sentencia del detalle): agrupa por `FechaCaptura` exacta, más reciente primero, mostrando texto SQL y métricas por captura.
10. **Exportaciones CSV**: usar separador `;`, codificación `utf-8-sig` y encabezados esperados. El detalle incluye fechas y texto completo; el historial de sentencia incluye `NombreSP` y `TextoSQL`.
11. **Varias capturas del mismo día**: si se ejecuta la captura más de una vez en un día, la consulta diaria suma los contadores de esas capturas; no son deltas ni invocaciones reales.
12. **Metadatos inferiores**: tras consultar una fecha se muestran filas históricas aproximadas, filas exactas del día y edad máxima del plan respecto de `FechaCaptura`; si no hay columna de creación, se indica que no está disponible.
13. **Fallo de conexión**: con servidor o credenciales inválidas se muestra un diálogo de error y la aplicación sigue abierta.
14. **Capturar ahora**: con permisos de captura, el botón pide confirmación (indica que varias capturas del mismo día se suman), ejecuta la captura y actualiza fechas, ranking y metadatos. Sin permisos debe mostrar un error de permisos, no de conexión.

## Flujo PostgreSQL

Requiere PostgreSQL 13+, la extensión `pg_stat_statements` habilitada y los scripts `Scripts_SQL/PostgreSQL/01` a `06` ejecutados en orden. Ver `docs/postgresql.md`.

1. **Selección de proveedor**: elegir PostgreSQL en el diálogo inicial; los campos son host, puerto, base, usuario, contraseña y modo SSL. La contraseña no se guarda en el JSON.
2. **Ranking**: se agrupa por sentencia/fingerprint (`huella`) y no se inventa un nombre de procedimiento. El selector de métrica permite alternar entre **Tiempo/ejec. (ms)** y **Bloques/ejec.**; el ranking y los gráficos históricos se recalculan con la métrica elegida.
3. **Columnas**: se muestran ejecuciones, bloques compartidos, bloques/ejec., tiempo total y tiempo/ejec.; no aparecen columnas de CPU. La barra inferior muestra `Plan más antiguo: N/D` y los valores no disponibles usan `N/D` (nunca cero).
4. **Detalle**: doble clic en una sentencia abre el detalle por base de datos y usuario, con el texto SQL completo en el panel inferior. El doble clic en una fila del detalle abre el historial de esa sentencia por `FechaCaptura` exacta.
5. **Historial**: el botón de historial abre los gráficos disponibles (tiempo promedio, bloques compartidos promedio y posición histórica); no muestra CPU ni antigüedad del plan.
6. **Captura manual**: **Capturar ahora** ejecuta `rankingdba.capturar_fullprocesos()` y recarga la fecha más reciente. Verifica que dos capturas del mismo día se suman.
7. **Permisos**: un usuario solo con rol `rankingdba_lector` puede consultar y exportar, pero al intentar capturar recibe un error de permisos.
8. **Sin extensión**: en una base sin `pg_stat_statements`, **Capturar ahora** muestra el mensaje específico que indica habilitar la extensión.
9. **Cambio de proveedor**: con un detalle o historial abierto, cambiar entre PostgreSQL y SQL Server cierra las ventanas abiertas, limpia la caché y no mezcla respuestas de workers anteriores.

## Flujo MySQL y MariaDB

Requiere `performance_schema=ON`, consumer `statements_digest` habilitado y los scripts `Scripts_SQL/MySQL/01` a `06` o `Scripts_SQL/MariaDB/01` a `06` ejecutados en orden. Ver `docs/mysql-mariadb.md`.

1. **Selector inicial**: aparecen MySQL y MariaDB como proveedores separados; el formulario pide host, puerto, base (por defecto `rankingdba`), usuario, contraseña, modo TLS y CA TLS opcional. La contraseña no se guarda.
2. **Detección**: si `performance_schema` está activo y existe la tabla de programas, el combo **Agrupar por** ofrece `Sentencia/digest` y `Programa almacenado`. Si falta la tabla de programas, solo aparece la fuente digest; si la versión no expone CPU, no aparecen columnas ni gráfico de CPU ni la opción de métrica CPU.
3. **Ranking**: por defecto ordena por **Tiempo/ejec. (ms)** y permite cambiar a **Filas examinadas/ejec.** (y **CPU/ejec. (ms)** solo si se detectó CPU). Los totales y promedios se muestran con etiquetas propias; los valores ausentes son `N/D`, no `0`.
4. **Detalle e historial**: doble clic en una sentencia digest abre el detalle por esquema y el panel de SQL completo; doble clic en una fila abre el historial por `fecha_captura` exacta. La fuente **Programa almacenado** muestra objetos `PROCEDURE`/`FUNCTION`/`TRIGGER`/`EVENT` y su detalle/historial sin mezclarse con los digests.
5. **Métrica CPU (MySQL)**: con el consumer `events_statements_cpu` habilitado y columna `SUM_CPU_TIME` disponible, aparece CPU/ejec. y se capturan valores distintos de `N/D`. Al deshabilitar el consumer, la métrica CPU desaparece sin romper la consulta.
6. **Captura manual**: **Capturar ahora** llama a `rankingdba.capturar_fullprocesos()` y actualiza la fecha más reciente. Dos capturas del mismo día se suman. La retención se cambia en `rankingdba.configuracion.dias_retencion` (24 por defecto).
7. **Permisos**: un usuario solo con rol de lectura consulta y exporta, pero **Capturar ahora** devuelve un error de permisos. En MariaDB confirmar que el usuario tiene su único rol activo configurado; para consultar y capturar con una sola cuenta se usa el rol de captura.
8. **Sin performance_schema**: con `performance_schema=OFF` o sin el consumer `statements_digest`, la captura muestra un mensaje específico; si falta la tabla de programas, la captura por digest sigue funcionando.
9. **Cambio de proveedor**: cambiar entre MySQL/MariaDB y otro proveedor cierra ventanas abiertas, limpia fuentes/ranking/caché y descarta resultados pendientes de la sesión anterior.

## Flujo Oracle

Requiere un usuario/esquema `RANKINGDBA`, roles `RANKINGDBA_LECTOR`/`RANKINGDBA_CAPTURADOR` y los scripts `Scripts_SQL/Oracle/01` a `06` ejecutados en orden como DBA/SYSDBA. Ver `docs/oracle.md`.

1. **Selector inicial**: aparece Oracle con campos host, puerto (1521), service name, usuario, contraseña, TCPS y wallet/contraseña opcionales. La wallet exige TCPS; ninguna contraseña se guarda en JSON.
2. **Conexión Thin**: con `python-oracledb` en modo Thin y sin Instant Client, conectar a un service name como `FREEPDB1`; verificar título `host:puerto/service_name`.
3. **Detección de vistas**: con permisos de captura se usa `V$SQL` y asociación PL/SQL cuando `ALL_OBJECTS` está accesible; si solo hay `V$SQLSTATS`, se usa el procedimiento fallback y el detalle muestra `(sin esquema)`/`N/D`.
4. **Ranking**: métricas Tiempo/ejec. (ms) por defecto, CPU/ejec. (ms) y Buffer gets/ejec. Verificar que `ELAPSED_TIME`/`CPU_TIME` se convierten de microsegundos a ms y que los promedios son ponderados por ejecuciones.
5. **Detalle e historial**: doble clic en una sentencia SQL_ID/plan abre detalle por esquema y objeto PL/SQL (`OWNER.OBJECT_NAME`, tipo/línea cuando existe), con SQL completo (CLOB >4000 caracteres visible en el panel). El doble clic en una fila abre el historial por `FECHA_CAPTURA` exacta. El historial de la sentencia genera gráficos de tiempo, CPU, buffer gets y posición.
6. **Bind variables y texto**: verificar consultas con binds (`:1` o nombrados) y texto SQL largo; Oracle trata cadena vacía como NULL y los valores ausentes deben mostrarse `N/D`, nunca cero.
7. **Captura manual**: **Capturar ahora** ejecuta el procedimiento adecuado y actualiza fechas/ranking/metadatos. La retención se configura en `RANKINGDBA.CONFIGURACION.DIAS_RETENCION` (24 días por defecto).
8. **Permisos**: un usuario solo con `RANKINGDBA_LECTOR` consulta y exporta pero no captura; al intentar capturar recibe un error de permisos. Un usuario con `RANKINGDBA_CAPTURADOR` captura correctamente.
9. **Sin acceso a vistas**: un usuario sin permisos sobre `V$SQL`/`V$SQLSTATS` sigue pudiendo consultar capturas existentes; la captura muestra un mensaje específico de permisos/disponibilidad.
10. **Scripts idempotentes**: reejecutar 01–05 no debe borrar capturas ni duplicar objetos; comprobar que los procedimientos compilan (`AUTHID CURRENT_USER`) y que los índices existen.
