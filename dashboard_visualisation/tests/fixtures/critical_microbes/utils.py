"""Build the Critical Microbes upload zip from the fixture CSV files, for tests."""

import io
import zipfile
from pathlib import Path

from dashboard_visualisation.critical_microbes.constants import SOURCE_FILE_COLUMNS

FIXTURES_DIR = Path(__file__).resolve().parent


def build_zip(files: dict[str, bytes]) -> bytes:
    """Return a zip holding the given files, by name."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def build_source_zip() -> bytes:
    """Return the zip researchers upload, made from the fixture CSV files."""
    files = {name: (FIXTURES_DIR / name).read_bytes() for name in SOURCE_FILE_COLUMNS}
    return build_zip(files)
