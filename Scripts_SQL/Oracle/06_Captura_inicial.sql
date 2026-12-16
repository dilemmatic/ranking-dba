BEGIN
    RANKINGDBA.CAPTURAR_FULLPROCESOS;
    COMMIT;
END;
/

SELECT TRUNC(fecha_captura) AS fecha, COUNT(*) AS filas
FROM rankingdba.fullprocesos
GROUP BY TRUNC(fecha_captura)
ORDER BY fecha DESC;
