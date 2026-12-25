"""Read metadata from a stored original using FFprobe."""

import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

FFPROBE = "ffprobe"
FFPROBE_TIMEOUT_SECONDS = 8
FILE_PROTOCOL = ("-protocol_whitelist", "file")


@dataclass(frozen=True)
class ProbedMetadata:
    duration: float
    width: int
    height: int
    fps: float

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}"


class MetadataProbeError(RuntimeError):
    """FFprobe could not produce complete, valid metadata."""


def _parse_metadata(output: bytes) -> ProbedMetadata:
    probe = json.loads(output)
    stream = probe["streams"][0]
    width, height = stream["width"], stream["height"]
    if type(width) is not int or type(height) is not int or min(width, height) <= 0:
        raise ValueError("Invalid video dimensions")

    duration = stream.get("duration")
    if duration in (None, "N/A"):
        duration = probe["format"]["duration"]
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", str(duration)):
        raise ValueError("Invalid video duration")
    seconds = float(duration)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid video duration")

    rate = re.fullmatch(r"([0-9]+)/([0-9]+)", stream["avg_frame_rate"])
    if rate is None:
        raise ValueError("Invalid frame rate")
    numerator, denominator = map(int, rate.groups())
    fps = numerator / denominator
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("Invalid frame rate")
    return ProbedMetadata(seconds, width, height, fps)


def probe_video_metadata(path: Path) -> ProbedMetadata:
    try:
        result = subprocess.run(
            [
                FFPROBE, "-v", "error", *FILE_PROTOCOL,
                "-enable_drefs", "0", "-select_streams", "V:0",
                "-show_entries", "stream=width,height,duration,avg_frame_rate:format=duration",
                "-of", "json", str(path),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=FFPROBE_TIMEOUT_SECONDS,
            check=True,
        )
    except FileNotFoundError as error:
        raise MetadataProbeError("FFprobe executable missing") from error
    except subprocess.TimeoutExpired as error:
        raise MetadataProbeError("FFprobe timed out") from error
    except subprocess.CalledProcessError as error:
        raise MetadataProbeError("FFprobe exited unsuccessfully") from error
    except OSError as error:
        raise MetadataProbeError("FFprobe could not be started") from error

    try:
        return _parse_metadata(result.stdout)
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError) as error:
        raise MetadataProbeError("Invalid FFprobe metadata") from error
