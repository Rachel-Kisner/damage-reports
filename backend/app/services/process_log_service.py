# PROCESS LOGS - NEW FILE: technical log of the "generate occupancy packages"
# process (for a settlement and for a bulk run).
#
# Uses Python's standard `logging` module. Records are written as one line per
# event to:  backend/logs/occupancy-packages.log
# (the folder next to the database file, so tests that use a temporary
# database also write their logs to a temporary folder).
#
# Never log passwords, tokens, e-mail addresses or document contents here.
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from .. import database


LOG_FILE_NAME = "occupancy-packages.log"
LOGGER_NAME = "occupancy_packages"

_LEVEL_NAMES = {
    logging.INFO: "INFO",
    logging.WARNING: "WARN",
    logging.ERROR: "ERROR",
}
_FIELD_ORDER = (
    "correlationId",  # CORRELATION ID - NEW
    "settlement",
    "buildingId",
    "eligibleBuildings",
    "attempt",
    "error",
)

_settlement_name: ContextVar[str | None] = ContextVar(
    "occupancy_packages_settlement_name",
    default=None,
)
# CORRELATION ID - NEW: the SettlementProcess the current records belong to
_correlation_id: ContextVar[str | None] = ContextVar(
    "occupancy_packages_correlation_id",
    default=None,
)


def log_file_path() -> Path:
    return database.DATABASE_PATH.parent / "logs" / LOG_FILE_NAME


class _ProcessLogFileHandler(logging.Handler):
    """Appends each record to the log file. The file is opened per record, so
    it can be opened (or deleted) at any time while the server runs."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self._write_lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            line = self.format(record)
            path = log_file_path()
            with self._write_lock:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(line + "\n")
        except Exception:
            self.handleError(record)


class _ProcessLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        timestamp = (
            datetime.fromtimestamp(record.created)
            .astimezone()
            .isoformat(timespec="milliseconds")
        )
        parts = [
            timestamp,
            _LEVEL_NAMES.get(record.levelno, record.levelname),
            record.getMessage(),
        ]
        fields = getattr(record, "fields", {})
        for name in _FIELD_ORDER:
            value = fields.get(name)
            if value is not None:
                parts.append(f"{name}={_clean(value)}")
        return " | ".join(parts)


def _clean(value: object) -> str:
    # Keep every record on a single line.
    return " ".join(str(value).split())


def _build_logger() -> logging.Logger:
    logger = logging.getLogger(LOGGER_NAME)
    if not any(
        isinstance(handler, _ProcessLogFileHandler)
        for handler in logger.handlers
    ):
        handler = _ProcessLogFileHandler()
        handler.setFormatter(_ProcessLogFormatter())
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    # Do not repeat these records in the server console.
    logger.propagate = False
    return logger


_logger = _build_logger()


@contextmanager
def settlement_context(
    settlement_name: str | None,
    correlation_id: str | None = None,  # CORRELATION ID - NEW
) -> Iterator[None]:
    """Every record written inside this block carries the settlement name
    and the correlation ID of the settlement process."""
    token = _settlement_name.set(settlement_name)
    correlation_token = _correlation_id.set(correlation_id)
    try:
        yield
    finally:
        _correlation_id.reset(correlation_token)
        _settlement_name.reset(token)


def error_message(error: BaseException) -> str:
    return str(error).strip() or type(error).__name__


def log_event(
    level: int,
    event: str,
    *,
    building_id: object = None,
    attempt: int | None = None,
    error: str | None = None,
    eligible_buildings: int | None = None,
) -> None:
    _logger.log(
        level,
        event,
        extra={
            "fields": {
                "correlationId": _correlation_id.get(),  # CORRELATION ID - NEW
                "settlement": _settlement_name.get(),
                "buildingId": building_id,
                "eligibleBuildings": eligible_buildings,
                "attempt": attempt,
                "error": error,
            }
        },
    )
