"""Stream, validate, and store one video upload."""

import json
import logging
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from python_multipart import MultipartParser
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import parse_options_header
from starlette.requests import ClientDisconnect

from .video_probe import (
    FFPROBE,
    FFPROBE_TIMEOUT_SECONDS,
    FILE_PROTOCOL,
    MetadataProbeError,
    probe_video_metadata,
)
from .video_repository import (
    CommitUncertain,
    PostgresVideoRepository,
    VideoMetadata,
    VideoRepository,
)

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_HEADER_BYTES = 16 * 1024
MAX_MULTIPART_OVERHEAD = MAX_HEADER_BYTES + 1024
MP4_BRANDS = frozenset({
    "isom", "iso2", "iso3", "iso4", "iso5", "iso6", "iso7", "iso8", "iso9",
    "mp41", "mp42", "avc1", "dash", "M4V ", "MSNV",
})
ERROR_CODES = {400: "malformed_request", 415: "unsupported_media_type", 422: "validation_error"}


class UploadResponse(BaseModel):
    video_id: UUID


class UploadError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class MultipartVideo:
    """Write the sole file part to disk while enforcing the file size."""

    def __init__(self, output: BinaryIO, max_bytes: int) -> None:
        self.output = output
        self.max_bytes = max_bytes
        self.size = 0
        self.filename: str | None = None
        self.complete = False
        self.header_bytes = 0
        self.header_name = bytearray()
        self.header_value = bytearray()
        self.disposition: bytes | None = None

    def on_part_begin(self) -> None:
        if self.filename is not None:
            raise UploadError(422, "Provide exactly one file field.")

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._append_header(self.header_name, data, start, end)

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._append_header(self.header_value, data, start, end)

    def _append_header(self, target: bytearray, data: bytes, start: int, end: int) -> None:
        self.header_bytes += end - start
        if self.header_bytes > MAX_HEADER_BYTES:
            raise UploadError(400, "Multipart headers are too large.")
        target.extend(memoryview(data)[start:end])

    def on_header_end(self) -> None:
        if self.header_name.lower() == b"content-disposition":
            if self.disposition is not None:
                raise UploadError(400, "Invalid multipart headers.")
            self.disposition = bytes(self.header_value)
        self.header_name.clear()
        self.header_value.clear()

    def on_headers_finished(self) -> None:
        disposition, options = parse_options_header(self.disposition)
        filename = options.get(b"filename", b"").decode("utf-8", errors="replace")
        filename = filename.replace("\\", "/").rsplit("/", 1)[-1]
        if disposition.lower() != b"form-data" or options.get(b"name") != b"file":
            raise UploadError(422, "Provide exactly one file field.")
        if not filename or "\0" in filename:
            raise UploadError(422, "The file field must have a filename.")
        self.filename = filename

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.size += end - start
        if self.size > self.max_bytes:
            raise UploadError(422, "The video exceeds the upload size limit.")
        self.output.write(memoryview(data)[start:end])

    def on_end(self) -> None:
        self.complete = True


async def receive_video(
    request: Request, boundary: bytes, output: BinaryIO, max_bytes: int
) -> str:
    video = MultipartVideo(output, max_bytes)
    parser = MultipartParser(boundary, {
        "on_part_begin": video.on_part_begin,
        "on_header_field": video.on_header_field,
        "on_header_value": video.on_header_value,
        "on_header_end": video.on_header_end,
        "on_headers_finished": video.on_headers_finished,
        "on_part_data": video.on_part_data,
        "on_end": video.on_end,
    })
    received = 0
    try:
        async for chunk in request.stream():
            received += len(chunk)
            if received > max_bytes + MAX_MULTIPART_OVERHEAD:
                raise UploadError(422, "The video exceeds the upload size limit.")
            if chunk:
                await run_in_threadpool(parser.write, chunk)
        parser.finalize()
    except (MultipartParseError, ClientDisconnect) as error:
        raise UploadError(400, "Could not parse multipart upload.") from error
    if not video.complete:
        raise UploadError(400, "Incomplete multipart upload.")
    if video.filename is None or video.size == 0:
        raise UploadError(422, "Provide a nonempty video file.")
    return video.filename


def validate_mp4(path: Path) -> None:
    try:
        result = subprocess.run(
            [
                FFPROBE, "-v", "error", *FILE_PROTOCOL,
                "-read_intervals", "%+#64", "-count_frames", "-select_streams", "V:0",
                "-show_entries", "format=format_name:format_tags=major_brand:stream=nb_read_frames",
                "-of", "json", str(path),
            ],
            capture_output=True,
            timeout=FFPROBE_TIMEOUT_SECONDS,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        raise UploadError(422, "The file could not be read as an MP4 video.") from error

    probe = json.loads(result.stdout)
    container = probe.get("format", {})
    brand = container.get("tags", {}).get("major_brand")
    if "mp4" not in container.get("format_name", "").split(",") or brand not in MP4_BRANDS:
        raise UploadError(422, "Only MP4 video is supported.")
    streams = probe.get("streams", [])
    frame_count = streams[0].get("nb_read_frames", "") if streams else ""
    if result.stderr or not str(frame_count).isdigit() or int(frame_count) == 0:
        raise UploadError(422, "The MP4 contains no readable video frames.")


def store_video(
    staged: Path, root: Path, video: VideoMetadata, repository: VideoRepository
) -> None:
    validate_mp4(staged)
    destination = root / video.storage_path
    # Both paths are on the same filesystem. Publishing must never replace an original.
    os.link(staged, destination)
    try:
        repository.save(video)
    except CommitUncertain:
        try:
            confirmed = repository.exists(video.id)
        except Exception:
            confirmed = False
            logger.warning("PostgreSQL verification failed for upload %s", video.id)
        if not confirmed:
            # A missing row may still be uncommitted in the original database session.
            logger.error("Retained original for reconciliation after uncertain commit: %s", video.id)
            raise
    except Exception:
        destination.unlink()
        raise

    extract_video_metadata(destination, video.id, repository)


def extract_video_metadata(path: Path, video_id: UUID, repository: VideoRepository) -> None:
    try:
        metadata = probe_video_metadata(path)
    except Exception as error:
        reason = str(error) if isinstance(error, MetadataProbeError) else type(error).__name__
        logger.warning("Metadata probe failed for video %s (%s)", video_id, reason)
        metadata = None

    target_status = "metadata_failed" if metadata is None else "metadata_ready"
    try:
        if metadata is None:
            updated = repository.mark_metadata_failed(video_id)
        else:
            updated = repository.save_metadata(video_id, metadata)
        if not updated:
            logger.warning("Metadata update did not match an eligible row for video %s", video_id)
    except CommitUncertain:
        try:
            status = repository.status(video_id)
        except Exception:
            status = None
        if status == target_status:
            logger.info("Confirmed metadata status %s for video %s", target_status, video_id)
        else:
            logger.warning("Could not confirm metadata commit for video %s", video_id)
    except Exception as error:
        logger.warning("Metadata persistence failed for video %s (%s)", video_id, type(error).__name__)


async def get_video_repository() -> VideoRepository:
    return PostgresVideoRepository()


@router.post(
    "/videos",
    status_code=201,
    response_model=UploadResponse,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {"file": {"type": "string", "format": "binary"}},
                        "required": ["file"],
                        "additionalProperties": False,
                    }
                }
            },
        }
    },
)
async def upload_video(
    request: Request, repository: VideoRepository = Depends(get_video_repository)
) -> UploadResponse | Response:
    uploaded_at = datetime.now(UTC)
    try:
        media_type, options = parse_options_header(request.headers.get("content-type"))
        if media_type.lower() != b"multipart/form-data":
            raise UploadError(415, "Expected multipart/form-data.")
        boundary = options.get(b"boundary", b"")
        if not boundary or len(boundary) > 70:
            raise UploadError(400, "Invalid multipart boundary.")

        max_bytes = request.app.state.upload_max_bytes
        root = Path(os.environ.get("VIDEO_STORAGE_DIR", "data/videos")).resolve()
        root.mkdir(parents=True, exist_ok=True)
        video_id = uuid4()
        with TemporaryDirectory(dir=root, prefix=".upload-") as work_dir:
            staged = Path(work_dir) / "input"
            with staged.open("wb") as output:
                filename = await receive_video(request, boundary, output, max_bytes)
            video = VideoMetadata(video_id, filename, f"{video_id}.mp4", uploaded_at)
            await run_in_threadpool(store_video, staged, root, video, repository)
        return UploadResponse(video_id=video_id)
    except UploadError as error:
        return JSONResponse(
            status_code=error.status,
            content={"error": {"code": ERROR_CODES[error.status], "message": str(error)}},
        )
    except Exception as error:
        logger.error("Video upload failed (%s)", type(error).__name__)
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "Could not store video."}},
        )
