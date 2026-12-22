import json
import logging
import sys
from datetime import datetime, timezone


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        payload.update(getattr(record, "ctx", None) or {})
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("clauseguard")
    logger.handlers = [handler]
    logger.setLevel(level.upper())
    logger.propagate = False


def log_event(logger: logging.Logger, event: str, level: int = logging.INFO, **ctx) -> None:
    """Structured log line. Pass IDs, statuses and timings only. Never document text."""
    logger.log(level, event, extra={"ctx": ctx})