CALL rankingdba.capturar_fullprocesos();

SELECT DATE(fecha_captura) AS fecha, COUNT(*) AS filas
FROM rankingdba.fullprocesos
GROUP BY DATE(fecha_captura)
ORDER BY fecha DESC;
