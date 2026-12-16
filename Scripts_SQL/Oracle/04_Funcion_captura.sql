CREATE OR REPLACE PROCEDURE RANKINGDBA.CAPTURAR_FULLPROCESOS
AUTHID CURRENT_USER
AS
    v_ahora TIMESTAMP(6) := LOCALTIMESTAMP;
    v_dias NUMBER := 24;
BEGIN
    BEGIN
        SELECT dias_retencion INTO v_dias
        FROM rankingdba.configuracion
        WHERE id = 1;
    EXCEPTION
        WHEN NO_DATA_FOUND THEN
            v_dias := 24;
    END;
    IF v_dias IS NULL OR v_dias < 1 THEN
        v_dias := 24;
    END IF;

    INSERT INTO rankingdba.fullprocesos (
        fecha_captura, fuente_vista, sql_id, plan_hash_value, huella,
        esquema_parseo, texto_sql, resumen_sql, llamadas,
        tiempo_total_ms, tiempo_promedio_ms, cpu_total_ms, cpu_promedio_ms,
        buffer_gets, buffer_gets_promedio, filas_procesadas, disk_reads,
        program_id, program_linea, plsql_owner, plsql_objeto, plsql_tipo
    )
    SELECT
        v_ahora,
        'V$SQL',
        s.sql_id,
        s.plan_hash_value,
        s.sql_id || ':' || NVL(TO_CHAR(s.plan_hash_value), '0'),
        s.parsing_schema_name,
        s.sql_fulltext,
        DBMS_LOB.SUBSTR(s.sql_fulltext, 4000, 1),
        s.executions,
        s.elapsed_time / 1000,
        CASE WHEN s.executions > 0 THEN s.elapsed_time / 1000 / s.executions END,
        s.cpu_time / 1000,
        CASE WHEN s.executions > 0 THEN s.cpu_time / 1000 / s.executions END,
        s.buffer_gets,
        CASE WHEN s.executions > 0 THEN s.buffer_gets / s.executions END,
        s.rows_processed,
        s.disk_reads,
        s.program_id,
        s."PROGRAM_LINE#",
        o.owner,
        o.object_name,
        o.object_type
    FROM v$sql s
    LEFT JOIN (
        SELECT object_id,
               MAX(owner) AS owner,
               MAX(object_name) AS object_name,
               MAX(object_type) AS object_type
        FROM all_objects
        GROUP BY object_id
    ) o ON o.object_id = s.program_id
    WHERE s.sql_id IS NOT NULL
      AND s.executions > 0;

    DELETE FROM rankingdba.fullprocesos
    WHERE fecha_captura < v_ahora - NUMTODSINTERVAL(v_dias, 'DAY');
END;
/

GRANT EXECUTE ON RANKINGDBA.CAPTURAR_FULLPROCESOS TO RANKINGDBA_CAPTURADOR;

CREATE OR REPLACE PROCEDURE RANKINGDBA.CAPTURAR_FULLPROCESOS_VSQLSTATS
AUTHID CURRENT_USER
AS
    v_ahora TIMESTAMP(6) := LOCALTIMESTAMP;
    v_dias NUMBER := 24;
BEGIN
    BEGIN
        SELECT dias_retencion INTO v_dias
        FROM rankingdba.configuracion
        WHERE id = 1;
    EXCEPTION
        WHEN NO_DATA_FOUND THEN
            v_dias := 24;
    END;
    IF v_dias IS NULL OR v_dias < 1 THEN
        v_dias := 24;
    END IF;

    INSERT INTO rankingdba.fullprocesos (
        fecha_captura, fuente_vista, sql_id, plan_hash_value, huella,
        esquema_parseo, texto_sql, resumen_sql, llamadas,
        tiempo_total_ms, tiempo_promedio_ms, cpu_total_ms, cpu_promedio_ms,
        buffer_gets, buffer_gets_promedio, filas_procesadas, disk_reads,
        program_id, program_linea, plsql_owner, plsql_objeto, plsql_tipo
    )
    SELECT
        v_ahora,
        'V$SQLSTATS',
        s.sql_id,
        s.plan_hash_value,
        s.sql_id || ':' || NVL(TO_CHAR(s.plan_hash_value), '0'),
        CAST(NULL AS VARCHAR2(128)),
        s.sql_fulltext,
        DBMS_LOB.SUBSTR(s.sql_fulltext, 4000, 1),
        s.executions,
        s.elapsed_time / 1000,
        CASE WHEN s.executions > 0 THEN s.elapsed_time / 1000 / s.executions END,
        s.cpu_time / 1000,
        CASE WHEN s.executions > 0 THEN s.cpu_time / 1000 / s.executions END,
        s.buffer_gets,
        CASE WHEN s.executions > 0 THEN s.buffer_gets / s.executions END,
        s.rows_processed,
        s.disk_reads,
        CAST(NULL AS NUMBER),
        CAST(NULL AS NUMBER),
        CAST(NULL AS VARCHAR2(128)),
        CAST(NULL AS VARCHAR2(128)),
        CAST(NULL AS VARCHAR2(30))
    FROM v$sqlstats s
    WHERE s.sql_id IS NOT NULL
      AND s.executions > 0;

    DELETE FROM rankingdba.fullprocesos
    WHERE fecha_captura < v_ahora - NUMTODSINTERVAL(v_dias, 'DAY');
END;
/

GRANT EXECUTE ON RANKINGDBA.CAPTURAR_FULLPROCESOS_VSQLSTATS TO RANKINGDBA_CAPTURADOR;
