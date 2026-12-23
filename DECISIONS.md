# Architecture Decisions

These records reflect the [README](README.md) and explicit project requirements. Accepted decisions describe the intended architecture, including components that are still pending.

## ADR-001 — Modular monolith with FastAPI

- **Status** — Accepted
- **Context** — The MVP needs ingestion and retrieval on a resource-conscious Fedora development setup.
- **Decision** — Use one FastAPI application with internal module boundaries. Run the API on the host and use Compose for PostgreSQL and Qdrant.
- **Reason** — This keeps deployment and local development simple while allowing ingestion and retrieval to evolve independently within the codebase.
- **Consequences** — Both workflows share one application and can add modules as features are implemented.

## ADR-002 — Metadata and vector storage

- **Status** — Accepted
- **Context** — Retrieval needs similarity search and structured video and frame relationships.
- **Decision** — Store metadata in PostgreSQL and embeddings in Qdrant. Link records with UUIDs and validate search candidates against PostgreSQL.
- **Reason** — Each store handles the workload it was selected for.
- **Consequences** — Indexing must preserve stable record identities across both stores. Retrieval must handle stale candidates.

## ADR-003 — Local media storage

- **Status** — Accepted
- **Context** — The application needs original video files and preview images.
- **Decision** — Store media on the local filesystem and use originals as the source of truth. Keep MinIO outside the MVP.
- **Reason** — Local storage keeps the MVP's infrastructure and setup small.
- **Consequences** — Metadata stores reference media files. Derived previews can be regenerated from originals.

## ADR-004 — CPU-first visual indexing

- **Status** — Accepted
- **Context** — Indexing should bound CPU and memory requirements and support retries.
- **Decision** — Probe video metadata with FFprobe, sample frames at fixed intervals with FFmpeg and OpenCV, and use one OpenCLIP checkpoint for image and text embeddings. Record the model name and checkpoint version.
- **Reason** — Fixed intervals and bounded batches limit processing costs, and the shared checkpoint keeps image and text vectors compatible.
- **Consequences** — Load the model when needed and reuse records on repeat indexing where practical. A checkpoint change requires compatible vectors for both indexing and search.

## ADR-005 — Similarity-based MVP retrieval

- **Status** — Accepted
- **Context** — The first search version needs to return timestamped visual matches.
- **Decision** — Normalize the query, embed it, retrieve candidates from Qdrant, validate metadata in PostgreSQL, and return results in similarity order.
- **Reason** — This establishes a measurable baseline using the MVP's visual embeddings.
- **Consequences** — Results provide a video UUID, timestamp, and preview. Temporal reasoning, hybrid retrieval, and advanced reranking can be evaluated after the baseline.
