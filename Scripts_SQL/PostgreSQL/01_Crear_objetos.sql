BEGIN;

CREATE SCHEMA IF NOT EXISTS rankingdba;

CREATE TABLE IF NOT EXISTS rankingdba.fullprocesos (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fecha_captura timestamp without time zone NOT NULL DEFAULT LOCALTIMESTAMP,
    base_datos text,
    usuario text,
    huella text NOT NULL,
    queryid bigint,
    sentencia text,
    llamadas bigint NOT NULL DEFAULT 0,
    tiempo_total_ms double precision,
    tiempo_promedio_ms double precision,
    filas bigint,
    bloques_compartidos_hit bigint,
    bloques_compartidos_read bigint,
    bloques_compartidos_total bigint,
    bloques_temporales_read bigint,
    bloques_temporales_written bigint,
    tiempo_lectura_bloques_ms double precision,
    tiempo_escritura_bloques_ms double precision
);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rankingdba_lector') THEN
        CREATE ROLE rankingdba_lector NOLOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rankingdba_capturador') THEN
        CREATE ROLE rankingdba_capturador NOLOGIN;
    END IF;
END
$$;

COMMIT;
