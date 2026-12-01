"""Check if the data is valid for the dashboard visualisation."""

import io
import zipfile
import zlib

import structlog

from dashboard_visualisation.critical_microbes.constants import SOURCE_FILE_COLUMNS
from dashboard_visualisation.utils.uploads import SourceFile, read_zip_files, validate_csv

LOGGER = structlog.get_logger(__name__)


def validate_source_file(
    source_file: SourceFile,
    filename: str = "",
    size_bytes: int | None = None,
) -> str | None:
    """Validate that the upload is a zip holding each CSV file, with its expected columns.

    NOTE: We don't need filename or size_bytes, but the fn signature in registry.py requires it.
    """
    try:
        files = read_zip_files(source_file)
    except (
        zipfile.BadZipFile,
        RuntimeError,
        NotImplementedError,
        zlib.error,
        EOFError,
        ValueError,
    ) as exc:
        LOGGER.warning(
            "critical_microbes.unreadable_zip",
            error_type=type(exc).__name__,
            error=str(exc),
        )
        return (
            f"An error occurred while reading your zip file: {exc} "
            f"Upload a .zip file containing the following files: {', '.join(SOURCE_FILE_COLUMNS)}."
        )
    for file_name, columns in SOURCE_FILE_COLUMNS.items():
        if file_name not in files:
            return f"The zip is missing the file: '{file_name}'."

        result = validate_csv(io.BytesIO(files[file_name]))
        if not result.is_valid:
            errors = "; ".join(result.errors)
            return f"Errors in {file_name}: {errors}"

        missing_columns = set(columns) - set(result.columns)
        if missing_columns:
            return (
                f"{file_name} is missing the following columns: "
                f"{', '.join(sorted(missing_columns))}"
            )
    return None
