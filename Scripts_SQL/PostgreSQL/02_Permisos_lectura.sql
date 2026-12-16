BEGIN;

GRANT USAGE ON SCHEMA rankingdba TO rankingdba_lector;
GRANT SELECT ON rankingdba.fullprocesos TO rankingdba_lector;

COMMIT;
