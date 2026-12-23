-- Run with psql --single-transaction --set=ON_ERROR_STOP=1.
\set ON_ERROR_STOP on

LOCK TABLE public.schema_migrations IN SHARE ROW EXCLUSIVE MODE;

DO $$
BEGIN
    IF (SELECT max(version) FROM public.schema_migrations) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION 'Cannot roll back migration 0001 unless it is the latest applied version';
    END IF;
END;
$$;

DROP TABLE public.frames;
DROP TABLE public.segments;
DROP TABLE public.videos;

DELETE FROM public.schema_migrations WHERE version = 1;
