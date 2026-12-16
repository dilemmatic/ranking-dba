-- Requiere que pg_stat_statements esté en shared_preload_libraries y el servidor
-- haya sido reiniciado cuando corresponda. Ejecutar como administrador de la base.
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
