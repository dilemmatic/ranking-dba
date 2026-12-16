CREATE INDEX IF NOT EXISTS ix_fullprocesos_fecha_captura
    ON rankingdba.fullprocesos (fecha_captura);

CREATE INDEX IF NOT EXISTS ix_fullprocesos_huella_fecha
    ON rankingdba.fullprocesos (huella, fecha_captura);

CREATE INDEX IF NOT EXISTS ix_fullprocesos_origen_huella_fecha
    ON rankingdba.fullprocesos (base_datos, usuario, huella, fecha_captura);
