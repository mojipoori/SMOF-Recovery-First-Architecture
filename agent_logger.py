"""Best-effort session logging; logging failures never stop mathematical work."""
from __future__ import annotations

import atexit
import re
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import TextIO

_LOCK = threading.RLock()
_LOG_FILE: TextIO | None = None
_LOG_PATH: Path | None = None
_ORIGINAL_STDOUT: TextIO | None = None
_ORIGINAL_STDERR: TextIO | None = None
_CLOSED = False
_SECRET_PATTERNS = (
    (re.compile(r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s\"']+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)((?:REQUESTY|CONTEXT7)_API_KEY\s*[:=]\s*)[^\s,;\"']+"), r"\1[REDACTED]"),
    (re.compile(r"\brqsty-sk-[A-Za-z0-9_-]{12,}\b", re.I), "[REDACTED_REQUESTY_KEY]"),
    (re.compile(r"\bsk-or-v1-[A-Za-z0-9_-]{12,}\b"), "[REDACTED_PROVIDER_KEY]"),
)


def _redact(value: str) -> str:
    for pattern, replacement in _SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


class _TeeTextStream:
    def __init__(self, console: TextIO, log_file: TextIO):
        self._console = console
        self._log_file = log_file

    @property
    def encoding(self):
        return getattr(self._console, "encoding", "utf-8") or "utf-8"

    @property
    def errors(self):
        return getattr(self._console, "errors", "replace") or "replace"

    @property
    def name(self):
        return getattr(self._console, "name", "<console>")

    def write(self, data: str) -> int:
        if not isinstance(data, str):
            data = str(data)
        with _LOCK:
            try:
                count = self._console.write(data)
            except UnicodeEncodeError:
                safe = data.encode(self.encoding, errors="replace").decode(self.encoding, errors="replace")
                count = self._console.write(safe)
            if not _CLOSED:
                try:
                    self._log_file.write(_redact(data))
                    self._log_file.flush()
                except Exception:
                    # Disk/logging errors must never interfere with workflow execution.
                    pass
            return len(data) if count is None else count

    def flush(self) -> None:
        with _LOCK:
            try:
                self._console.flush()
            finally:
                if not _CLOSED:
                    try:
                        self._log_file.flush()
                    except Exception:
                        pass

    def isatty(self) -> bool:
        try:
            return bool(self._console.isatty())
        except Exception:
            return False

    def fileno(self) -> int:
        return self._console.fileno()

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False

    def seekable(self) -> bool:
        return False

    def close(self) -> None:
        self.flush()


def start_session_logging(log_dir: str | Path | None = None) -> Path | None:
    global _LOG_FILE, _LOG_PATH, _ORIGINAL_STDOUT, _ORIGINAL_STDERR, _CLOSED
    with _LOCK:
        if _LOG_FILE is not None and not _CLOSED and _LOG_PATH is not None:
            return _LOG_PATH
        directory = Path(log_dir).expanduser() if log_dir else Path(__file__).resolve().parent / "logs"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            now = datetime.now().astimezone()
            path = directory / f"smof_session_{now.strftime('%Y%m%d_%H%M%S_%f')}.log"
            handle = path.open("w", encoding="utf-8", errors="replace", buffering=1)
        except Exception as error:
            print(f"[Logger] Session file logging unavailable: {type(error).__name__}: {error}", file=sys.__stderr__)
            return None
        _ORIGINAL_STDOUT, _ORIGINAL_STDERR = sys.stdout, sys.stderr
        _LOG_FILE, _LOG_PATH, _CLOSED = handle, path, False
        sys.stdout = _TeeTextStream(_ORIGINAL_STDOUT, handle)  # type: ignore[assignment]
        sys.stderr = _TeeTextStream(_ORIGINAL_STDERR, handle)  # type: ignore[assignment]
        atexit.register(stop_session_logging)
        print(f"\nSMOF SESSION LOG START | {now.isoformat(timespec='milliseconds')}\nLOG FILE: {path}\n")
        return path


def ensure_session_logging() -> Path | None:
    with _LOCK:
        if _LOG_FILE is not None and not _CLOSED:
            return _LOG_PATH
    return start_session_logging()


def get_log_path() -> Path | None:
    return _LOG_PATH


def log_marker(message: str) -> None:
    timestamp = datetime.now().astimezone().isoformat(timespec="milliseconds")
    print(f"\n[{timestamp}] {message}", flush=True)


def stop_session_logging() -> None:
    global _CLOSED
    with _LOCK:
        if _LOG_FILE is None or _CLOSED:
            return
        try:
            _LOG_FILE.write(f"\nSESSION LOG END | {datetime.now().astimezone().isoformat()}\n")
            _LOG_FILE.flush()
        except Exception:
            pass
        try:
            if _ORIGINAL_STDOUT is not None:
                sys.stdout = _ORIGINAL_STDOUT
            if _ORIGINAL_STDERR is not None:
                sys.stderr = _ORIGINAL_STDERR
        finally:
            try:
                _LOG_FILE.close()
            except Exception:
                pass
            _CLOSED = True
