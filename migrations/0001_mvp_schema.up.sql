-- Run with psql --single-transaction --set=ON_ERROR_STOP=1.
\set ON_ERROR_STOP on

CREATE TABLE IF NOT EXISTS public.schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

LOCK TABLE public.schema_migrations IN SHARE ROW EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM public.schema_migrations WHERE version = 1) THEN
        RAISE EXCEPTION 'Migration 0001 is already applied';
    END IF;
END;
$$;

CREATE TABLE public.videos (
    id UUID PRIMARY KEY,
    filename TEXT NOT NULL,
    duration DOUBLE PRECISION,
    fps DOUBLE PRECISION,
    resolution TEXT,
    storage_path TEXT NOT NULL,
    status TEXT NOT NULL,
    recorded_at TIMESTAMPTZ,
    recorded_at_source TEXT,
    recorded_at_confidence NUMERIC,
    uploaded_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT videos_recorded_at_confidence_check CHECK (
        recorded_at_confidence IS NULL
        OR (recorded_at_confidence >= 0 AND recorded_at_confidence <= 1)
    )
);

CREATE TABLE public.segments (
    id UUID PRIMARY KEY,
    video_id UUID NOT NULL,
    start_time_ms BIGINT NOT NULL,
    end_time_ms BIGINT NOT NULL,
    segment_type TEXT NOT NULL,
    CONSTRAINT segments_video_fk FOREIGN KEY (video_id)
        REFERENCES public.videos (id) ON DELETE NO ACTION ON UPDATE NO ACTION,
    CONSTRAINT segments_id_video_key UNIQUE (id, video_id),
    CONSTRAINT segments_time_range_check CHECK (
        start_time_ms >= 0 AND end_time_ms >= start_time_ms
    )
);

CREATE TABLE public.frames (
    id UUID PRIMARY KEY,
    video_id UUID NOT NULL,
    segment_id UUID,
    timestamp_ms BIGINT NOT NULL,
    image_path TEXT NOT NULL,
    sampling_method TEXT NOT NULL,
    sampling_version TEXT NOT NULL,
    CONSTRAINT frames_video_fk FOREIGN KEY (video_id)
        REFERENCES public.videos (id) ON DELETE NO ACTION ON UPDATE NO ACTION,
    CONSTRAINT frames_segment_video_fk FOREIGN KEY (segment_id, video_id)
        REFERENCES public.segments (id, video_id)
        MATCH SIMPLE ON DELETE NO ACTION ON UPDATE NO ACTION,
    CONSTRAINT frames_sample_key UNIQUE (video_id, timestamp_ms, sampling_method, sampling_version),
    CONSTRAINT frames_timestamp_check CHECK (timestamp_ms >= 0)
);

CREATE INDEX segments_video_start_idx ON public.segments (video_id, start_time_ms);
CREATE INDEX frames_segment_video_idx ON public.frames (segment_id, video_id);

INSERT INTO public.schema_migrations (version) VALUES (1);
