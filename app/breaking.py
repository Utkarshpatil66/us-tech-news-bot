"""Local confirmation and impact checks for the breaking-news shortlist."""
from datetime import datetime, timezone
import re
from urllib.parse import urlsplit

from app.normalize import strip_html

AZURE_HISTORY = "https://azure.status.microsoft/en-us/status/history/"
PROVIDERS = {
    "azure": r"\bazure\b",
    "meta": r"\b(?:instagram|facebook|whatsapp|meta platforms)\b",
    "aws": r"\b(?:aws|amazon web services)\b",
    "google-cloud": r"\b(?:google cloud|gcp)\b",
    "cloudflare": r"\bcloudflare\b",
    "openai": r"\b(?:openai|chatgpt|codex)\b",
    "anthropic": r"\b(?:anthropic|claude)\b",
}
STATUS_HOSTS = {
    "azure.status.microsoft":"azure", "metastatus.com":"meta",
    "status.aws.amazon.com":"aws", "health.aws.amazon.com":"aws",
    "status.cloud.google.com":"google-cloud", "www.cloudflarestatus.com":"cloudflare",
    "status.openai.com":"openai", "status.claude.com":"anthropic",
}
DISRUPTION = re.compile(r"\b(?:outages?|disrupt\w*|unavailable|downtime|service interruption|increased error rates)\b", re.I)
IMPACT = re.compile(
    r"\b(?:multiple (?:azure |cloud )?regions|worldwide|widespread|critical infrastructure|"
    r"flight cancellations?|cancel(?:led|ed) .{0,40}flights|thousands of (?:users|customers)|"
    r"\d[\d,]{3,} (?:users|customers))\b", re.I)
CONFIRMED = re.compile(r"\b(?:confirms?|confirmed|acknowledges?|acknowledged|said in (?:a|an|its) (?:statement|status update)|status page (?:said|showed))\b", re.I)
UNVERIFIED = re.compile(r"\b(?:downdetector|user reports?|reports? from users|rumou?rs?|may be down)\b", re.I)
META_STATEMENT = re.compile(
    r"\bMeta(?:'s|’s)?(?:\s+(?:status page|spokesperson))?\s+(?:said|confirms?|confirmed|acknowledged|showed)\b",
    re.I
)
RESOLVED = re.compile(r"\b(?:resolved|mitigated|restored|outage ends|fixed)\b", re.I)
ONGOING_COPY = re.compile(r"\b(?:ongoing|currently|still down|(?:is|are|remain\w*) (?:down|unavailable|experiencing)|outage (?:hits|disrupts))\b", re.I)
MAJOR = re.compile(r"\b(?:launch\w*|releas\w*|acquir\w*|award\w*|sign\w*|breach|attack|invest\w*)\b", re.I)
SCALE = re.compile(r"\b(?:billion|million affected|critical infrastructure|frontier model|flagship model|executive order|national emergency|government-wide)\b", re.I)


def azure_history_entries(html: bytes) -> list[dict]:
    entries = []
    sections = re.split(r'<button\b[^>]*incident-history-header[^>]*>', html.decode("utf-8", "replace"))
    for section in sections[1:13]:
        title = re.search(r'incident-history-title[^>]*>(.*?)</div>', section, re.S)
        tracking = re.search(r'Tracking ID:\s*([A-Z0-9-]+)', section)
        body = re.search(r'<h4>What happened\??</h4>\s*<p>(.*?)</p>', section, re.S | re.I)
        if not (title and tracking and body):
            continue
        excerpt = strip_html(body[1])
        dates = re.findall(r"(\d\d:\d\d)\s*UTC on (\d{1,2} [A-Za-z]+ \d{4})", excerpt)
        stamps = []
        for time, date in dates:
            try:
                stamps.append(datetime.strptime(f"{date} {time}", "%d %B %Y %H:%M").replace(tzinfo=timezone.utc))
            except ValueError:
                continue
        if stamps:
            entries.append({"title":strip_html(title[1]).strip(), "summary":excerpt,
                            "link":AZURE_HISTORY+"#incident-history-collapse-"+tracking[1],
                            "published":max(stamps).isoformat(), "id":tracking[1]})
    return entries


def incident(article: dict) -> dict | None:
    text = article["title"] + " " + article.get("summary", "")
    host = urlsplit(article["canonical_url"]).hostname
    official = STATUS_HOSTS.get(host)
    providers = [name for name, pattern in PROVIDERS.items() if re.search(pattern, article["title"], re.I)]
    if not DISRUPTION.search(text) or not (official or providers):
        return None
    # Multi-provider reports form one group only if an official source identifies the incident.
    provider = official or (providers[0] if len(providers) == 1 else None)
    if not provider:
        return None
    confirmed = bool(official or (CONFIRMED.search(text) and not UNVERIFIED.search(text)))
    attribution = False
    if provider == "meta" and not official:
        # Accept a credible report of a first-party statement for its stated scope.
        # Crowd counts and broader product lists never establish first-party impact.
        claims = [line for line in re.split(r"(?<=[.!?])\s+", article.get("summary", ""))
                  if META_STATEMENT.search(line) and DISRUPTION.search(line) and not UNVERIFIED.search(line)]
        claim = next(iter(claims), "")
        if not claim:
            confirmed = False
        else:
            product = re.search(r"\b(?:WhatsApp Business Platform|WhatsApp Business API|(?:Facebook )?Ads Manager|Marketing API)\b", claim, re.I)
            named = [name for name in ("Instagram","Facebook","WhatsApp") if re.search(rf"\b{name}\b", claim, re.I)]
            scope = product[0] if product else ", ".join(named)
            confirmed = bool(scope)
            if confirmed:
                attribution = True
                resolved = bool(RESOLVED.search(claim))
                title = (f"Meta says it resolved service disruptions affecting {scope}" if resolved
                         else f"Meta confirms service disruptions are affecting {scope}")
                article = {**article, "title":title, "summary":claim}
                text = title + " " + claim
    if provider == "azure":
        service = re.search(r"\bazure\s+(storage|dns)\b", article["title"], re.I)
        if service:
            provider += "-" + service[1].lower()
    stamp = article["published_at"]
    return {"key":f"{provider}:{stamp.date().isoformat()}", "provider":provider, "confirmed":confirmed,
            "resolved":bool(RESOLVED.search(article["title"])), "major":bool(IMPACT.search(text)),
            "evidence_article":article, "attribution_required":attribution}


def major_development(members: list[dict]) -> bool:
    credible = any(item["tier"] == 1 for item in members) or len({item["source"] for item in members}) >= 2
    return credible and any(MAJOR.search(item["title"]) and SCALE.search(item["title"]+" "+item.get("summary", ""))
                            for item in members)


def verified_resolution_headline(story: dict) -> str | None:
    primary = story["representative_article"]
    if not (story.get("incident_confirmed") and story.get("incident_resolved")
            and urlsplit(primary["canonical_url"]).hostname == "azure.status.microsoft"):
        return None
    match = re.fullmatch(
        r"Mitigated\s*[-:]\s*(Azure (?:Storage|DNS|Virtual Machines|SQL Database)) experiencing issues across multiple regions",
        primary["title"], re.I
    )
    if match:
        return f"Microsoft mitigates {match[1]} outage affecting multiple regions"
    return None


def group_incidents(clusters: list[dict]) -> list[dict]:
    groups = {}
    remaining = []
    for cluster in clusters:
        matches = [(info["evidence_article"], info) for item in cluster["articles"] if (info := incident(item))]
        keys = {info["key"] for _, info in matches}
        if len(keys) != 1:
            remaining.append(cluster)
            continue
        groups.setdefault(keys.pop(), []).append((cluster, matches))
    for key in list(groups):
        if not key.startswith("azure:"):
            continue
        day = key.split(":", 1)[1]
        major = [other for other, rows in groups.items()
                 if other.startswith("azure-") and other.endswith(":"+day)
                 and any(info["confirmed"] and info["major"] for _, matches in rows for _, info in matches)]
        if len(major) == 1:
            groups[major[0]].extend(groups.pop(key))
    for key, group in groups.items():
        matches = [row for _, rows in group for row in rows]
        confirmed = [(item, info) for item, info in matches if info["confirmed"]]
        primary, info = max(confirmed or matches, key=lambda row: (
            urlsplit(row[0]["canonical_url"]).hostname in STATUS_HOSTS, row[1]["major"], row[0]["published_at"]
        ))
        # Exclude unsupported reports from the actual evidence and image pool.
        articles = [item for item, _ in confirmed] if confirmed else [item for item, _ in matches]
        base = group[0][0]
        base.update(articles=articles, representative_article=primary, representative_title=primary["title"],
                    first_detected=min(a["published_at"] for a in articles),
                    latest_activity=max(a["published_at"] for a in articles),
                    source_count=len({a["source"] for a in articles}),
                    incident_key=key, incident_confirmed=bool(confirmed), incident_resolved=info["resolved"],
                    incident_status_at=primary["published_at"],
                    incident_attribution_required=info["attribution_required"],
                    breaking_priority=any(candidate["major"] for _, candidate in confirmed))
        remaining.append(base)
    return remaining
