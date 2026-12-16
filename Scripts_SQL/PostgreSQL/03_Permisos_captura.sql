BEGIN;

GRANT USAGE ON SCHEMA rankingdba TO rankingdba_capturador;
GRANT SELECT, INSERT, DELETE ON rankingdba.fullprocesos TO rankingdba_capturador;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA rankingdba TO rankingdba_capturador;
GRANT pg_read_all_stats TO rankingdba_capturador;

COMMIT;
