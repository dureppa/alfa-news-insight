"""BankTools adapter over an explicitly prepared PostgreSQL PDF corpus."""

import asyncio
import logging
import os
from collections.abc import Mapping

from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import SecretStr

from agent.bank_rag.models import SEARCH_VERSION, SearchUnavailableError
from agent.bank_rag.storage import BankRepository
from agent.contracts import SourceFragment
from agent.execution import FetchRequest

logger = logging.getLogger(__name__)


def bank_database_url(values: Mapping[str, str]) -> SecretStr:
    raw = next(
        (
            values[k]
            for k in (
                "BANK_RAG_DATABASE_URL",
                "APP_DATABASE_URL",
                "ALFA_AGENT_DATABASE_URL",
                "RECOMMENDATIONS_DATABASE_URL",
            )
            if values.get(k, "").strip()
        ),
        "",
    )
    if not raw:
        raise SearchUnavailableError("Configure the bank PDF database")
    params = conninfo_to_dict(raw)
    password = values.get("PGPASSWORD") or values.get("PDF_DB_PASSWORD")
    if "password" not in params and password:
        params["password"] = password
    return SecretStr(make_conninfo("", **params))


class PostgresBankTools:
    def __init__(self, repository: BankRepository, corpus_id: str) -> None:
        self.repository = repository
        self.corpus_id = corpus_id

    async def check_ready(self) -> None:
        await asyncio.to_thread(self.repository.check_ready, self.corpus_id)

    async def search_bank_materials(self, request: FetchRequest) -> tuple[SourceFragment, ...]:
        found = await asyncio.to_thread(self.repository.search, self.corpus_id, request)
        logger.info(
            "bank_rag.search corpus=%s version=%s results=%d",
            self.corpus_id,
            SEARCH_VERSION,
            len(found),
        )
        return found

    async def get_source_fragment(self, fragment_id: str) -> SourceFragment:
        return await asyncio.to_thread(self.repository.get_fragment, self.corpus_id, fragment_id)


def configured_bank_tools(values: Mapping[str, str] | None = None) -> PostgresBankTools | None:
    environ = os.environ if values is None else values
    corpus_id = environ.get("BANK_RAG_CORPUS", "").strip()
    if not corpus_id:
        return None
    return PostgresBankTools(BankRepository(bank_database_url(environ)), corpus_id)
