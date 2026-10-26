"""Public source links from trusted metadata; no generated addresses or anchors."""

from urllib.parse import urlsplit

from recommendations.publishers import publisher_for


def public_source_url(value: str | None) -> str | None:
    if not value or any(char.isspace() or ord(char) < 32 or char == "\\" for char in value):
        return None
    try:
        parts = urlsplit(value)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
        ):
            return None
        _ = parts.port
    except ValueError:
        return None
    return value


def publication_name(url: str | None, *, pdf: bool = False) -> str:
    if pdf:
        return "PDF-документ"
    host = (urlsplit(public_source_url(url) or "").hostname or "").lower()
    publisher = publisher_for(public_source_url(url) or "")
    if publisher is not None:
        return publisher.name
    return host or "Источник"


def is_pdf_url(url: str | None) -> bool:
    return urlsplit(public_source_url(url) or "").path.casefold().endswith(".pdf")
