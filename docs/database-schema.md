# Database Schema

Migration 0001 defines the approved MVP schema in `public`. The recording-time fields are accepted under [ADR-007](../DECISIONS.md#adr-007--real-world-recording-time), frame identity and offsets under [ADR-008](../DECISIONS.md#adr-008--frame-identity-and-media-timestamps), and the MVP frame-to-segment rule under [ADR-009](../DECISIONS.md#adr-009--same-video-relational-integrity). Future-phase constraints and [ADR-010](../DECISIONS.md#adr-010--indexing-retries-and-versioned-configuration) remain proposed.

## Storage and MVP scope

PostgreSQL stores metadata and relationships. Qdrant stores embeddings, with `frames.id` as the UUID point ID in each collection. Each collection holds embeddings for one model and version. Original videos and preview images stay on the local filesystem, referenced by `videos.storage_path` and `frames.image_path`. MinIO remains outside the MVP.

Migration 0001 creates `public.videos`, `public.segments`, and `public.frames`. A frame can exist without a segment. `object_instances`, `object_observations`, `events`, and `relationships` are future-phase tables. The separate `public.schema_migrations` table records applied versions and stays in place during rollback.

## Entity relationship diagram

The diagram includes the three MVP business tables and four future-phase tables. The [constraint list](#constraints-and-indexes) distinguishes the implemented keys from the future proposals.

```mermaid
erDiagram
    VIDEOS ||--o{ SEGMENTS : contains
    VIDEOS ||--o{ FRAMES : contains
    SEGMENTS |o--o{ FRAMES : groups
    VIDEOS ||--o{ OBJECT_INSTANCES : contains
    OBJECT_INSTANCES ||--o{ OBJECT_OBSERVATIONS : observed_in
    FRAMES ||--o{ OBJECT_OBSERVATIONS : contains
    OBJECT_INSTANCES ||--o{ EVENTS : performs
    OBJECT_INSTANCES ||--o{ RELATIONSHIPS : source
    OBJECT_INSTANCES ||--o{ RELATIONSHIPS : target

    VIDEOS {
        uuid id PK
        text filename
        double_precision duration "seconds"
        double_precision fps
        text resolution
        text storage_path
        text status
        timestamptz recorded_at
        text recorded_at_source
        numeric recorded_at_confidence
        timestamptz uploaded_at
    }
    SEGMENTS {
        uuid id PK
        uuid video_id FK
        bigint start_time_ms "milliseconds"
        bigint end_time_ms "milliseconds"
        text segment_type
    }
    FRAMES {
        uuid id PK
        uuid video_id FK
        uuid segment_id FK "nullable"
        bigint timestamp_ms "milliseconds"
        text image_path
        text sampling_method
        text sampling_version
    }
    OBJECT_INSTANCES {
        uuid id PK
        uuid video_id FK
        text object_type
        bigint start_time_ms
        bigint end_time_ms
        text tracking_status
    }
    OBJECT_OBSERVATIONS {
        uuid id PK
        uuid video_id FK
        uuid instance_id FK
        uuid frame_id FK
        jsonb bbox
        jsonb attributes
        double_precision confidence
    }
    EVENTS {
        uuid id PK
        uuid instance_id FK
        text event_type
        bigint start_time_ms
        bigint end_time_ms
        text description
    }
    RELATIONSHIPS {
        uuid id PK
        uuid video_id FK
        uuid source_instance_id FK
        uuid target_instance_id FK
        text relation_type
        bigint start_time_ms
        bigint end_time_ms
    }
```

## PostgreSQL columns

Each business table has an `id UUID PRIMARY KEY`, which is non-null. The first three tables document migration 0001. The remaining four tables show the proposed future design. Migration 0001 specifies no database-generated defaults for its business columns.

### videos

The video row can exist before metadata extraction, so duration, FPS, and resolution are nullable.

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `filename` | TEXT | No | Original filename. |
| `duration` | DOUBLE PRECISION | Yes | Positive duration in seconds. The container duration is used when the selected stream has no duration. |
| `fps` | DOUBLE PRECISION | Yes | Positive average frame rate of the selected video stream. |
| `resolution` | TEXT | Yes | Positive dimensions as `WIDTHxHEIGHT`, for example `1920x1080`. |
| `storage_path` | TEXT | No | Filesystem reference to the original. |
| `status` | TEXT | No | Ingestion or indexing state. Migration 0001 leaves the allowed values unrestricted. |
| `recorded_at` | TIMESTAMPTZ | Yes | Real-world recording start, if known. |
| `recorded_at_source` | TEXT | Yes | Source of the recording-time metadata. |
| `recorded_at_confidence` | NUMERIC | Yes | Assessed confidence from 0 to 1 inclusive. NULL means unknown or unassessed. |
| `uploaded_at` | TIMESTAMPTZ | No | Time when the system received the video. |

An upload starts in `uploaded`. M1-04 writes all three validated metadata fields and `metadata_ready` in one update by UUID, allowed from `uploaded` or `metadata_failed`. A probe failure can move only `uploaded` to `metadata_failed`. A rolled-back database write leaves the previous state. An uncertain commit triggers a status lookup by UUID, with no follow-up write. Later indexing states are outside the metadata update predicates. [ADR-012](../DECISIONS.md#adr-012--post-upload-video-metadata)

### segments

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `video_id` | UUID | No | Parent video. |
| `start_time_ms`, `end_time_ms` | BIGINT | No | Start and end offsets in the video. |
| `segment_type` | TEXT | No | Segment category. |

### frames

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `video_id` | UUID | No | Parent video. |
| `segment_id` | UUID | **Yes** | Optional segment in the parent video. |
| `timestamp_ms` | BIGINT | No | Frame offset in milliseconds. |
| `image_path` | TEXT | No | Filesystem reference to the preview image. |
| `sampling_method` | TEXT | No | Method that selected the frame. |
| `sampling_version` | TEXT | No | Version of the sampling configuration or behavior. |

### object_instances

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `video_id` | UUID | No | Video containing the instance. |
| `object_type` | TEXT | No | Object category. |
| `start_time_ms`, `end_time_ms` | BIGINT | No | Instance start and end offsets. |
| `tracking_status` | TEXT | No | Tracking state. |

### object_observations

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `video_id` | UUID | No | Shared video used by both composite foreign keys. |
| `instance_id` | UUID | No | Observed instance. |
| `frame_id` | UUID | No | Frame containing the observation. |
| `bbox` | JSONB | No | Bounding-box data. |
| `attributes` | JSONB | Yes | Additional observed attributes. |
| `confidence` | DOUBLE PRECISION | Yes | Observation confidence when available. |

### events

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `instance_id` | UUID | No | Instance associated with the event. |
| `event_type` | TEXT | No | Event category. |
| `start_time_ms`, `end_time_ms` | BIGINT | No | Event start and end offsets on the instance's video. |
| `description` | TEXT | Yes | Event description. |

### relationships

| Field | PostgreSQL type | Nullable | Meaning |
| --- | --- | --- | --- |
| `video_id` | UUID | No | Shared video used by both composite foreign keys. |
| `source_instance_id` | UUID | No | Source object instance. |
| `target_instance_id` | UUID | No | Target object instance. |
| `relation_type` | TEXT | No | Relationship category. |
| `start_time_ms`, `end_time_ms` | BIGINT | No | Relationship start and end offsets on the shared video timeline. |

## Constraints and indexes

**Approved frame uniqueness** — `UNIQUE (video_id, timestamp_ms, sampling_method, sampling_version)`. A retry with the same sample identity resolves to the existing frame UUID. A different sampling method or version can have its own frame at the same offset.

**Migration 0001 foreign keys**

| Child column(s) | Referenced key |
| --- | --- |
| `segments(video_id)` | `videos(id)` |
| `frames(video_id)` | `videos(id)` |
| `frames(segment_id, video_id)` | `segments(id, video_id)` |

All three use `ON DELETE NO ACTION` and `ON UPDATE NO ACTION`. The composite segment FK targets `segments UNIQUE (id, video_id)` and uses `MATCH SIMPLE`. When `segment_id` is NULL, the independent frame-to-video FK still applies. When it is supplied, the segment must share the frame's video.

**Future-phase foreign keys (PROPOSED)**

| Child column(s) | Referenced key |
| --- | --- |
| `object_instances(video_id)` | `videos(id)` |
| `object_observations(frame_id, video_id)` | `frames(id, video_id)` |
| `object_observations(instance_id, video_id)` | `object_instances(id, video_id)` |
| `events(instance_id)` | `object_instances(id)` |
| `relationships(source_instance_id, video_id)` | `object_instances(id, video_id)` |
| `relationships(target_instance_id, video_id)` | `object_instances(id, video_id)` |

The proposed future composite FKs would require `UNIQUE (id, video_id)` on `frames` and `object_instances` as referenced keys. Both observation references and both relationship references would share the child row's non-null `video_id`.

**Migration 0001 checks** — `frames.timestamp_ms >= 0`. Segment intervals satisfy `start_time_ms >= 0 AND end_time_ms >= start_time_ms`. Recording-time confidence is NULL or between 0 and 1 inclusive.

**Secondary indexes** — Migration 0001 adds nonunique B-tree indexes on `segments(video_id, start_time_ms)` and `frames(segment_id, video_id)`. The frame uniqueness index also supports timestamp-range queries within a video. The remaining indexes are proposed for future migrations.

| Table | Index columns |
| --- | --- |
| `object_instances` | `(video_id, start_time_ms)` |
| `object_observations` | `(frame_id, video_id)`, `(instance_id, video_id)` |
| `events` | `(instance_id, start_time_ms)` |
| `relationships` | `(source_instance_id, video_id)`, `(target_instance_id, video_id)` |

## Timestamp semantics

- **Database offsets** — `frames.timestamp_ms`, `segments.start_time_ms`, and `segments.end_time_ms` are `BIGINT` milliseconds from the start of the source video. Future interval endpoints use the same unit. Rounding higher-precision decoder timestamps remains open and affects frame identity on retries. `videos.duration` is nullable `DOUBLE PRECISION` measured in seconds.
- **HTTP offset** — The existing proposed HTTP contract still returns numeric `timestamp_seconds`. Convert the stored offset at the API boundary by dividing by 1,000. A stored offset of `12500` becomes `12.5` in JSON. See [ADR-006](../DECISIONS.md#adr-006--mvp-http-contract).
- **Real-world times** — `recorded_at` is the recording start when known. `uploaded_at` is system receipt and must never substitute for it. Assign confidence only when it has a basis.

Suggested `recorded_at_source` strings are `camera_metadata`, `container_metadata`, `user_provided`, `inferred`, and `unknown`. The field is nullable and the source enum remains proposed.

## Indexing and retries (PROPOSED)

The values below are a proposed lifecycle. Migration 0001 stores `videos.status` as `TEXT NOT NULL`.

| `videos.status` | Meaning |
| --- | --- |
| `uploaded` | The original is stored and indexing has yet to start. |
| `indexing` | An indexing attempt is running. |
| `indexed` | The attempt completed for the configured sampling profile and collection. Frame rows, previews, and vector writes succeeded. |
| `failed` | The attempt stopped with an error. Existing outputs may be partial. |

- Run indexing within the monolith without a message queue. A proposed conditional status update claims the video for one attempt at a time. Retry an `uploaded` or `failed` video against the same sampling profile and collection. An interrupted attempt may be retried after it is confirmed inactive.
- For each sample, upsert the PostgreSQL row on the approved unique key and keep its UUID. Reuse the saved preview or regenerate it if missing. Upsert the vector in the selected Qdrant collection with the same UUID. PostgreSQL and Qdrant commit separately, so a retry repeats these steps and can repair a row whose vector write was missed.
- Set `indexed` only after all writes complete. A handled failure sets `failed`. Candidate validation in PostgreSQL would exclude videos still in partial states for the selected MVP profile and collection. This status applies to the active indexing configuration.
- **Sampling metadata** — Store `sampling_method` and `sampling_version` on frames. Keep a versioned sampling profile in application configuration with its method and parameters, such as the fixed interval. Reuse the version for equivalent retries and change it when the sample-selection behavior changes.
- **Embedding metadata** — Keep a collection descriptor in deployment configuration, keyed by collection name, with the model name and checkpoint/version. Use the same descriptor for indexing and query embeddings. Retain descriptors for collections still in use. A different model or checkpoint gets a separate collection. This proposal adds no model-management table.

## Open questions

1. Which deterministic rule should convert decoder timestamps with sub-millisecond precision to integer milliseconds?
2. How should the monolith confirm that an interrupted `indexing` attempt is inactive before allowing a retry?
3. How should the active collection and sampling profile be switched, and how should readers distinguish video readiness for the newly selected configuration from readiness for the previous one?
4. Which source values and provenance rules should recording-time metadata use beyond the fields and range check accepted in ADR-007?
5. Should the proposed same-video constraints for observations and relationships be adopted in a future migration?
