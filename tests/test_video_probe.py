import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from video_retrieval.video_probe import MetadataProbeError, ProbedMetadata, probe_video_metadata


class VideoProbeTests(TestCase):
    def setUp(self) -> None:
        self.run = self.enterContext(patch("video_retrieval.video_probe.subprocess.run"))
        self.path = Path("/tmp/original.mp4")
        self.stream = {"width": 1920, "height": 1080, "duration": "1.25", "avg_frame_rate": "30000/1001"}

    def set_output(self) -> None:
        self.run.return_value.stdout = json.dumps({
            "streams": [self.stream], "format": {"duration": "2.5"},
        }).encode()

    def test_requests_only_metadata_and_parses_fractional_frame_rate(self) -> None:
        self.set_output()
        result = probe_video_metadata(self.path)
        self.assertEqual(result, ProbedMetadata(1.25, 1920, 1080, 30000 / 1001))
        self.assertEqual(result.resolution, "1920x1080")
        args = self.run.call_args.args[0]
        self.assertEqual(args, [
            "ffprobe", "-v", "error", "-protocol_whitelist", "file", "-enable_drefs", "0",
            "-select_streams", "V:0", "-show_entries",
            "stream=width,height,duration,avg_frame_rate:format=duration", "-of", "json",
            str(self.path),
        ])
        self.assertEqual(self.run.call_args.kwargs["timeout"], 8)
        self.assertFalse(self.run.call_args.kwargs.get("shell", False))
        self.assertEqual(self.run.call_args.kwargs["stderr"], subprocess.DEVNULL)

    def test_uses_container_duration_when_stream_duration_is_unavailable(self) -> None:
        self.stream.pop("duration")
        self.set_output()
        self.assertEqual(probe_video_metadata(self.path).duration, 2.5)
        self.stream["duration"] = "N/A"
        self.set_output()
        self.assertEqual(probe_video_metadata(self.path).duration, 2.5)

    def test_rejects_malformed_values_even_with_container_duration_available(self) -> None:
        for key, values in {
            "width": (None, "1920", 1920.0, True, 0),
            "height": (-1,),
            "duration": ("bad", "0", "-1", "NaN", "inf", float("inf"), "9" * 400),
            "avg_frame_rate": (None, "0/0", "0/1", "1/0", "NaN", "Infinity", "-1/1", 30, "30"),
        }.items():
            original = self.stream[key]
            for value in values:
                with self.subTest(key=key, value=value):
                    self.stream[key] = value
                    self.set_output()
                    with self.assertRaisesRegex(MetadataProbeError, "Invalid FFprobe metadata"):
                        probe_video_metadata(self.path)
            self.stream[key] = original

    def test_rejects_missing_fields_and_malformed_json(self) -> None:
        for output in (b"{", b"null", b"{}", b'{"streams":[]}', b'{"streams":[{"width":16,"height":16}]}'):
            with self.subTest(output=output):
                self.run.return_value.stdout = output
                with self.assertRaisesRegex(MetadataProbeError, "Invalid FFprobe metadata"):
                    probe_video_metadata(self.path)

    def test_classifies_process_failures_without_exposing_output(self) -> None:
        for error, message in (
            (FileNotFoundError(), "executable missing"),
            (subprocess.TimeoutExpired("ffprobe", 8), "timed out"),
            (subprocess.CalledProcessError(1, "ffprobe", stderr=b"sensitive"), "exited unsuccessfully"),
            (PermissionError(), "could not be started"),
        ):
            with self.subTest(error=type(error)):
                self.run.side_effect = error
                with self.assertRaisesRegex(MetadataProbeError, message) as failure:
                    probe_video_metadata(self.path)
                self.assertNotIn("sensitive", str(failure.exception))


class FFprobeTests(TestCase):
    def test_unreadable_media_fails_real_probe(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "unreadable.mp4"
            path.write_bytes(b"not a video")
            with self.assertRaisesRegex(MetadataProbeError, "exited unsuccessfully"):
                probe_video_metadata(path)
