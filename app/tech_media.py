"""Select, validate and attribute a story image with documented reuse rights."""
from datetime import datetime, timezone
from io import BytesIO
import re
from time import monotonic
from urllib.parse import urlsplit

from PIL import Image, ImageDraw, ImageFont
import requests

from app import article
from app.normalize import strip_html
from app.tech_feeds import OFFICIAL

USER_AGENT = "us-tech-news-bot/1.0 (https://github.com/Utkarshpatil66/us-tech-news-bot)"
PRODUCT = re.compile(
    r"\b(?:iPhone\s+\d{1,2}(?:e|\s+(?:Pro(?:\s+Max)?|Plus|Air))?"
    r"|(?:GeForce\s+)?RTX\s+\d{4}(?:\s+(?:Ti|Super))?"
    r"|Radeon\s+RX\s+\d{4}(?:\s+XT[X]?)?"
    r"|(?:Meta\s+)?Quest\s+[23]S?)\b", re.I,
)


def validate_image(content: bytes) -> str | None:
    formats = {"JPEG": "jpg", "PNG": "png"}
    try:
        with Image.open(BytesIO(content)) as image:
            extension = formats.get(image.format)
            if not extension or min(image.size) < 200 or image.width * image.height > 25_000_000:
                return None
            image.verify()
        with Image.open(BytesIO(content)) as image:
            image.load()
        return extension
    except (OSError, ValueError, Image.DecompressionBombError):
        return None


def download_image(url: str, image_host: str | None = None) -> tuple[bytes, str] | None:
    try:
        if urlsplit(url).scheme != "https" or (image_host and urlsplit(url).hostname != image_host):
            return None
        deadline = monotonic() + 12
        with article._get_public_url(url, timeout=5, headers={"User-Agent": USER_AGENT}, stream=True) as response:
            response.raise_for_status()
            mime = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
            formats = {"image/jpeg": "jpg", "image/png": "png"}
            if mime not in formats or urlsplit(response.url).scheme != "https":
                return None
            if image_host and urlsplit(response.url).hostname != image_host:
                return None
            content = bytearray()
            for chunk in response.iter_content(65536):
                content.extend(chunk)
                if len(content) > 5_000_000 or monotonic() > deadline:
                    return None
            extension = validate_image(content)
            if extension == formats[mime]:
                return bytes(content), extension
    except (OSError, ValueError, Image.DecompressionBombError, requests.RequestException):
        return None


def image_rights(source: str, permissions: dict) -> dict | None:
    exact = permissions.get(source)
    if exact:
        return exact
    # A scope ends with / so a sibling path or a lookalike host cannot match.
    scopes = [
        prefix for prefix, policy in permissions.items()
        if prefix.startswith("https://") and prefix.endswith("/")
        and policy.get("image_host") and source.startswith(prefix)
    ]
    return permissions[max(scopes, key=len)] if scopes else None


def approved_media(articles: list[dict], permissions: dict) -> tuple[dict, bytes, str] | None:
    """Use rights recorded for this article or a licensed publisher section."""
    def official(item):
        host = urlsplit(item["canonical_url"]).hostname or ""
        return any(host == domain or host.endswith("." + domain) for domain in OFFICIAL)

    for item in sorted(articles, key=official, reverse=True):
        source = item["canonical_url"]
        rights = image_rights(source, permissions)
        if not rights:
            continue
        # An explicit press asset may be approved separately from page metadata.
        if rights.get("image_url"):
            urls = [rights["image_url"]]
        else:
            _, og = article.fetch_article_text(item["link"], want_image=True)
            urls = [og, *item.get("image_urls", [])]
        for url in dict.fromkeys(urls):
            if not url:
                continue
            image = download_image(url, rights.get("image_host"))
            if image:
                content, extension = image
                attribution = {"url": url, "article_url": source, **{
                    key: rights[key] for key in ("rights", "permission_url", "credit")
                }}
                return attribution, content, extension
    return None


def commons_product(product: str) -> dict | None:
    """Use exact model matches and licenses compatible with headline-only posts."""
    params = {
        "action": "query", "format": "json", "formatversion": 2,
        "generator": "search", "gsrnamespace": 6, "gsrlimit": 6,
        "gsrsearch": f'intitle:"{product}" filetype:bitmap',
        "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": 1200,
    }
    try:
        response = requests.get("https://commons.wikimedia.org/w/api.php", params=params,
                                headers={"User-Agent": USER_AGENT}, timeout=(3, 8))
        response.raise_for_status()
        pages = response.json().get("query", {}).get("pages", [])
        for page in sorted(pages, key=lambda entry: entry.get("index", 99)):
            title = page.get("title", "").replace("_", " ")
            models = {match.group().casefold() for match in PRODUCT.finditer(title)}
            if models != {product.casefold()} or re.search(
                r"logo|render|concept|comparison|collage|wallpaper|prototype|diagram|packaging|screenshot|mockup",
                title, re.I,
            ):
                continue
            info = (page.get("imageinfo") or [{}])[0]
            metadata = info.get("extmetadata", {})
            license_name = metadata.get("LicenseShortName", {}).get("value", "")
            if (
                license_name.casefold() not in {"cc0", "cc0 1.0", "public domain", "pdm"}
                or metadata.get("AttributionRequired", {}).get("value", "").lower() != "false"
                or metadata.get("Restrictions", {}).get("value")
            ):
                continue
            url = info.get("thumburl") or info.get("url", "")
            source = info.get("descriptionurl", "")
            if urlsplit(url).hostname != "upload.wikimedia.org" or urlsplit(source).hostname != "commons.wikimedia.org":
                continue
            return {"url": url, "permission_url": source, "rights": license_name,
                    "credit": strip_html(metadata.get("Artist", {}).get("value", "")),
                    "kind": "commons_product", "subject": product}
    except (requests.RequestException, ValueError, TypeError):
        return None
    return None


def headline_card(headline: str) -> bytes:
    """Draw an editorial card with no third-party branding or fabricated imagery."""
    image = Image.new("RGB", (1200, 630), "#101a29")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 1200, 12), fill="#50e3c2")
    draw.text((76, 70), "US TECH NEWS", font=ImageFont.load_default(size=30), fill="#50e3c2")
    font = ImageFont.load_default(size=60)
    lines = [""]
    for word in headline.split():
        line = (lines[-1] + " " + word).strip()
        if lines[-1] and draw.textlength(line, font=font) > 1035:
            lines.append(word)
        else:
            lines[-1] = line
    draw.multiline_text((76, 174), "\n".join(lines), font=font, fill="#f4f6f9", spacing=13)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def select_media(story: dict, headline: str, permissions: dict, cache: dict) -> tuple[dict, bytes, str]:
    articles = story["articles"]
    official = approved_media(articles, {key: value for key, value in permissions.items()
                                        if not key.startswith("asset:")})
    if official:
        return official
    source = articles[0]["canonical_url"]
    # A reusable policy can authorize a product photo or an editorial logo
    # across stories that name the exact subject in both source and headline.
    for key, asset in permissions.items():
        if not key.startswith("asset:"):
            continue
        subject = key.removeprefix("asset:")
        exact = re.compile(r"(?<!\w)" + re.escape(subject) + r"(?!\w)", re.I)
        if exact.search(headline) and exact.search(articles[0]["title"]):
            media = download_image(asset["image_url"], asset.get("image_host"))
            if media:
                attribution = {key: asset[key] for key in ("rights", "permission_url", "credit")}
                return {**attribution, "url": asset["image_url"], "article_url": source,
                        "kind": "authorized_asset", "subject": subject}, *media
    products = {match.group().casefold(): match.group() for match in PRODUCT.finditer(headline)}
    source_products = {match.group().casefold() for match in PRODUCT.finditer(articles[0]["title"])}
    # Avoid standalone stock photos for disputes, accidents, or other events.
    if len(products) == 1 and re.search(r"\b(?:launch\w*|unveil\w*|releas\w*|introduc\w*)\b", headline, re.I):
        model = next(iter(products))
        if model in source_products:
            now = int(datetime.now(timezone.utc).timestamp())
            record = cache.get(model, {})
            if record.get("expires", 0) <= now:
                asset = commons_product(products[model])
                if len(cache) >= 64:
                    cache.pop(min(cache, key=lambda key: cache[key]["expires"]))
                record = cache[model] = {"asset": asset, "expires": now + (604800 if asset else 86400)}
            asset = record["asset"]
            if asset:
                media = download_image(asset["url"], "upload.wikimedia.org")
                if media:
                    return {**asset, "article_url": source, "usage": "illustrative product photo"}, *media
    return {"url": "generated:pillow/headline-card", "article_url": source, "kind": "headline_card",
            "rights": "Original project graphic", "credit": "US Tech News"}, headline_card(headline), "png"
