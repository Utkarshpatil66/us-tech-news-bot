from datetime import datetime, timedelta, timezone
from io import BytesIO
import json
from unittest.mock import Mock

from PIL import Image
import pytest
import requests

from app import article, buffer, tech, tech_media
from app.database import StateStore


def image_bytes():
    image = BytesIO()
    Image.new("RGB", (300, 240), "blue").save(image, "PNG")
    return image.getvalue()


def sample_article(now, url="https://openai.com/news/announcement"):
    return {
        "id": url, "link": url, "canonical_url": url, "tier": 1,
        "source": "OpenAI", "published_at": now,
        "title": "OpenAI releases a new reasoning model for scientific workflows",
        "summary": "OpenAI releases a new reasoning model for scientific workflows today.",
    }


def test_discovery_collapses_same_event_and_prefers_recent_news():
    now = datetime.now(timezone.utc)
    original = sample_article(now)
    duplicate = sample_article(now, "https://example.com/report")
    older = {**sample_article(now - timedelta(hours=7), "https://example.com/older"),
             "title": "Nvidia launches a high capacity accelerator for servers"}
    results = tech.candidates([original, original, duplicate, older], [], now)
    assert len(results) == 2
    assert len(results[0]["articles"]) == 2
    history = [{"article_urls": [original["canonical_url"]], "title": original["title"]}]
    assert tech.candidates([duplicate], history, now) == []


def test_editorial_requires_importance_evidence_and_short_copy(monkeypatch):
    now = datetime.now(timezone.utc)
    story = tech.candidates([sample_article(now)], [], now)[0]
    good = {"id": story["cluster_id"], "score": 91, "breaking": True,
            "headline": "OpenAI releases a new reasoning model for scientific workflows",
            "evidence": "releases a new reasoning model"}
    response = [dict(good, score=42), dict(good, evidence="invented model is available now"),
                dict(good, headline="Too short"), good, good]
    monkeypatch.setattr(tech.ai, "_chat", lambda *args, **kwargs: json.dumps(response))
    assert tech.decisions([story], [], 75) == [(91, True, story, good["headline"])]


def test_image_metadata_validation_and_rights(monkeypatch):
    url = "https://cdn.example/news.png"
    assert article.extract_og_image(f'<meta content="{url}" name="twitter:image">') == url
    assert article.extract_og_image(f'<meta property="og:image" content="{url}">') == url
    assert tech_media.validate_image(image_bytes()) == "png"
    assert tech_media.validate_image(b"<html>fake</html>") is None
    response = Mock(spec=requests.Response)
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.url = url
    response.headers = {"Content-Type": "image/png"}
    response.iter_content.return_value = [image_bytes()]
    monkeypatch.setattr(article, "_get_public_url", lambda *args, **kwargs: response)
    assert tech_media.download_image(url)[1] == "png"
    assert tech_media.download_image("http://cdn.example/news.png") is None
    item = sample_article(datetime.now(timezone.utc))
    assert tech_media.approved_media([item], {}) is None
    rights = {item["canonical_url"]: {"image_url": url, "rights": "permission",
                                     "permission_url": "https://example.com/license", "credit": "Owner"}}
    assert tech_media.approved_media([item], rights)[0]["credit"] == "Owner"


def test_buffer_upload_and_mutation_attach_asset(monkeypatch):
    upload = Mock(status_code=201)
    upload.json.return_value = {"id": "img", "type": "image", "status": "ready"}
    create = Mock(status_code=200, headers={})
    create.json.return_value = {"data": {"createPost": {"post": {"id": "post", "assets": [{"id": "img"}]}}}}
    send = Mock(side_effect=[upload, create, create])
    monkeypatch.setattr(buffer.requests, "post", send)
    monkeypatch.setattr(buffer.config, "BUFFER_ACCESS_TOKEN", "fake")
    assert buffer.upload_image("org", b"image", "png") == "img"
    assert send.call_args.kwargs["headers"]["Upload-Length"] == "5"
    assert buffer.create_image_post("channel", "Sample headline", "2026-12-12T18:00:00Z", "img")["id"] == "post"
    assert 'image: {id: "img"}' in send.call_args.kwargs["json"]["query"]
    buffer.create_image_post("channel", "Sample headline", None, "img")
    assert "saveToDraft: true" in send.call_args.kwargs["json"]["query"]


def test_ambiguous_create_does_not_retry(monkeypatch):
    send = Mock(side_effect=requests.Timeout)
    monkeypatch.setattr(buffer.requests, "post", send)
    with pytest.raises(requests.Timeout):
        buffer.create_image_post("channel", "Sample headline", "2026-12-12T18:00:00Z", "img")
    send.assert_called_once()


def test_durable_reservation_precedes_api_and_survives_failure(tmp_path, monkeypatch):
    now = datetime.now(timezone.utc)
    item = sample_article(now)
    path = tmp_path / "state.json"
    monkeypatch.setattr(tech.config, "STATE_PATH", path)
    for key, value in {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake",
                       "BUFFER_ACCESS_TOKEN": "fake", "BUFFER_CHANNEL_ID": "fake"}.items():
        monkeypatch.setattr(tech.config, key, value)
    monkeypatch.setattr(tech, "collect_articles", Mock(return_value=([item], {"succeeded": 1, "failed": 0})))
    monkeypatch.setattr(tech, "decisions", lambda stories, *_: [(95, True, stories[0], item["title"])])
    monkeypatch.setattr(tech, "select_media", lambda *_: ({"url": "https://example.com/news.png"}, b"png", "png"))
    (tmp_path / "tech_image_permissions.json").write_text("{}", encoding="utf-8")
    monkeypatch.setattr(tech.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(tech, "checkpoint", lambda store, push: store.save())
    monkeypatch.setattr(buffer, "verify_channel", lambda **_: {"organization_id": "org", "channel_id": "channel"})
    monkeypatch.setattr(buffer, "get_scheduled_posts", lambda *_: [])
    monkeypatch.setattr(buffer, "upload_image", lambda *_: "asset")

    def create(*args):
        state = StateStore(path).load()
        assert state["tech_news"]["posts"][0]["status"] == "pending"
        raise requests.Timeout

    send = Mock(side_effect=create)
    monkeypatch.setattr(buffer, "create_image_post", send)
    tech.run()
    send.assert_not_called()
    assert not path.exists()
    with pytest.raises(requests.Timeout):
        tech.run(publish=True, push=True)
    tech.run(publish=True, push=True)
    send.assert_called_once()
    records = StateStore(path).load()["tech_news"]["posts"]
    assert tech.post_quota_used(records, records[0]["day"]) == 1
    assert tech.post_quota_used(records, "1900-01-01") == 0
    records.append({"day": records[0]["day"], "status": "rejected"})
    assert tech.post_quota_used(records, records[0]["day"]) == 1


def test_reconcile_records_publication_time(monkeypatch):
    now = datetime.now(timezone.utc)
    previous = now - timedelta(hours=1)
    entry = {"status": "scheduled", "buffer_id": "id", "scheduled_at": previous.isoformat()}
    monkeypatch.setattr(buffer, "get_post_statuses", lambda ids: {"id": {"status": "sent", "sentAt": now.isoformat()}})
    assert not tech.reconcile([entry], now)
    assert entry["status"] == "published"
    assert entry["published_at"] == now.isoformat()


def test_media_reuses_exact_product_lookup_and_falls_back_to_card(monkeypatch):
    title = "Apple introduces iPhone 19 for customers in the United States"
    story = {"articles": [{**sample_article(datetime.now(timezone.utc)), "title": title}]}
    asset = {"url": "https://upload.wikimedia.org/example.jpg", "rights": "CC0"}
    lookup = Mock(return_value=asset)
    monkeypatch.setattr(tech_media, "commons_product", lookup)
    monkeypatch.setattr(tech_media, "download_image", lambda *_: (image_bytes(), "png"))
    cache = {}
    for _ in range(2):
        assert tech_media.select_media(story, title, {}, cache)[0]["rights"] == "CC0"
    lookup.assert_called_once_with("iPhone 19")
    attribution, content, extension = tech_media.select_media(
        story, title.replace("introduces", "recalls"), {}, cache,
    )
    assert attribution["kind"] == "headline_card"
    assert extension == tech_media.validate_image(content) == "png"


def test_draft_dedupe_guard_uses_persisted_status(tmp_path):
    store = StateStore(tmp_path / "state.json")
    store.load()
    assert not tech.verified_draft(store)
    store.data["draft_verification"] = {"status": "pending"}
    with pytest.raises(RuntimeError):
        tech.verified_draft(store)
    store.data["draft_verification"] = {"status": "draft", "buffer_id": "id"}
    store.save()
    reloaded = StateStore(store.path)
    reloaded.load()
    assert tech.verified_draft(reloaded)
