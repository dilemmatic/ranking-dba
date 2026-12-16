DECLARE
    v_count NUMBER;
BEGIN
    SELECT COUNT(*) INTO v_count
    FROM dba_tables
    WHERE owner = 'RANKINGDBA' AND table_name = 'CONFIGURACION';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE RANKINGDBA.CONFIGURACION (
                ID NUMBER(1) PRIMARY KEY,
                DIAS_RETENCION NUMBER(5) NOT NULL
            )';
    END IF;

    SELECT COUNT(*) INTO v_count
    FROM dba_tables
    WHERE owner = 'RANKINGDBA' AND table_name = 'FULLPROCESOS';
    IF v_count = 0 THEN
        EXECUTE IMMEDIATE '
            CREATE TABLE RANKINGDBA.FULLPROCESOS (
                ID NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                FECHA_CAPTURA TIMESTAMP(6) NOT NULL,
                FUENTE_VISTA VARCHAR2(12) NOT NULL,
                SQL_ID VARCHAR2(13) NOT NULL,
                PLAN_HASH_VALUE NUMBER,
                HUELLA VARCHAR2(64) NOT NULL,
                ESQUEMA_PARSEO VARCHAR2(128),
                TEXTO_SQL CLOB,
                RESUMEN_SQL VARCHAR2(4000),
                LLAMADAS NUMBER NOT NULL,
                TIEMPO_TOTAL_MS NUMBER,
                TIEMPO_PROMEDIO_MS NUMBER,
                CPU_TOTAL_MS NUMBER,
                CPU_PROMEDIO_MS NUMBER,
                BUFFER_GETS NUMBER,
                BUFFER_GETS_PROMEDIO NUMBER,
                FILAS_PROCESADAS NUMBER,
                DISK_READS NUMBER,
                PROGRAM_ID NUMBER,
                PROGRAM_LINEA NUMBER,
                PLSQL_OWNER VARCHAR2(128),
                PLSQL_OBJETO VARCHAR2(128),
                PLSQL_TIPO VARCHAR2(30)
            )';
    END IF;

    EXECUTE IMMEDIATE '
        INSERT INTO RANKINGDBA.CONFIGURACION (ID, DIAS_RETENCION)
        SELECT 1, 24 FROM dual
        WHERE NOT EXISTS (
            SELECT 1 FROM RANKINGDBA.CONFIGURACION WHERE ID = 1
        )';
END;
/
