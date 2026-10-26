"""Explicit publisher metadata shared by collection and source attribution."""

from urllib.parse import urlsplit

from agent.contracts import AgentModel


class Publisher(AgentModel):
    name: str
    feed: str
    hosts: tuple[str, ...]
    body_selector: str
    article_prefix: str = "/"


PUBLISHERS = {
    "cbr": Publisher(
        name="Банк России",
        feed="https://www.cbr.ru/rss/RssPress",
        hosts=("cbr.ru", "www.cbr.ru"),
        body_selector=".landing-text, .text_block",
    ),
    "interfax": Publisher(
        name="Интерфакс",
        feed="https://www.interfax.ru/rss.asp",
        hosts=("interfax.ru", "www.interfax.ru"),
        body_selector=".textMTitle",
        article_prefix="/business/",
    ),
    "retail": Publisher(
        name="Retail.ru",
        feed="https://www.retail.ru/rss/news/",
        hosts=("retail.ru", "www.retail.ru"),
        body_selector=".contain__description-material",
        article_prefix="/news/",
    ),
}


def publisher_entry(name: str, url: str) -> bool:
    parts = urlsplit(url)
    publisher = PUBLISHERS[name]
    return parts.hostname in publisher.hosts and parts.path.startswith(publisher.article_prefix)


def publisher_for(url: str) -> Publisher | None:
    host = urlsplit(url).hostname or ""
    return next(
        (
            p
            for p in PUBLISHERS.values()
            if any(host == root or host.endswith("." + root) for root in p.hosts)
        ),
        None,
    )
