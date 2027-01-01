from __future__ import annotations

import math
from pathlib import Path
from collections.abc import Iterator

import cv2

from traffic.schemas import TrafficVideoMetadata


class TrafficVideoValidationError(ValueError):
    def __init__(self, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _check_mp4_container(path: Path) -> None:
    with path.open("rb") as video_file:
        header = video_file.read(12)
    supported_brands = {
        b"isom",
        b"iso2",
        b"iso3",
        b"iso4",
        b"iso5",
        b"iso6",
        b"mp41",
        b"mp42",
        b"avc1",
        b"M4V ",
        b"M4VP",
        b"MSNV",
        b"dash",
    }
    if len(header) < 12 or header[4:8] != b"ftyp" or header[8:12] not in supported_brands:
        raise TrafficVideoValidationError("The uploaded file is not a supported MP4 container")


def inspect_mp4(path: Path, *, max_duration_seconds: float) -> TrafficVideoMetadata:
    _check_mp4_container(path)
    try:
        capture = cv2.VideoCapture(str(path))
    except cv2.error as exc:
        raise TrafficVideoValidationError("The MP4 video could not be decoded") from exc
    if not capture.isOpened():
        capture.release()
        raise TrafficVideoValidationError("The MP4 video could not be decoded")

    try:
        frame_rate = float(capture.get(cv2.CAP_PROP_FPS))
        width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        reported_frames = float(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        if (
            not math.isfinite(frame_rate)
            or frame_rate <= 0
            or frame_rate > 240
            or width <= 0
            or height <= 0
        ):
            raise TrafficVideoValidationError("The MP4 video has invalid dimensions or frame rate")

        if math.isfinite(reported_frames) and reported_frames > 0:
            if reported_frames / frame_rate > max_duration_seconds:
                raise TrafficVideoValidationError(
                    "The video exceeds the configured duration limit",
                    status_code=413,
                )

        decoded_frames = 0
        while True:
            decoded, frame = capture.read()
            if not decoded:
                break
            if frame is None or frame.size == 0:
                raise TrafficVideoValidationError("The MP4 video contains an undecodable frame")
            decoded_frames += 1
            if decoded_frames / frame_rate > max_duration_seconds:
                raise TrafficVideoValidationError(
                    "The video exceeds the configured duration limit",
                    status_code=413,
                )

        if decoded_frames == 0:
            raise TrafficVideoValidationError("The MP4 video contains no decodable frames")
        if (
            math.isfinite(reported_frames)
            and reported_frames > 0
            and decoded_frames + max(2, int(reported_frames * 0.05)) < reported_frames
        ):
            raise TrafficVideoValidationError("The MP4 video could not be fully decoded")

        return TrafficVideoMetadata(
            width=width,
            height=height,
            frame_rate=frame_rate,
            decoded_frames=decoded_frames,
            duration_seconds=decoded_frames / frame_rate,
        )
    except cv2.error as exc:
        raise TrafficVideoValidationError("The MP4 video could not be decoded") from exc
    finally:
        capture.release()


def iter_video_frames(path: Path) -> Iterator[object]:
    """Decode frames on demand without retaining them in memory or on disk."""
    try:
        capture = cv2.VideoCapture(str(path))
    except cv2.error as exc:
        raise TrafficVideoValidationError("The MP4 video could not be decoded") from exc
    if not capture.isOpened():
        capture.release()
        raise TrafficVideoValidationError("The MP4 video could not be decoded")
    try:
        while True:
            decoded, frame = capture.read()
            if not decoded:
                return
            if frame is None or frame.size == 0:
                raise TrafficVideoValidationError("The MP4 video contains an undecodable frame")
            yield frame
    except cv2.error as exc:
        raise TrafficVideoValidationError("The MP4 video could not be decoded") from exc
    finally:
        capture.release()
