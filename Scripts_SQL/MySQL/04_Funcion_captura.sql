DROP PROCEDURE IF EXISTS rankingdba.capturar_fullprocesos;

DELIMITER $$
CREATE PROCEDURE rankingdba.capturar_fullprocesos()
SQL SECURITY INVOKER
BEGIN
    DECLARE v_ahora DATETIME(6);
    DECLARE v_dias INT DEFAULT 24;
    DECLARE v_has_cpu INT DEFAULT 0;
    DECLARE v_has_program INT DEFAULT 0;
    DECLARE v_cpu_expr VARCHAR(128) DEFAULT 'NULL';
    DECLARE v_program_rows_expr VARCHAR(128) DEFAULT 'NULL';
    DECLARE v_total BIGINT DEFAULT 0;
    DECLARE EXIT HANDLER FOR SQLEXCEPTION
    BEGIN
        ROLLBACK;
        RESIGNAL;
    END;

    SET v_ahora = NOW(6);
    SET v_dias = (SELECT dias_retencion FROM rankingdba.configuracion WHERE id = 1);
    IF v_dias IS NULL OR v_dias < 1 THEN
        SET v_dias = 24;
    END IF;
    SET @capture_time = v_ahora;

    START TRANSACTION;

    SET v_has_cpu = (
        SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'performance_schema'
          AND TABLE_NAME = 'events_statements_summary_by_digest'
          AND COLUMN_NAME = 'SUM_CPU_TIME'
    );
    SET v_cpu_expr = IF(v_has_cpu > 0, 'd.SUM_CPU_TIME / 1000000000.0', 'NULL');

    SET @sql = CONCAT(
        'INSERT INTO rankingdba.fullprocesos (fecha_captura, fuente, base_datos, huella, digest, digest_text, llamadas, tiempo_total_ms, tiempo_promedio_ms, cpu_total_ms, filas_examinadas, filas_enviadas, filas_afectadas, errores, advertencias, primera_vez, ultima_vez) ',
        'SELECT @capture_time, ''digest'', d.SCHEMA_NAME, ',
        'COALESCE(d.DIGEST, MD5(COALESCE(d.DIGEST_TEXT, ''''))) , d.DIGEST, d.DIGEST_TEXT, ',
        'd.COUNT_STAR, d.SUM_TIMER_WAIT / 1000000000.0, d.AVG_TIMER_WAIT / 1000000000.0, ',
        v_cpu_expr, ', d.SUM_ROWS_EXAMINED, d.SUM_ROWS_SENT, d.SUM_ROWS_AFFECTED, ',
        'd.SUM_ERRORS, d.SUM_WARNINGS, d.FIRST_SEEN, d.LAST_SEEN ',
        'FROM performance_schema.events_statements_summary_by_digest d WHERE d.COUNT_STAR > 0'
    );
    PREPARE stmt FROM @sql;
    EXECUTE stmt;
    DEALLOCATE PREPARE stmt;

    SET v_has_program = (
        SELECT COUNT(*) FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = 'performance_schema'
          AND TABLE_NAME = 'events_statements_summary_by_program'
          AND COLUMN_NAME = 'OBJECT_TYPE'
    );
    IF v_has_program > 0 THEN
        SET v_program_rows_expr = (
            SELECT IF(COUNT(*) > 0, 'p.SUM_ROWS_EXAMINED', 'NULL')
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA = 'performance_schema'
              AND TABLE_NAME = 'events_statements_summary_by_program'
              AND COLUMN_NAME = 'SUM_ROWS_EXAMINED'
        );
        SET @sql = CONCAT(
            'INSERT INTO rankingdba.fullprocesos (fecha_captura, fuente, base_datos, huella, objeto_tipo, objeto_nombre, llamadas, tiempo_total_ms, tiempo_promedio_ms, cpu_total_ms, filas_examinadas, filas_enviadas, filas_afectadas, errores, advertencias) ',
            'SELECT @capture_time, ''programa'', p.OBJECT_SCHEMA, ',
            'CONCAT(''programa:'', p.OBJECT_TYPE, '':'', p.OBJECT_SCHEMA, '':'', p.OBJECT_NAME), ',
            'p.OBJECT_TYPE, p.OBJECT_NAME, p.COUNT_STAR, p.SUM_TIMER_WAIT / 1000000000.0, p.AVG_TIMER_WAIT / 1000000000.0, ',
            'NULL, ', v_program_rows_expr, ', p.SUM_ROWS_SENT, p.SUM_ROWS_AFFECTED, p.SUM_ERRORS, p.SUM_WARNINGS ',
            'FROM performance_schema.events_statements_summary_by_program p WHERE p.COUNT_STAR > 0'
        );
        PREPARE stmt FROM @sql;
        EXECUTE stmt;
        DEALLOCATE PREPARE stmt;
    END IF;

    DELETE FROM rankingdba.fullprocesos
    WHERE fecha_captura < DATE_SUB(v_ahora, INTERVAL v_dias DAY);

    SELECT COUNT(*) INTO v_total
    FROM rankingdba.fullprocesos
    WHERE fecha_captura = v_ahora;

    COMMIT;
    SELECT v_total AS filas;
END$$
DELIMITER ;

GRANT EXECUTE ON PROCEDURE rankingdba.capturar_fullprocesos TO 'rankingdba_capturador';
