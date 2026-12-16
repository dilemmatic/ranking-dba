SET @sql = IF(
    (SELECT COUNT(*) FROM information_schema.STATISTICS
     WHERE TABLE_SCHEMA = 'rankingdba' AND TABLE_NAME = 'fullprocesos'
       AND INDEX_NAME = 'ix_fullprocesos_fecha_captura') = 0,
    'CREATE INDEX ix_fullprocesos_fecha_captura ON rankingdba.fullprocesos (fecha_captura)',
    'DO 0'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = IF(
    (SELECT COUNT(*) FROM information_schema.STATISTICS
     WHERE TABLE_SCHEMA = 'rankingdba' AND TABLE_NAME = 'fullprocesos'
       AND INDEX_NAME = 'ix_fullprocesos_fuente_fecha') = 0,
    'CREATE INDEX ix_fullprocesos_fuente_fecha ON rankingdba.fullprocesos (fuente, fecha_captura)',
    'DO 0'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

SET @sql = IF(
    (SELECT COUNT(*) FROM information_schema.STATISTICS
     WHERE TABLE_SCHEMA = 'rankingdba' AND TABLE_NAME = 'fullprocesos'
       AND INDEX_NAME = 'ix_fullprocesos_huella_fecha') = 0,
    'CREATE INDEX ix_fullprocesos_huella_fecha ON rankingdba.fullprocesos (huella, fecha_captura)',
    'DO 0'
);
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;
