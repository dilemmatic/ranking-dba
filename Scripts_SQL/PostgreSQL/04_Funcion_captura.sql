CREATE OR REPLACE FUNCTION rankingdba.capturar_fullprocesos(dias_retencion integer DEFAULT 24)
RETURNS bigint
LANGUAGE plpgsql
AS $function$
DECLARE
    v_ahora timestamp without time zone := LOCALTIMESTAMP;
    v_insertadas bigint;
BEGIN
    IF dias_retencion IS NULL OR dias_retencion < 1 THEN
        RAISE EXCEPTION 'dias_retencion debe ser mayor que cero';
    END IF;

    INSERT INTO rankingdba.fullprocesos (
        fecha_captura,
        base_datos,
        usuario,
        huella,
        queryid,
        sentencia,
        llamadas,
        tiempo_total_ms,
        tiempo_promedio_ms,
        filas,
        bloques_compartidos_hit,
        bloques_compartidos_read,
        bloques_compartidos_total,
        bloques_temporales_read,
        bloques_temporales_written,
        tiempo_lectura_bloques_ms,
        tiempo_escritura_bloques_ms
    )
    SELECT
        v_ahora,
        d.datname,
        r.rolname,
        CASE
            WHEN s.queryid IS NOT NULL AND s.queryid <> 0 THEN s.queryid::text
            ELSE md5(COALESCE(s.query, ''))
        END,
        s.queryid,
        s.query,
        s.calls,
        s.total_exec_time,
        s.mean_exec_time,
        s.rows,
        s.shared_blks_hit,
        s.shared_blks_read,
        s.shared_blks_hit + s.shared_blks_read,
        s.temp_blks_read,
        s.temp_blks_written,
        s.blk_read_time,
        s.blk_write_time
    FROM public.pg_stat_statements AS s
    LEFT JOIN pg_catalog.pg_database AS d ON d.oid = s.dbid
    LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = s.userid
    WHERE s.query IS NOT NULL;

    GET DIAGNOSTICS v_insertadas = ROW_COUNT;

    DELETE FROM rankingdba.fullprocesos
    WHERE fecha_captura < v_ahora - make_interval(days => dias_retencion);

    RETURN v_insertadas;
END;
$function$;

GRANT EXECUTE ON FUNCTION rankingdba.capturar_fullprocesos(integer) TO rankingdba_capturador;
