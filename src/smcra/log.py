import logging
import sys
from pathlib import Path

FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
DATEFMT = "%H:%M:%S"
_ROOT = str(Path(__file__).resolve().parents[2])


class RelativePathFormatter(logging.Formatter):
    """Writes paths inside the project relative to the project folder, so logs carry no
    user name or local folder layout."""

    def format(self, record: logging.LogRecord) -> str:
        text = super().format(record)
        for root in (_ROOT, _ROOT.replace("\\", "/")):
            text = text.replace(root + "\\", "").replace(root + "/", "").replace(root, ".")
        return text


def formatter() -> logging.Formatter:
    return RelativePathFormatter(FORMAT, DATEFMT)


def setup(level: int = logging.INFO) -> None:
    # console output may be a Windows code page; never let a character such as '→' break logging
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    logging.basicConfig(level=level, stream=sys.stdout, format=FORMAT, datefmt=DATEFMT, force=True)
    for h in logging.getLogger().handlers:
        h.setFormatter(formatter())
