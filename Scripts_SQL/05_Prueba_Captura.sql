USE bd_binn;
GO
EXEC dbo.CapturaFullProcesos;
GO
SELECT TOP (20) FechaCaptura, COUNT(*) AS Filas
FROM dbo.FullProcesos_2300
GROUP BY FechaCaptura ORDER BY FechaCaptura DESC;
GO
