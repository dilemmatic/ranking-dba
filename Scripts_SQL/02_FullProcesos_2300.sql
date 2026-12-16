USE [bd_binn]
GO

/****** Object:  Table [dbo].[FullProcesos_2300]    Script Date: 13-12-2026 19:54:43 ******/
SET ANSI_NULLS ON
GO

SET QUOTED_IDENTIFIER ON
GO

CREATE TABLE [dbo].[FullProcesos_2300](
	[FechaCaptura] [datetime] NOT NULL,
	[plan_handle] [varbinary](64) NOT NULL,
	[sql_handle] [varbinary](64) NOT NULL,
	[statement_start_offset] [int] NOT NULL,
	[statement_end_offset] [int] NOT NULL,
	[execution_count] [bigint] NOT NULL,
	[IO_Total] [bigint] NOT NULL,
	[IO_Por_Ejecucion] [bigint] NOT NULL,
	[CPU_Total_ms] [bigint] NOT NULL,
	[creation_time] [datetime] NOT NULL,
	[last_execution_time] [datetime] NOT NULL,
	[NombreSP] [nvarchar](776) NULL,
	[TextoSQL] [nvarchar](max) NULL
) ON [PRIMARY] TEXTIMAGE_ON [PRIMARY]
GO

