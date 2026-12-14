"""Bounded, opt-in diagnostics for the private NewsPilot receiver."""
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit

log = logging.getLogger(__name__)
_path = os.getenv("NEWSPILOT_TELEMETRY_PATH")
_started = datetime.now(timezone.utc).isoformat()
_counts: dict[str, int] = {}
_stories: dict[str, dict] = {}
_buffer_remaining: int | None = None
_error: str | None = None
_outcome: str | None = None
_threshold: int | None = None
_feeds: dict[str, list[int]] = {}


def feeds(registry, articles, now) -> None:
    if not _path:
        return
    _feeds.update((feed.name, [0, 0]) for feed in registry)
    start = now - timedelta(hours=24)
    end = now + timedelta(minutes=5)
    for item in articles:
        entry = _feeds.get(item.get("feed_name"))
        if entry is not None:
            entry[0] += 1
            stamp = item.get("published_at")
            if stamp and start <= stamp <= end:
                entry[1] += 1


def outcome(reason: str) -> None:
    global _outcome
    _outcome = reason[:120]


def default_outcome(reason: str) -> None:
    if _outcome is None:
        outcome(reason)


def editorial(threshold: int) -> None:
    global _threshold
    _threshold = threshold


def count(key: str, amount: int = 1) -> None:
    if _path:
        _counts[key] = _counts.get(key, 0) + amount


def remaining(value: int | None) -> None:
    global _buffer_remaining
    if _path and value is not None:
        _buffer_remaining = value


def error(category: str) -> None:
    global _error
    if _path:
        _error = category[:80]


def story(cluster: dict, status: str, **details) -> None:
    if not _path:
        return
    try:
        key = cluster["cluster_id"]
        if key not in _stories and len(_stories) >= 12:
            return
        original = cluster["representative_article"]
        _stories.setdefault(key, {
            "id": key,
            "title": cluster["representative_title"][:240],
            "source": original.get("source", "")[:90],
            "url": original.get("canonical_url"),
            "firstSeen": _started,
            "category": original.get("category", "")[:60],
        }).update(status=status, **details)
    except (KeyError, TypeError, AttributeError):
        pass


def finish(code: int) -> None:
    if not _path or not os.getenv("GITHUB_RUN_ID"):
        return
    try:
        payload = {
            "run": {
                "id": os.environ["GITHUB_RUN_ID"] + "-" + os.getenv("GITHUB_RUN_ATTEMPT", "1"),
                "trigger": os.getenv("GITHUB_EVENT_NAME"),
                "started": _started,
                "finished": datetime.now(timezone.utc).isoformat(),
                "status": "success" if code == 0 else "failure",
                "counts": _counts,
            },
            "stories": list(_stories.values()),
        }
        if _buffer_remaining is not None:
            payload["run"]["bufferRemaining"] = _buffer_remaining
        if _error:
            payload["run"]["error"] = _error
        if _outcome:
            payload["run"]["outcome"] = _outcome
        if _threshold is not None:
            payload["run"]["editorialThreshold"] = _threshold
        if _feeds:
            payload["run"]["feeds"] = _feeds
        Path(_path).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    except (OSError, TypeError, ValueError):
        log.warning("NewsPilot snapshot could not be written")


def send() -> None:
    """Send only the bounded runner snapshot to the preconfigured private endpoint."""
    import requests

    key = os.getenv("NEWSPILOT_INGEST_KEY")
    url = os.getenv("NEWSPILOT_INGEST_URL") or ""
    parsed = urlsplit(url)
    if not key or not _path or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.path != "/api/ingest":
        return
    try:
        path = Path(_path)
        if not path.exists() or path.stat().st_size > 50000:
            return
        response = requests.post(url, data=path.read_bytes(), timeout=8, allow_redirects=False,
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
        if response.status_code != 200:
            log.warning("NewsPilot receiver rejected telemetry (HTTP %d)", response.status_code)
    except (OSError, requests.RequestException):
        log.warning("NewsPilot telemetry receiver was unavailable")


if __name__ == "__main__":
    send()
