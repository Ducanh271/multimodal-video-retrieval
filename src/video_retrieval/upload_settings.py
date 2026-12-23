"""Configuration shared by the API startup and local launcher."""

DEFAULT_MAX_BYTES = 100 * 1024 * 1024


class UploadConfigurationError(ValueError):
    """The upload limit cannot be used."""


def upload_max_bytes(value: str | None) -> int:
    if value is None:
        return DEFAULT_MAX_BYTES
    try:
        limit = int(value)
        if limit > 0:
            return limit
    except ValueError:
        pass
    raise UploadConfigurationError("VIDEO_UPLOAD_MAX_BYTES must be a positive integer.") from None
