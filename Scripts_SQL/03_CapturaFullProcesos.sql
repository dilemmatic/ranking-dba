USE [bd_binn];
GO
  
CREATE PROC [dbo].[CapturaFullProcesos]  
AS  
BEGIN  
  
    SET NOCOUNT ON;  
  
    INSERT INTO dbo.FullProcesos_2300  
    (  
        FechaCaptura,  
        plan_handle,  
        sql_handle,  
        statement_start_offset,  
        statement_end_offset,  
        execution_count,  
        IO_Total,  
        IO_Por_Ejecucion,  
        CPU_Total_ms,  
        creation_time,  
        last_execution_time,  
        NombreSP,  
        TextoSQL  
    )  
    SELECT  
        GETDATE(),  
        qs.plan_handle,  
        qs.sql_handle,  
        qs.statement_start_offset,  
        qs.statement_end_offset,  
        qs.execution_count,  
        qs.total_logical_reads + qs.total_logical_writes,  
        (qs.total_logical_reads + qs.total_logical_writes)  
            / NULLIF(qs.execution_count, 0),  
        qs.total_worker_time / 1000,  
        qs.creation_time,  
        qs.last_execution_time,  
  
        -- Nombre del procedimiento almacenado  
        CASE  
            WHEN st.objectid IS NOT NULL  
                 AND st.objectid > 0  
            THEN  
                QUOTENAME(DB_NAME(st.dbid)) + N'.' +  
                QUOTENAME(OBJECT_SCHEMA_NAME(  
                    st.objectid, st.dbid)) + N'.' +  
                QUOTENAME(OBJECT_NAME(  
                    st.objectid, st.dbid))  
            ELSE N'AD HOC / SQL DINAMICO'  
        END,  
  
        -- Sentencia SQL específica dentro del plan  
        SUBSTRING  
        (  
            st.text,  
            (qs.statement_start_offset / 2) + 1,  
            (  
                CASE  
                    WHEN qs.statement_end_offset = -1  
                    THEN DATALENGTH(st.text)  
                    ELSE qs.statement_end_offset  
                END - qs.statement_start_offset  
            ) / 2 + 1  
        )  
  
    FROM sys.dm_exec_query_stats AS qs  
  
    OUTER APPLY sys.dm_exec_sql_text(qs.sql_handle) AS st;  
  
    SELECT @@ROWCOUNT AS FilasCapturadas;  
  
    DELETE FROM dbo.FullProcesos_2300  
    WHERE FechaCaptura < DATEADD(DD, -24, GETDATE());  
  
END  
GO
