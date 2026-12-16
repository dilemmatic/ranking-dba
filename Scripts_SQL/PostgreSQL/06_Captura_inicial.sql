SELECT rankingdba.capturar_fullprocesos() AS filas_capturadas;

SELECT fecha_captura::date AS fecha, COUNT(*) AS filas
FROM rankingdba.fullprocesos
GROUP BY fecha_captura::date
ORDER BY fecha DESC;
