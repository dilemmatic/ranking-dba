CREATE DATABASE IF NOT EXISTS rankingdba
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS rankingdba.configuracion (
    id TINYINT UNSIGNED NOT NULL PRIMARY KEY,
    dias_retencion INT NOT NULL
) ENGINE=InnoDB;

INSERT IGNORE INTO rankingdba.configuracion (id, dias_retencion) VALUES (1, 24);

CREATE TABLE IF NOT EXISTS rankingdba.fullprocesos (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    fecha_captura DATETIME(6) NOT NULL,
    fuente VARCHAR(16) NOT NULL,
    base_datos VARCHAR(128) NULL,
    huella VARCHAR(255) NOT NULL,
    digest VARCHAR(64) NULL,
    digest_text LONGTEXT NULL,
    objeto_tipo VARCHAR(32) NULL,
    objeto_nombre VARCHAR(256) NULL,
    llamadas BIGINT NOT NULL DEFAULT 0,
    tiempo_total_ms DOUBLE NULL,
    tiempo_promedio_ms DOUBLE NULL,
    cpu_total_ms DOUBLE NULL,
    filas_examinadas BIGINT NULL,
    filas_enviadas BIGINT NULL,
    filas_afectadas BIGINT NULL,
    errores BIGINT NULL,
    advertencias BIGINT NULL,
    primera_vez DATETIME NULL,
    ultima_vez DATETIME NULL,
    PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
