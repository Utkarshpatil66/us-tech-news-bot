"""Image discovery for the tech desk. Returns only validated existing images."""
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import BytesIO
import json
import re
from time import monotonic
from urllib.parse import unquote, urljoin, urlsplit

from PIL import Image, ImageOps, ImageStat, IptcImagePlugin
import requests

from app import article
from app.normalize import strip_html
from app.tech_feeds import OFFICIAL

USER_AGENT = "us-tech-news-bot/1.0 (https://github.com/Utkarshpatil66/us-tech-news-bot)"
IMAGE_PIPELINE_VERSION = 2
PRODUCT = re.compile(
    r"\b(?:GPT[- ]\d+(?:\.\d+)?(?: (?:Astra|Flash|Luna|Sol|Terra))?"
    r"|Claude (?:Opus|Sonnet|Haiku) \d+(?:\.\d+)?|Gemini \d+(?:\.\d+)?(?: (?:Pro|Flash(?:[- ]Lite)?))?"
    r"|iPhone \d{1,2}(?:e| (?:Pro(?: Max)?|Plus|Air))?"
    r"|(?:GeForce )?RTX \d{4}(?: (?:Ti|Super))?|Radeon RX \d{4}(?: XT[X]?)?"
    r"|(?:Meta )?Quest [23]S?|Falcon 9(?: Block 5)?|Starship|AWS Trainium\d+"
    r"|Artemis II|(?:Tesla )?Model [3Y](?: Standard Range(?: Plus)?| Standard| Premium| Performance| Long Range)?)\b", re.I,
)
PEOPLE = (
    "Sam Altman", "Dario Amodei", "Jensen Huang", "Lisa Su", "Satya Nadella",
    "Tim Cook", "Sundar Pichai", "Demis Hassabis", "Mark Zuckerberg",
    "Elon Musk", "Aravind Srinivas", "Andy Jassy", "Gwynne Shotwell", "Jeff Bezos",
)
LOGO_FILES = {
    "OpenAI": "OpenAI logo 2025 (wordmark).svg", "ChatGPT": "ChatGPT-Logo.svg",
    "Anthropic": "Anthropic logo.svg", "Claude": "Claude AI logo.svg",
    "Google": "Google 2015 logo.svg", "Gemini": "Google Gemini logo.svg",
    "Google DeepMind": "Google DeepMind logo.svg", "NVIDIA": "Nvidia logo.svg",
    "Microsoft": "Microsoft logo (2012).svg", "Apple": "Apple logo black.svg",
    "Meta": "Meta Platforms Inc. logo.svg", "AMD": "AMD Logo.svg",
    "Intel": "Intel logo 2020.svg", "Tesla": "Tesla Motors.svg", "xAI": "XAI Logo.svg",
    "Perplexity": "Perplexity AI logo.svg", "Amazon": "Amazon logo.svg",
    "SpaceX": "SpaceX logo black.svg",
}
RELATED_BRANDS = {
    "OpenAI": {"ChatGPT"}, "ChatGPT": {"OpenAI"}, "Anthropic": {"Claude"},
    "Claude": {"Anthropic"}, "Gemini": {"Google", "Google DeepMind"},
    "Google DeepMind": {"Google", "Gemini"},
}
JUNK = re.compile(
    r"\b(?:favicon|avatar|placeholder|spacer|pixel|stock photo|stock image|watermark|advertisement|"
    r"AI generated|concept art|fan art|mockup|comparison|collage|shutterstock|istock|"
    r"alamy|stock watermark|news card|headline card|social card|default share)\b", re.I,
)
EVENT = re.compile(r"\b(launch\w*|introduc\w*|unveil\w*|releas\w*|announc\w*|testif\w*|recall\w*)\b", re.I)
RIGHTS_KEYS = ("rights", "permission_url", "credit")


def normalized(value: str) -> str:
    return re.sub(r"[^\w]+", " ", unquote(value).casefold().replace("_", " ")).strip()


def names(text: str, subject: str) -> bool:
    return f" {normalized(subject)} " in f" {normalized(text)} "


def models(text: str) -> set[str]:
    text = re.sub(r"(?<=\w)-(?=\w)", " ", unquote(text))
    return {normalized(match.group()).removeprefix("geforce ").removeprefix("meta ").removeprefix("tesla ")
            for match in PRODUCT.finditer(text)}


def subjects(story: dict, headline: str) -> dict:
    titles = [item["title"] for item in story["articles"]]
    text = f" {normalized(headline)} "
    companies = sorted(
        (name for name in LOGO_FILES
         if names(headline, name) and any(names(title, name) for title in titles)),
        key=lambda name: (text.index(f" {normalized(name)} "), -len(name)),
    )
    products = models(headline) & set().union(*(models(title) for title in titles))
    exact = [match.group() for match in PRODUCT.finditer(headline)
             if models(match.group()) & products]
    people = [name for name in PEOPLE if names(headline, name) and any(names(t, name) for t in titles)]
    primary = next(iter(exact or people or companies), "")
    event = EVENT.search(headline)
    return {"companies": companies, "products": list(dict.fromkeys(exact)), "people": people,
            "subject": primary, "event": event.group().lower() if event else ""}


def image_quality(content: bytes) -> tuple[str, int, int, float] | None:
    formats = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
    try:
        with Image.open(BytesIO(content)) as image:
            extension = formats.get(image.format)
            width, height = image.size
            if (not extension or getattr(image, "n_frames", 1) != 1
                    or min(width, height) < 200 or width * height > 25_000_000):
                return None
            image.verify()
        with Image.open(BytesIO(content)) as image:
            image.load()
            sample = image.convert("L")
            sample.thumbnail((180, 180))
            contrast = ImageStat.Stat(sample).stddev[0]
            if image.mode in {"RGBA", "LA", "P"}:
                alpha = image.convert("RGBA").getchannel("A")
                alpha.thumbnail((180, 180))
                contrast = max(contrast, ImageStat.Stat(alpha).stddev[0])
            return extension, width, height, contrast
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def validate_image(content: bytes) -> str | None:
    quality = image_quality(content)
    return quality[0] if quality and quality[0] != "webp" else None


def image_metadata(content: bytes) -> dict:
    with Image.open(BytesIO(content)) as image:
        iptc = IptcImagePlugin.getiptcinfo(image) or {}
        def value(key, field):
            text = iptc.get(key) or image.info.get(field) or ""
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
            return text.strip()[:240] if isinstance(text, str) else ""
        return {"credit": value((2, 110), "Author") or value((2, 80), "Artist"),
                "copyright": value((2, 116), "Copyright"),
                "caption": value((2, 120), "Description")}


def public_https(url: str) -> bool:
    parsed = urlsplit(url)
    return parsed.scheme == "https" and bool(parsed.hostname) and not parsed.username and not parsed.password


def download_image(url: str, image_host: str | None = None) -> tuple[bytes, str] | None:
    try:
        if not public_https(url) or (image_host and urlsplit(url).hostname != image_host):
            return None
        deadline = monotonic() + 10
        with article._get_public_url(url, timeout=5, headers={"User-Agent": USER_AGENT}, stream=True) as response:
            response.raise_for_status()
            formats = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
            mime = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            if mime not in formats or not public_https(response.url):
                return None
            if image_host and urlsplit(response.url).hostname != image_host:
                return None
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > 5_000_000 or monotonic() > deadline:
                    return None
            quality = image_quality(content)
            if quality and quality[0] == formats[mime]:
                return bytes(content), quality[0]
    except (OSError, ValueError, requests.RequestException):
        return None
    return None


def image_rights(source: str, permissions: dict) -> dict | None:
    exact = permissions.get(source)
    if exact:
        return exact
    scopes = [
        prefix for prefix, policy in permissions.items()
        if prefix.startswith("https://") and prefix.endswith("/")
        and policy.get("image_host") and source.startswith(prefix)
    ]
    return permissions[max(scopes, key=len)] if scopes else None


def reusable_rights(policy: dict) -> bool:
    return (all(key in policy for key in RIGHTS_KEYS)
            and bool(policy.get("rights")) and public_https(policy["permission_url"])
            and not policy.get("public_credit_required"))


def standing_rights(source: str) -> dict:
    return {"rights": "Account owner reuse authorization", "permission_url": source, "credit": ""}


def structured_images(node) -> list[tuple[str, str]]:
    if isinstance(node, list):
        return [image for entry in node for image in structured_images(entry)]
    if not isinstance(node, dict):
        return []
    images = structured_images(node.get("@graph", []))
    types = node.get("@type", [])
    types = [types] if isinstance(types, str) else types
    if not isinstance(types, list) or not set(str(t).split("/")[-1] for t in types) & {
        "NewsArticle", "Article", "BlogPosting", "Product",
    }:
        return images
    media = node.get("image", [])
    for item in media if isinstance(media, list) else [media]:
        if isinstance(item, str):
            images.append((item, ""))
        elif isinstance(item, dict):
            url = item.get("contentUrl") or item.get("url")
            if isinstance(url, str):
                images.append((url, str(item.get("caption") or item.get("name") or "")))
    return images


class PageImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.images = []
        self.structured = []
        self.inline = []
        self.article_depth = 0
        self.json_ld = False
        self.figure_sources = None
        self.caption = None
        self.credits = {}

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "figure":
            self.figure_sources = []
        elif tag == "figcaption" and self.figure_sources is not None:
            self.caption = []
        elif tag == "img" and self.figure_sources is not None:
            src = attrs.get("data-src") or attrs.get("src")
            if src:
                self.figure_sources.append(urlsplit(src).path)
        if tag in {"article", "main"}:
            self.article_depth += 1
        if tag == "meta" and (attrs.get("property") or attrs.get("name") or "").lower() in {
            "og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src",
        }:
            self.images.append((attrs.get("content", ""), "", "metadata"))
        elif tag == "img" and self.article_depth:
            source = attrs.get("data-src") or attrs.get("src")
            self.inline.append((source, attrs.get("alt") or "", "inline"))
            srcset = attrs.get("data-srcset") or attrs.get("srcset") or ""
            for candidate in srcset.split(",")[-3:]:
                parts = candidate.split()
                if parts:
                    self.inline.append((parts[0], attrs.get("alt") or "", "inline"))
        elif tag == "script":
            self.json_ld = attrs.get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "figcaption" and self.caption is not None:
            credit = re.match(r"\s*(?:image|photo)\s+credits?\s*:\s*(.+)", "".join(self.caption), re.I | re.S)
            if credit:
                for path in self.figure_sources or ():
                    self.credits[path] = " ".join(credit[1].split())[:240]
            self.caption = None
        elif tag == "figure":
            self.figure_sources = None
        if tag == "script":
            self.json_ld = False
        if tag in {"article", "main"}:
            self.article_depth = max(0, self.article_depth - 1)

    def handle_data(self, data):
        if self.caption is not None:
            self.caption.append(data)
        if self.json_ld:
            try:
                self.structured.extend((*image, "structured") for image in structured_images(json.loads(data)))
            except (ValueError, RecursionError):
                pass


def page_images(url: str, permissions: dict) -> list:
    if not public_https(url) or not article._allowed_by_robots(url, USER_AGENT.split("/")[0]):
        return []
    try:
        with article._get_public_url(url, timeout=5, headers={"User-Agent": USER_AGENT}, stream=True) as response:
            response.raise_for_status()
            if (not public_https(response.url) or urlsplit(response.url).hostname == "news.google.com"
                    or "html" not in response.headers.get("Content-Type", "")):
                return []
            if urlsplit(response.url).netloc != urlsplit(url).netloc and not article._allowed_by_robots(
                response.url, USER_AGENT.split("/")[0]
            ):
                return []
            deadline = monotonic() + 8
            raw = bytearray()
            for chunk in response.iter_content(65536):
                raw.extend(chunk)
                if len(raw) >= 1_500_000 or monotonic() >= deadline:
                    break
            parser = PageImages()
            parser.feed(raw.decode("utf-8", errors="replace"))
            return [(urljoin(response.url, src), label, kind, parser.credits.get(urlsplit(src).path, ""))
                    for src, label, kind in parser.images + parser.structured + parser.inline if src]
    except (OSError, ValueError, requests.RequestException):
        return []


def best_image(options: list[dict]) -> tuple[dict, bytes, str] | None:
    best = None
    best_score = None
    tried = set()
    for asset in options:
        if len(tried) >= 3:
            break
        url = asset["url"]
        if url in tried or not public_https(url):
            continue
        tried.add(url)
        downloaded = download_image(url, asset.get("image_host"))
        if not downloaded:
            continue
        content, extension = downloaded
        quality = image_quality(content)
        if not quality:
            continue
        _, width, height, contrast = quality
        try:
            metadata = image_metadata(content)
        except (OSError, ValueError, TypeError, SyntaxError):
            continue
        description = normalized(metadata["caption"] + " " + metadata["copyright"])
        if JUNK.search(description) or re.search(
            r"\b(?:generated with ai|watermarked|preview only|attribution required|cc by|creativecommons org licenses by)\b",
            description
        ):
            continue
        logo = asset["kind"] == "logo"
        if contrast < 6 or width < (700 if logo else 800) or height < (200 if logo else 450):
            continue
        if not logo and (width / height > 3 or height / width > 2):
            continue
        score = (asset.get("relevance", 0), width >= 1200 and height >= 675,
                 1 <= width / height <= 2.2, width * height)
        if best_score is None or score > best_score:
            if extension == "webp":
                try:
                    with Image.open(BytesIO(content)) as image:
                        output = BytesIO()
                        ImageOps.exif_transpose(image).convert("RGB").save(output, "JPEG", quality=91)
                        content, extension = output.getvalue(), "jpg"
                except (OSError, ValueError):
                    continue
                if len(content) > 5_000_000:
                    continue
            best_score = score
            best = ({**asset, "width": width, "height": height,
                     "credit": metadata["credit"] or asset.get("credit", ""),
                     **({"copyright": metadata["copyright"]} if metadata["copyright"] else {})}, content, extension)
    return best


def asset_record(url: str, source: str, policy: dict, kind: str, **details) -> dict:
    return {"url": url, "article_url": source, "kind": kind,
            **{key: policy[key] for key in RIGHTS_KEYS},
            **({"image_host": policy["image_host"]} if policy.get("image_host") else {}), **details}


def is_official(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    return any(host == domain or host.endswith("." + domain) for domain in OFFICIAL)


def approved_media(articles: list[dict], permissions: dict, details: dict | None = None) -> tuple[dict, bytes, str] | None:
    details = details or {"products": [], "people": [], "companies": []}
    exact = details["products"] or details["people"] or details["companies"]
    eligible = {item["canonical_url"]:item for item in articles if public_https(item["canonical_url"])}
    for item in sorted(eligible.values(), key=lambda entry: (
        urlsplit(entry["canonical_url"]).hostname == "news.google.com", not is_official(entry["canonical_url"])
    ))[:5]:
        source = item["canonical_url"]
        rights = image_rights(source, permissions) or standing_rights(source)
        if not reusable_rights(rights):
            continue
        url = rights.get("image_url")
        if url:
            candidates = [(url, "", "explicit", "")]
        else:
            candidates = page_images(item.get("link") or source, permissions)
            credits = {urlsplit(url).path:credit for url, _, _, credit in candidates if credit}
            candidates += [(url, "", "rss", credits.get(urlsplit(url).path, "")) for url in item.get("image_urls", [])]
        options = []
        for url, label, method, credit in candidates:
            text = urlsplit(url).path + " " + label
            known = models(text)
            expected = set().union(*(models(product) for product in details["products"]))
            if (JUNK.search(normalized(text)) or (expected and known - expected)
                    or re.search(r"\b(?:cc by|attribution required)\b", normalized(credit))):
                continue
            if re.search(r"\b(?:logo|wordmark|brand mark|sponsor|banner ad)\b", normalized(text)):
                continue
            subject_match = any(names(text, name) for name in exact) or bool(expected & known)
            if method == "inline" and not subject_match:
                continue
            score = 4 if method == "explicit" else 3 if subject_match else 2 if method in {"rss", "structured"} else 1
            options.append(asset_record(url, source, rights, "announcement" if is_official(source) else "article",
                                        relevance=score, discovery=method, credit=credit or rights["credit"]))
        selected = best_image(sorted(options, key=lambda option: -option["relevance"]))
        if selected:
            return selected
    return None


def commons_lookup(subject: str, *, file: str | None = None, allow_trademark: bool = False,
                   logo_search: bool = False) -> list[dict]:
    params = {"action": "query", "format": "json", "formatversion": 2,
              "prop": "imageinfo", "iiprop": "url|extmetadata|size", "iiurlwidth": 1280}
    if file:
        params.update(titles="File:" + file, redirects=1)
    else:
        query = f'intitle:"{subject}" intitle:logo' if logo_search else f'intitle:"{subject}" filetype:bitmap'
        params.update(generator="search", gsrnamespace=6, gsrlimit=6, gsrsearch=query)
    try:
        response = requests.get("https://commons.wikimedia.org/w/api.php", params=params,
                                headers={"User-Agent": USER_AGENT}, timeout=(3, 7))
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", [])
        assets = []
        for page in sorted(pages, key=lambda entry: entry.get("index", 99)):
            title = page.get("title", "").replace("_", " ")
            if not file and (not names(title, subject) or JUNK.search(normalized(title))
                             or (logo_search and not names(title, "logo"))
                             or (not logo_search and re.search(r"\b(?:logo|render|diagram|prototype|screenshot)\b", normalized(title)))
                             or (subject in PEOPLE and not re.search(r"\b(?:portrait|headshot)\b", normalized(title)))
                             or (models(subject) and models(title) != models(subject))):
                continue
            info = (page.get("imageinfo") or [{}])[0]
            metadata = info.get("extmetadata", {})
            def value(key):
                return str(metadata.get(key, {}).get("value", ""))
            license_name = value("LicenseShortName")
            restrictions = strip_html(value("Restrictions")).strip().casefold()
            if (license_name.casefold() not in {"cc0", "cc0 1.0", "public domain", "pdm"}
                    or value("AttributionRequired").casefold() == "true"
                    or (restrictions and not (allow_trademark and restrictions == "trademark"))):
                continue
            source = info.get("descriptionurl", "")
            if urlsplit(source).hostname != "commons.wikimedia.org":
                continue
            urls = [info.get("thumburl"), info.get("url")] if int(info.get("size") or 0) > 5_000_000 else [
                info.get("url"), info.get("thumburl")]
            for url in dict.fromkeys(urls):
                if (url and urlsplit(url).hostname in {"upload.wikimedia.org", "thumb.wikimedia.org"}
                        and not urlsplit(url).path.lower().endswith(".svg")):
                    assets.append({"url": url, "permission_url": source, "rights": license_name,
                                   "credit": strip_html(value("Artist")), "kind": "logo" if file or logo_search else "commons",
                                   "subject": subject, "image_host": urlsplit(url).hostname})
        return assets
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return []


def openverse_lookup(subject: str, category: str) -> list[dict]:
    try:
        response = requests.get("https://api.openverse.org/v1/images/",
                                params={"q": f'"{subject}" {category}', "license": "cc0,pdm",
                                        "page_size": 6, "mature": "false"},
                                headers={"User-Agent": USER_AGENT}, timeout=(3, 7))
        response.raise_for_status()
        assets = []
        for item in response.json().get("results", []):
            title = item.get("title") or ""
            license_url = item.get("license_url") or ""
            source = item.get("foreign_landing_url") or ""
            url = item.get("url") or ""
            if (not names(title, subject) or JUNK.search(normalized(title))
                    or re.search(r"\b(?:logo|render|illustration|concept|diagram|screenshot)\b", normalized(title))
                    or (subject in PEOPLE and not re.search(r"\b(?:portrait|headshot)\b", normalized(title)))
                    or (models(subject) and models(title) != models(subject))
                    or item.get("license") not in {"cc0", "pdm"}
                    or urlsplit(license_url).hostname != "creativecommons.org"
                    or not urlsplit(license_url).path.startswith(("/publicdomain/zero/", "/publicdomain/mark/"))
                    or not public_https(source) or not public_https(url)):
                continue
            # The photo landing page identifies its source. Commons photographs
            # are checked through Commons itself for additional rights metadata.
            if urlsplit(source).hostname == "commons.wikimedia.org":
                continue
            assets.append({"url": url, "permission_url": license_url, "image_page": source,
                           "rights": item["license"].upper(), "credit": item.get("creator") or "",
                           "kind": "openverse", "subject": subject})
        return assets
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return []


def cached_assets(cache: dict, key: str, lookup) -> list[dict]:
    now = int(datetime.now(timezone.utc).timestamp())
    record = cache.get(key, {})
    if record.get("expires", 0) > now and "assets" in record:
        return record["assets"]
    assets = lookup()
    if len(cache) >= 64:
        cache.pop(min(cache, key=lambda key: cache[key].get("expires", 0)))
    cache[key] = {"assets": assets, "expires": now + (604800 if assets else 21600)}
    return assets


def select_media(story: dict, headline: str, permissions: dict, cache: dict) -> tuple[dict, bytes, str] | None:
    articles = story["articles"]
    details = subjects(story, headline)
    source = articles[0]["canonical_url"]
    # Official article matches are drawn from this run's existing RSS fetch.
    original = approved_media([*articles, *story.get("official_image_sources", [])], permissions, details)
    if original:
        return original
    exact = details["products"] + details["people"]
    product_launch = bool(re.match(r"launch|introduc|unveil|releas|announc", details["event"]))
    mission_event = bool(re.search(r"\b(?:launch|lands?|explod\w*|crash\w*|rolls? out)\b", headline, re.I))
    # A competitor mentioned for context is not a stand-in for the lead company.
    brands = details["companies"][:1]
    related = [alias for brand in brands for alias in sorted(RELATED_BRANDS.get(brand, set())) if alias not in brands]
    for name in exact + brands + related:
        for prefix in ("asset:", "logo:"):
            policy = permissions.get(prefix + name) or {}
            if not reusable_rights(policy):
                continue
            is_logo = prefix == "logo:" or policy.get("kind") == "logo"
            kind = "logo" if is_logo else "authorized_asset"
            if name not in exact and not is_logo:
                continue
            if not is_logo and models(name) and (not product_launch or (
                name.lower().startswith(("falcon", "starship", "artemis")) and mission_event
            )):
                continue
            if policy.get("image_url"):
                candidates = [asset_record(policy["image_url"], source, policy, kind, subject=name)]
            elif policy.get("page_url"):
                page = policy["page_url"]
                candidates = [
                    asset_record(url, source, policy, kind, subject=name, discovery=method)
                    for url, label, method, _ in page_images(page, {page: policy})
                    if names(urlsplit(url).path + " " + label, name)
                    and not JUNK.search(normalized(urlsplit(url).path + " " + label))
                    and (not models(name) or models(urlsplit(url).path + " " + label) == models(name))
                ]
            elif is_logo and (policy.get("commons_file") or LOGO_FILES.get(name)):
                file = policy.get("commons_file") or LOGO_FILES[name]
                records = cached_assets(cache, f"logo:{file}",
                                        lambda: commons_lookup(name, file=file, allow_trademark=True))
                candidates = [asset_record(row["url"], source, policy, "logo", subject=name,
                                           image_page=row["permission_url"]) for row in records]
            else:
                continue
            selected = best_image(candidates)
            if selected:
                return selected
    # Avoid archival product imagery when it could be mistaken for the event.
    if len(exact) == 1:
        subject = exact[0]
        archival_mission = mission_event and subject.lower().startswith(("falcon", "starship", "artemis"))
        if not models(subject) or (product_launch and not archival_mission):
            category = "portrait" if details["people"] else "product photo"
            for provider, lookup in (("openverse", lambda: openverse_lookup(subject, category)),
                                     ("commons", lambda: commons_lookup(subject))):
                records = cached_assets(cache, f"{provider}:{normalized(subject)}", lookup)
                selected = best_image([{**item, "article_url": source, "usage": f"illustrative {category}"}
                                       for item in records])
                if selected:
                    return selected
    for name in brands + related:
        if permissions.get("logo:" + name, {}).get("public_credit_required"):
            continue
        file = LOGO_FILES[name]
        records = cached_assets(cache, f"logo:{file}",
                                lambda: commons_lookup(name, file=file, allow_trademark=True))
        selected = best_image([{**record, "article_url": source} for record in records])
        if not selected:
            records = cached_assets(cache, f"logo-search:{name}",
                                    lambda: commons_lookup(name, logo_search=True, allow_trademark=True))
            selected = best_image([{**record, "article_url": source} for record in records])
        if selected:
            return selected
    return None
