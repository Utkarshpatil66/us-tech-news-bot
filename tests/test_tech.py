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
    sample = Image.new("RGB", (1200, 675), "blue")
    sample.paste("white", (0, 0, 600, 675))
    sample.save(image, "PNG")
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
    rumor = tech.candidates([sample_article(now, "https://openai.com/news/rumor")], [], now)[0]
    missing = tech.candidates([sample_article(now, "https://openai.com/news/missing")], [], now)[0]
    good = {"id": story["cluster_id"], "points": {"material": 23, "interest": 20, "novelty": 12, "relevance": 13, "urgency": 7, "credibility": 4},
            "category": "AI",
            "eligible": True, "reason": None, "breaking": False,
            "headline": "OpenAI releases a new reasoning model for scientific workflows",
            "evidence": "releases a new reasoning model"}
    rejected = dict(good, id=rumor["cluster_id"], eligible=False, reason="unverified",
                    points=tech.SCORE_LIMITS)
    response = [good, rejected]
    send = Mock(return_value=json.dumps(response))
    monkeypatch.setattr(tech.ai, "_chat", send)
    evaluations = {}
    result = tech.decisions([story, rumor, missing], [], 75, evaluations=evaluations, now=now)
    assert result == [(79, False, story, good["headline"])]
    assert evaluations[rumor["cluster_id"]]["score"] == 100
    assert evaluations[rumor["cluster_id"]]["reason"] == "Unconfirmed or insufficient evidence"
    assert evaluations[missing["cluster_id"]]["reason"] == "Missing Gemini evaluation"
    send.assert_called_once()
    assert send.call_args.kwargs["single_request"] is True
    send.return_value = json.dumps([dict(good, headline="OpenAI releases a model with twice the memory for developers",
                                        evidence="invented model is available now")])
    evaluations = {}
    assert tech.decisions([story], [], 60, evaluations=evaluations, now=now) == []
    assert evaluations[story["cluster_id"]]["reason"] == "Supporting quote absent from source evidence"
    send.return_value = json.dumps([dict(good, headline="OpenAI reportedly releases a new reasoning model for scientific workflows")])
    assert tech.decisions([story], [], 60, evaluations=evaluations, now=now) == []
    assert "explicitly unconfirmed" in evaluations[story["cluster_id"]]["reason"]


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
    monkeypatch.setattr(tech_media, "page_images", lambda *_: [(url, "", "metadata", "")])
    standing = tech_media.approved_media([item], {})
    assert standing[0]["rights"] == "Account owner reuse authorization"
    assert standing[0]["permission_url"] == item["canonical_url"]
    rights = {item["canonical_url"]: {"image_url": url, "rights": "permission",
                                     "permission_url": "https://example.com/license", "credit": "Owner"}}
    assert tech_media.approved_media([item], rights)[0]["credit"] == "Owner"


def test_material_ranking_breaks_ties_before_breaking_and_blocks_party_apology(monkeypatch):
    now = datetime.now(timezone.utc)
    fixtures = [
        ("OpenAI confirms annual revenue grew after launching enterprise subscriptions", "Technology business",
         {"material": 24, "interest": 17, "novelty": 10, "relevance": 12, "urgency": 6, "credibility": 5}, False),
        ("Chip company opens a new research facility in Arizona", "US infrastructure",
         {"material": 18, "interest": 20, "novelty": 10, "relevance": 12, "urgency": 9, "credibility": 5}, True),
        ("Brooklyn arts center apologizes for hosting a Palantir holiday party", "Technology business",
         dict(tech.SCORE_LIMITS), True),
    ]
    stories, rows = [], []
    for index, (title, category, points, breaking) in enumerate(fixtures):
        item = {**sample_article(now, f"https://example.com/article-{index}"), "title": title, "summary": title}
        story = tech.candidates([item], [], now)[0]
        stories.append(story)
        rows.append(dict(id=story["cluster_id"], eligible=True, reason=None, headline=title,
                         evidence=title, category=category, points=points, breaking=breaking))
    monkeypatch.setattr(tech.ai, "_chat", Mock(return_value=json.dumps(rows)))
    evaluations = {}
    ranked = tech.decisions(stories, [], 60, evaluations=evaluations, now=now)
    assert [(score, story["cluster_id"]) for score, _, story, _ in ranked] == [
        (74, stories[0]["cluster_id"]), (74, stories[1]["cluster_id"])
    ]
    assert evaluations[stories[2]["cluster_id"]]["reason"] == "No material development or consequence"


def test_editorial_pacing_and_breaking_reservation(monkeypatch):
    monkeypatch.setattr(tech.config, "BOT_TIMEZONE", timezone.utc)
    now = datetime(2026, 12, 13, 14, tzinfo=timezone.utc)
    for hours, score in [(1, 85), (2, 75), (4, 65), (6, 60)]:
        published = {"day": "2026-12-13", "status": "published",
                     "published_at": (now - timedelta(hours=hours)).isoformat()}
        assert tech.editorial_threshold([published], now, 60, 5) == score
    assert tech.editorial_threshold([published] * 4, now, 60, 5) == 90
    assert tech.editorial_threshold([published] * 4, now.replace(hour=20), 60, 5) == 60


def test_thin_rss_gets_original_evidence_before_scoring(monkeypatch):
    now = datetime.now(timezone.utc)
    item = sample_article(now)
    story = tech.candidates([item], [], now)[0]
    quote = "The model uses experimental data"
    fetch = Mock(return_value=(item["title"], quote + " to estimate molecular properties."))
    monkeypatch.setattr(article, "editorial_excerpt", fetch)
    evidence = tech.enrich_editorial_evidence([story])
    model = Mock(return_value=json.dumps([dict(
        id=story["cluster_id"], eligible=True, reason=None, category="AI", points=tech.SCORE_LIMITS,
        headline=item["title"], evidence=quote, breaking=False
    )]))
    monkeypatch.setattr(tech.ai, "_chat", model)
    assert tech.decisions([story], [], 60, evidence=evidence)[0][0] == 100
    fetch.assert_called_once_with(item["canonical_url"], item["title"])
    model.assert_called_once()


def test_cached_editorial_verdict_reused_at_lower_threshold_and_batch_cap(monkeypatch):
    now = datetime(2026, 12, 14, 6, tzinfo=timezone.utc)
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    story = tech.candidates([sample_article(now - timedelta(hours=18))], [], now, max_age=24)[0]
    item = sample_article(now, "https://openai.com/news/new-story")
    item["title"] = "NVIDIA opens a new semiconductor research facility in Arizona"
    new = tech.candidates([item], [], now)[0]
    day = "2026-12-13"
    desk = {"ai_usage": {day: 9}}
    decision = (67, False, story, story["representative_title"])
    editor = Mock(return_value=[decision])
    monkeypatch.setattr(tech, "decisions", editor)
    save = Mock()
    assert tech.review([story], [], desk, now, day, 10, 75, publish=True, save=save) == []
    assert tech.review([new, story], [], desk, now, day, 10, 65, publish=True, save=save) == [decision]
    assert desk["ai_usage"] == {day: 10}
    editor.assert_called_once()


def test_cache_survives_runs_and_rechecks_material_update(monkeypatch):
    now = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)
    day = "2026-12-14"
    first = sample_article(now)
    second = {**sample_article(now, "https://example.com/other"),
              "title":"NASA launches a new instrument to monitor space weather"}
    stories = tech.candidates([first, second], [], now)
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    editor = Mock(side_effect=lambda batch, *_args, **_kwargs:
                  [(80, False, story, story["representative_title"]) for story in batch[:1]])
    monkeypatch.setattr(tech, "decisions", editor)
    desk = {"ai_usage": {}}
    tech.review(stories, [], desk, now, day, 10, 60, publish=True, save=lambda: None)
    assert len(editor.call_args.args[0]) == 2
    desk = json.loads(json.dumps(desk))
    cache = desk["editorial_cache"][stories[0]["editorial_cache_key"]]
    later = now + timedelta(hours=3)
    cache.update(image_pipeline=tech.IMAGE_PIPELINE_VERSION, image_retry_after=(later+timedelta(hours=1)).isoformat())
    duplicate = dict(first, published_at=later)
    current = tech.candidates([duplicate, second], [], later, max_age=24)
    tech.review(current, [], desk, later, day, 10, 60, publish=True, save=lambda: None)
    assert editor.call_count == 1
    updated = dict(first, published_at=later, summary=first["summary"] + " Now supports 40 additional workflows.")
    tech.review(tech.candidates([updated, second], [], later), [], desk, later, day, 10, 60,
                publish=True, save=lambda: None)
    assert editor.call_count == 2 and len(editor.call_args.args[0]) == 1


def test_provider_rate_limit_persists_without_another_call(monkeypatch):
    now = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)
    story = tech.candidates([sample_article(now)], [], now)[0]
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    editor = Mock(side_effect=tech.ai.GeminiRateLimited("429"))
    monkeypatch.setattr(tech, "decisions", editor)
    desk = {"ai_usage": {}}
    assert tech.review([story], [], desk, now, "2026-12-14", 10, 60, publish=True, save=lambda: None) == []
    tech.review([story], [], desk, now+timedelta(hours=4), "2026-12-14", 10, 60,
                publish=True, save=lambda: None)
    editor.assert_called_once()


def test_editorial_http_failure_reports_status_without_response_body(monkeypatch, caplog):
    now = datetime(2026, 12, 14, 18, tzinfo=timezone.utc)
    story = tech.candidates([sample_article(now)], [], now)[0]
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    response = requests.Response()
    response.status_code = 503
    monkeypatch.setattr(tech, "decisions", Mock(side_effect=requests.HTTPError("private payload", response=response)))
    outcome = Mock()
    monkeypatch.setattr(tech.telemetry, "outcome", outcome)
    assert tech.review([story], [], {"ai_usage": {}}, now, "2026-12-14", 10, 60,
                       publish=True, save=lambda: None) == []
    assert outcome.call_args.args == ("Gemini temporarily unavailable (503); fresh reviews deferred",)
    assert "503" in caplog.text and "private payload" not in caplog.text


def test_starved_desk_can_review_earlier_but_reserves_two_batches(monkeypatch):
    now = datetime(2026, 12, 14, 13, 39, tzinfo=timezone.utc)
    story = tech.candidates([sample_article(now - timedelta(hours=3))], [], now)[0]
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    editor = Mock(return_value=[])
    monkeypatch.setattr(tech, "decisions", editor)
    day = "2026-12-14"
    desk = {"ai_usage": {day: 3}, "last_editorial_at":(now-timedelta(minutes=30)).isoformat()}
    tech.review([story], [], desk, now, day, 10, 60, publish=True, save=lambda: None)
    assert desk["ai_usage"][day] == 4
    desk = {"ai_usage": {day: 8}}
    tech.review([story], [], desk, now, day, 10, 60, publish=True, save=lambda: None)
    editor.assert_called_once()


def test_evidence_match_tolerates_formatting_without_permitting_new_claims():
    evidence = [{"title":"NASA Announces New Artemis Mission Dates for Research Crews",
                 "excerpt":"The mission will carry three research instruments."}]
    assert tech.supported_headline(evidence[0]["title"], None, evidence)
    assert tech.supported_headline("Artemis carries research instruments", "the mission will carry three", evidence)
    assert not tech.supported_headline("NASA announces new dates for a crewed mission to Mars", "", evidence)


def test_dec14_outages_use_official_scope_and_fast_lane_without_duplicates(monkeypatch):
    now = datetime(2026, 12, 14, 13, 30, tzinfo=timezone.utc)
    azure = {**sample_article(now, "https://azure.status.microsoft/en-us/status/history/#YG6T-SK8"),
             "title":"Mitigated: Azure Storage outage affected multiple Azure regions",
             "summary":"Storage resources were unavailable across multiple Azure regions."}
    redundant = {**azure, "canonical_url":"https://example.com/azure", "source":"Reuters", "tier":3,
                 "title":"Microsoft confirms Azure outage disrupted services across multiple regions"}
    meta = {**sample_article(now, "https://example.com/meta"), "source":"Reuters", "tier":3,
            "title":"Instagram, Facebook and WhatsApp recover after an outage",
            "summary":"Downdetector collected reports from thousands of users."}
    routine = sample_article(now)
    stories = tech.candidates([routine, meta, redundant, azure], [], now)
    first, second = stories
    assert first["breaking_priority"] and first["incident_resolved"]
    assert len(first["articles"]) == 2 and not second["breaking_priority"]
    assert tech.candidates([azure, redundant], [{"incident_key":first["incident_key"]}], now) == []
    assert tech.breaking_news.incident(meta)["provider"] == "meta"
    official = {**meta, "canonical_url":"https://metastatus.com/whatsapp-business-api", "tier":1,
                "title":"Resolved: WhatsApp Business Platform outage affecting thousands of customers",
                "summary":"WhatsApp Business Platform resolved a major outage."}
    assert tech.candidates([official], [], now)[0]["breaking_priority"]
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    editor = Mock(return_value=[])
    monkeypatch.setattr(tech, "decisions", editor)
    day = "2026-12-14"
    desk = {"ai_usage":{day:9}, "last_editorial_at":(now-timedelta(minutes=1)).isoformat()}
    tech.review(stories, [], desk, now, day, 10, 60, publish=True, save=lambda: None)
    assert desk["ai_usage"][day] == 10 and len(editor.call_args.args[0]) == 2
    tech.review(stories, [], desk, now+timedelta(minutes=12), day, 10, 60, publish=True, save=lambda: None)
    editor.assert_called_once()


def test_resolved_azure_cannot_publish_ongoing_copy(monkeypatch):
    now = datetime(2026, 12, 14, 14, tzinfo=timezone.utc)
    item = {**sample_article(now, "https://azure.status.microsoft/en-us/status/history/#YG6T-SK8"),
            "title":"Mitigated: Azure Storage outage affected multiple Azure regions",
            "summary":"Storage resources were unavailable across multiple Azure regions."}
    [story] = tech.candidates([item], [], now)
    reply = [dict(id=story["cluster_id"], eligible=True, reason=None, category="Technology",
                  points=tech.SCORE_LIMITS, breaking=True,
                  headline="Azure outage disrupts storage services across multiple regions",
                  evidence="Storage resources were unavailable across multiple Azure regions")]
    monkeypatch.setattr(tech.ai, "_chat", Mock(return_value=json.dumps(reply)))
    evals = {}
    assert tech.decisions([story], [], 60, evaluations=evals) == []
    assert evals[story["cluster_id"]]["reason"] == "Headline describes a resolved incident as ongoing"


def test_dec14_azure_history_uses_reported_mitigation_time():
    html = b"""<button class="incident-history-header">
      <div class="incident-history-title">Mitigated - Azure Storage experiencing issues across multiple regions</div>
      <div>Tracking ID: YG6T-SK8</div></button>
      <h4>What happened</h4><p>Between 17:20 UTC on 13 December and 04:30 UTC on 14 December 2026,
      Azure Storage resources were unavailable across multiple regions.</p>"""
    [row] = tech.breaking_news.azure_history_entries(html)
    assert row["id"] == "YG6T-SK8"
    assert row["published"] == "2026-12-14T04:30:00+00:00"
    story = {"incident_confirmed":True, "incident_resolved":True,
             "representative_article":{"canonical_url":row["link"], "title":row["title"]}}
    assert tech.breaking_news.verified_resolution_headline(story) == (
        "Microsoft mitigates Azure Storage outage affecting multiple regions"
    )


def test_breaking_threshold_keeps_materiality_and_freshness(monkeypatch):
    now = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
    item = {**sample_article(now, "https://azure.status.microsoft/history/#azure"),
            "title":"Mitigated - Azure Storage outage affected multiple regions",
            "summary":"Storage resources were unavailable across multiple regions."}
    [story] = tech.candidates([item], [], now)
    assert tech.story_threshold(story, 85) == 70 < 82
    reply = dict(id=story["cluster_id"], eligible=True, reason=None, category="Technology",
                 points={**tech.SCORE_LIMITS, "material":25, "interest":19, "urgency":3},
                 breaking=True, headline="Microsoft mitigates Azure Storage outage affecting multiple regions",
                 evidence="Storage resources were unavailable across multiple regions")
    monkeypatch.setattr(tech.ai, "_chat", Mock(return_value=json.dumps([reply])))
    assert tech.decisions([story], [], 85, now=now)[0][0] == 82
    minor = dict(item, title="Mitigated - Azure Storage outage affected one region",
                 summary="One customer reported unavailable storage resources.")
    assert tech.story_threshold(tech.candidates([minor], [], now)[0], 85) == 85
    assert tech.candidates([item], [], now+timedelta(hours=7), max_age=24) == []
    routine = tech.candidates([sample_article(now)], [], now)[0]
    assert tech.editorial_order((82, True, story, ""), {}) > tech.editorial_order((90, False, routine, ""), {})


def test_attributed_meta_can_use_narrower_copy_without_unsupported_numbers(monkeypatch):
    now = datetime(2026, 12, 14, 10, tzinfo=timezone.utc)
    item = {**sample_article(now, "https://example.com/reuters"), "tier":3, "source":"Reuters",
            "title":"Instagram, Facebook and WhatsApp recover after outage hits thousands",
            "summary":"Meta's status page showed it had resolved disruptions to its WhatsApp Business Platform. "
                      "Downdetector counted 50,000 consumer reports."}
    [story] = tech.candidates([item], [], now)
    quote = "resolved disruptions to its WhatsApp Business Platform"
    narrow = story["representative_title"]
    reply = [dict(id=story["cluster_id"], eligible=True, reason=None, category="Technology",
                  points=tech.SCORE_LIMITS, breaking=False,
                  headline="Meta says WhatsApp Business outage affected 50,000 customers worldwide",
                  evidence=quote, fallback_headline=narrow, fallback_evidence=quote)]
    editor = Mock(return_value=json.dumps(reply))
    monkeypatch.setattr(tech.ai, "_chat", editor)
    assert not tech.supported_headline(reply[0]["headline"], quote, tech.editorial_evidence(story))
    assert tech.decisions([story], [], 85)[0][3] == narrow
    editor.assert_called_once()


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
    monkeypatch.setattr(tech.article, "editorial_excerpt", lambda *_: None)
    item = sample_article(now)
    path = tmp_path / "state.json"
    monkeypatch.setattr(tech.config, "STATE_PATH", path)
    for key, value in {"AI_PROVIDER": "gemini", "GEMINI_API_KEY": "fake",
                       "BUFFER_ACCESS_TOKEN": "fake", "BUFFER_CHANNEL_ID": "fake"}.items():
        monkeypatch.setattr(tech.config, key, value)
    monkeypatch.setattr(tech, "collect_articles", Mock(return_value=([item], {"succeeded": 1, "failed": 0})))
    monkeypatch.setattr(tech, "decisions", lambda stories, *_, **kwargs: [(95, True, stories[0], item["title"])])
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
        assert args[1] == f"🚨 {item['title']}"
        assert state["tech_news"]["posts"][0]["headline"] == args[1]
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


def test_format_published_headline():
    assert tech.format_published_headline(" 🚨️🚨  A complete headline ") == "🚨 A complete headline"
    assert tech.format_published_headline("a" * 277) == "🚨 " + "a" * 277
    assert tech.format_published_headline("a" * 278) is None
    assert tech.format_published_headline("界" * 139) is None
    assert tech.format_published_headline("🚨 🚨") is None


def test_reconcile_records_publication_time(monkeypatch):
    now = datetime.now(timezone.utc)
    previous = now - timedelta(hours=1)
    entry = {"status": "scheduled", "buffer_id": "id", "scheduled_at": previous.isoformat()}
    monkeypatch.setattr(buffer, "get_post_statuses", lambda ids: {"id": {"status": "sent", "sentAt": now.isoformat()}})
    assert not tech.reconcile([entry], now)
    assert entry["status"] == "published"
    assert entry["published_at"] == now.isoformat()


def test_media_reuses_exact_product_lookup_and_skips_without_a_match(monkeypatch):
    title = "Apple introduces iPhone 19 for customers in the United States"
    story = {"articles": [{**sample_article(datetime.now(timezone.utc)), "title": title}]}
    asset = {"url": "https://upload.wikimedia.org/example.jpg", "rights": "CC0", "kind": "commons"}
    lookup = Mock(side_effect=lambda name, **kwargs: [] if kwargs else [asset])
    monkeypatch.setattr(tech_media, "page_images", lambda *_: [])
    monkeypatch.setattr(tech_media, "openverse_lookup", lambda *_: [])
    monkeypatch.setattr(tech_media, "commons_lookup", lookup)
    monkeypatch.setattr(tech_media, "download_image", lambda *_: (image_bytes(), "png"))
    cache = {}
    for _ in range(2):
        assert tech_media.select_media(story, title, {}, cache)[0]["rights"] == "CC0"
    assert sum(call.args == ("iPhone 19",) for call in lookup.call_args_list) == 1
    assert tech_media.select_media(story, title.replace("introduces", "recalls"), {}, cache) is None


@pytest.mark.parametrize("headline,host,authorization,expected", [
    ("OpenAI introduces GPT-6.3 Astra with native audio and video understanding", "openai.com", "page", "announcement"),
    ("Apple introduces iPhone 17 Pro with redesigned camera hardware", "techcrunch.com", "page", "article"),
    ("NVIDIA unveils GeForce RTX 5090 as its flagship graphics card", "nvidia.com", "asset:GeForce RTX 5090", "authorized_asset"),
    ("Anthropic launches Claude Opus 4.5 for complex agent workflows", "anthropic.com", "logo:Anthropic", "logo"),
    ("Tesla unveils Model 3 Standard for buyers in the United States", "tesla.com", "search", "openverse"),
])
def test_story_image_priority(headline, host, authorization, expected, monkeypatch):
    page = f"https://{host}/news/story"
    url = f"https://cdn.example/{headline.replace(' ', '-')}.jpg"
    rights = {"rights": "Test authorization", "permission_url": "https://example.com/rights", "credit": "Creator"}
    story = {"articles": [{"title": headline, "canonical_url": page, "link": page}]}
    policy = {page if authorization == "page" else authorization: rights} if authorization != "search" else {}
    if authorization.startswith(("asset:", "logo:")):
        policy[authorization]["image_url"] = url
    monkeypatch.setattr(tech_media, "page_images", lambda *_: [
        ("https://cdn.example/advertisement.jpg", "", "metadata", ""),
        (url, headline, "structured", "Creator"),
    ] if authorization == "page" else [])
    monkeypatch.setattr(tech_media, "download_image", lambda *_: (image_bytes(), "png"))
    monkeypatch.setattr(tech_media, "commons_lookup", lambda *_, **kwargs: [])
    monkeypatch.setattr(tech_media, "openverse_lookup", lambda *_: [
        {"url": url, "kind": "openverse", **rights},
    ])
    selected = tech_media.select_media(story, headline, policy, {})
    assert selected[0]["kind"] == expected
    assert selected[0]["url"] == url


def test_page_parser_extracts_multiple_sources_without_inlining_site_art():
    parser = tech_media.PageImages()
    parser.feed("""
      <meta content='/og.jpg' property='og:image'>
      <meta name='twitter:image' content='/twitter.jpg'>
      <nav><img src='/branding.png'></nav>
      <script type='application/ld+json'>{"@graph":[
      {"@type":"NewsArticle","image":{"url":"/hero.jpg","caption":"iPhone 17 Pro"}},
      {"@type":"Organization","image":"/logo.png"}]}</script>
      <article><figure><img data-src='/product.jpg' alt='iPhone 17 Pro'>
      <figcaption><strong>Image Credits:</strong> Photo by A</figcaption></figure></article>
    """)
    assert parser.images == [("/og.jpg", "", "metadata"), ("/twitter.jpg", "", "metadata")]
    assert parser.structured == [("/hero.jpg", "iPhone 17 Pro", "structured")]
    assert parser.inline == [("/product.jpg", "iPhone 17 Pro", "inline")]
    assert parser.credits == {"/product.jpg": "Photo by A"}


def test_image_fallback_skips_watermarked_preview_and_preserves_credit(monkeypatch):
    now = datetime.now(timezone.utc)
    first = sample_article(now, "https://publisher.example/story")
    second = sample_article(now, "https://other.example/story")
    preview = "https://cdn.example/shutterstock-preview.jpg"
    photo = "https://cdn.example/news-photo.webp"
    monkeypatch.setattr(tech_media, "page_images", lambda url, _: [
        (preview if url == first["link"] else photo, "", "metadata", "")
    ])
    converted = BytesIO()
    with Image.open(BytesIO(image_bytes())) as sample:
        sample.save(converted, "WEBP")
    fetch = Mock(return_value=(converted.getvalue(), "webp"))
    monkeypatch.setattr(tech_media, "download_image", fetch)
    monkeypatch.setattr(tech_media, "image_metadata", lambda _: {"credit":"Photo by A", "copyright":"", "caption":""})
    asset, content, extension = tech_media.approved_media([first, second], {})
    assert asset["url"] == photo and asset["credit"] == "Photo by A"
    assert extension == "jpg" and tech_media.validate_image(content) == "jpg"
    fetch.assert_called_once_with(photo, None)
    fetch.reset_mock()
    assert tech_media.approved_media([second], {second["link"]: {
        "rights":"CC BY", "permission_url":second["link"], "credit":"Photo by A", "public_credit_required":True
    }}) is None
    fetch.assert_not_called()


def test_does_not_substitute_competitor_logo_or_previous_trim(monkeypatch):
    headline = "OpenAI unveils GPT-6.3 Astra to keep pace with Anthropic"
    story = {"articles": [{**sample_article(datetime.now(timezone.utc)), "title": headline}]}
    permissions = {"logo:Anthropic": {"image_url": "https://cdn.example/logo.png", "credit": "",
                                     "rights": "Test", "permission_url": "https://example.com/terms"}}
    monkeypatch.setattr(tech_media, "page_images", lambda *_: [])
    monkeypatch.setattr(tech_media, "download_image", Mock(return_value=(image_bytes(), "png")))
    monkeypatch.setattr(tech_media, "openverse_lookup", lambda *_: [])
    monkeypatch.setattr(tech_media, "commons_lookup", lambda *_, **kwargs: [])
    assert tech_media.select_media(story, headline, permissions, {}) is None
    tech_media.download_image.assert_not_called()
    assert tech_media.models("Tesla Model 3 Standard") != tech_media.models("Tesla Model 3 Standard Range Plus")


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
