CREATE ROLE IF NOT EXISTS 'rankingdba_capturador';
GRANT SELECT, INSERT, DELETE ON rankingdba.fullprocesos TO 'rankingdba_capturador';
GRANT SELECT ON rankingdba.configuracion TO 'rankingdba_capturador';
GRANT SELECT ON performance_schema.events_statements_summary_by_digest TO 'rankingdba_capturador';
GRANT SELECT ON performance_schema.events_statements_summary_by_program TO 'rankingdba_capturador';
GRANT SELECT ON performance_schema.setup_consumers TO 'rankingdba_capturador';
