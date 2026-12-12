"""Select, validate and attribute a story image with documented reuse rights."""
from io import BytesIO
from time import monotonic
from urllib.parse import urlsplit

from PIL import Image
import requests

from app import article
from app.tech_feeds import OFFICIAL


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
        with article._get_public_url(url, timeout=5, headers={"User-Agent": "x-news-bot"}, stream=True) as response:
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
