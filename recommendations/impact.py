"""Conservative potential impact, grounded in source spans and known company facts."""

import re
from functools import lru_cache
from typing import Literal, Protocol

from pydantic import Field, model_validator

from agent.contracts import AgentModel, CompanyProfile, NonBlank, SourceFragment
from recommendations.models import SourceRecord
from recommendations.news import digest

FEATURE_VERSION = "article-signals-v4-payroll-verbs"
IMPACT_VERSION = "company-impact-v1"
FOREIGN_SCOPE = r"\bсша\b|кита|казахстан|армени|сири|германи|франци|европ|\bес\b|япони|индии|индия|канад|австрали|узбекистан|азербайджан|финлянд|белорус"
ImpactKind = Literal["risk", "opportunity", "watch"]
Stage = Literal["occurred", "announced", "proposed", "forecast", "unknown"]


class SourceSpan(AgentModel):
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: NonBlank


class ArticleSignal(AgentModel):
    topic: Literal["rate", "deposit", "payroll", "sector", "fx", "trade"]
    direction: Literal["increase", "decrease", "restriction", "support"]
    evidence: SourceSpan
    target: str | None = None


class ArticleFeatures(AgentModel):
    source_id: NonBlank
    content_sha256: NonBlank
    version: str = FEATURE_VERSION
    stage: Stage
    signals: tuple[ArticleSignal, ...] = ()
    organization_mentions: tuple[SourceSpan, ...] = ()
    territory_mentions: tuple[SourceSpan, ...] = ()


class ImpactEffect(AgentModel):
    kind: Literal["risk", "opportunity"]
    rule_id: NonBlank
    text: NonBlank
    company_fact_ids: tuple[NonBlank, ...] = Field(min_length=1)
    evidence: SourceSpan
    conditions: tuple[NonBlank, ...] = Field(min_length=1)


class CompanyArticleAssessment(AgentModel):
    key: NonBlank
    company_id: NonBlank
    source_id: NonBlank
    profile_sha256: NonBlank
    content_sha256: NonBlank
    version: str = IMPACT_VERSION
    kind: ImpactKind
    reason: NonBlank
    stage: Stage
    effects: tuple[ImpactEffect, ...] = ()

    @model_validator(mode="after")
    def consistent_kind(self) -> "CompanyArticleAssessment":
        kinds = {e.kind for e in self.effects}
        expected = next(iter(kinds)) if len(kinds) == 1 else "watch"
        if self.kind != expected:
            raise ValueError("Impact kind does not describe its grounded effects")
        return self


class ImpactCache(Protocol):
    def get_article_features(self, source_id: str) -> ArticleFeatures | None: ...
    def save_article_features(self, features: ArticleFeatures) -> None: ...
    def get_assessment(self, key: str) -> CompanyArticleAssessment | None: ...
    def save_assessment(self, assessment: CompanyArticleAssessment) -> None: ...


def _span(text: str, match: re.Match[str]) -> SourceSpan:
    return SourceSpan(start=match.start(), end=match.end(), quote=text[match.start() : match.end()])


@lru_cache(maxsize=256)
def _signals(title: str, text: str, archival: bool) -> tuple[Stage, tuple[ArticleSignal, ...]]:
    """Only bounded title/lead statements; never promote historical body mentions."""
    title_lower = title.casefold().replace("ё", "е")
    lead = text[:1800].casefold().replace("ё", "е")
    if archival:
        return "unknown", ()
    if re.search(FOREIGN_SCOPE, title_lower) and not re.search(
        r"банк\s+россии|\bцб\s+рф\b", title_lower
    ):
        return "unknown", ()
    if re.search(
        r"прогноз|ожида(?:ет|ют|ется)|могут|может|допустил|по мнению|аналитик|\bэксперт(?:ы|ов)?\b",
        title_lower,
    ):
        return "forecast", ()
    stage: Stage = (
        "proposed"
        if re.search(r"законопроект|перв\w* чтени|предлож|обсужда", title_lower + " " + lead[:700])
        else "announced"
        if re.search(r"запустят|будет введ|вступит|объявил", title_lower)
        else "occurred"
    )
    # Future tense without a proposal/announcement is not a completed decision.
    # Do not infer the speaker's authority from a confident headline alone.
    if stage == "occurred" and re.search(
        r"\b(?:повысит|снизит|повысится|снизится|вырастет|увеличится|сократится|введет|введут)\b",
        title_lower,
    ):
        return "forecast", ()
    signals: list[ArticleSignal] = []
    # A headline-level rate decision must be explicit; forecasts/unchanged decisions
    # do not borrow a direction from an old decision elsewhere in the article.
    if re.search(r"ключев\w*\s+ставк", title_lower):
        if not re.search(r"банк\s+россии|\bцб\s+рф\b", title_lower + " " + lead[:500]):
            return "unknown", ()
        if not re.search(r"сохран|без измен|не\s+(?:повыс|сниз|измен)", title_lower):
            action = re.search(r"повыс\w*|сниз\w*", title_lower)
            quote = re.search(re.escape(title), text, re.IGNORECASE)
            if action and quote:
                signals.append(
                    ArticleSignal(
                        topic="rate",
                        direction="increase" if action[0].startswith("повыс") else "decrease",
                        evidence=_span(text, quote),
                    )
                )
        return stage, tuple(signals)
    # Corporate deposit terms only, not the household top-ten deposit indicator.
    if re.search(r"депозит|вклад", title_lower) and re.search(
        r"юрлиц|юридическ\w* лиц|корпоратив", title_lower + " " + lead[:400]
    ):
        action = re.search(r"повыс\w*|сниз\w*", title_lower)
        quote = re.search(re.escape(title), text, re.IGNORECASE)
        if action and quote and "не " not in title_lower:
            signals.append(
                ArticleSignal(
                    topic="deposit",
                    direction="increase" if action[0].startswith("повыс") else "decrease",
                    evidence=_span(text, quote),
                )
            )
    national_payroll = bool(
        re.search(r"госдум|\bрф\b|росси|федеральн", title_lower + " " + lead[:700])
    )
    regional_payroll = bool(
        re.search(
            r"регион|област|республик|москв|петербург|татарстан|краснодар|якут|примор|крым",
            title_lower,
        )
    )
    if (
        national_payroll
        and not regional_payroll
        and re.search(r"\bмрот\b|страхов\w*\s+взнос", title_lower)
    ):
        # A positive numeric indexation is explicit; mere 'unlinking' is not a rise.
        for match in re.finditer(
            r"[^\n.!?]{0,180}(?:повыш\w*|повыс\w*|увелич\w*|сниж\w*|сниз\w*|индексаци\w*)[^\n.!?]{0,180}",
            text[:5000],
            re.IGNORECASE,
        ):
            clause = match[0].casefold()
            if re.search(r"\bне\b|может|ожида|прогноз", clause):
                continue
            if "индексаци" in clause and not re.search(r"\b[1-9]\d*(?:[.,]\d+)?\s*%", clause):
                continue
            if not re.search(r"мрот|оплат\w*\s+труд|страхов\w*\s+взнос|индексаци", clause):
                continue
            signals.append(
                ArticleSignal(
                    topic="payroll",
                    direction="decrease" if re.search(r"сниж|сниз", clause) else "increase",
                    evidence=_span(text, match),
                )
            )
            break
    if (
        re.search(r"\bссв\b|страховани\w*\s+вклад", title_lower)
        and re.search(r"включени|расширени", title_lower)
        and re.search(r"юрлиц|юридическ\w* лиц", lead)
    ):
        quote = re.search(re.escape(title), text, re.IGNORECASE)
        if quote:
            signals.append(
                ArticleSignal(topic="deposit", direction="support", evidence=_span(text, quote))
            )
    # Narrow named audiences: an OKVED group is not an export licence, bank licence,
    # alcohol assortment, employer status or evidence of operating in a region.
    for target, pattern in (
        ("retail", r"для\s+розничн\w*\s+(?:торговл|магазин)|розничн\w*\s+магазин\w*\s+обязан"),
        ("pharmacy", r"для\s+аптек|аптек\w*\s+обязан|для\s+фармацевтическ\w*\s+дистрибьютор"),
        ("construction", r"для\s+строительн\w*\s+компани|для\s+застройщик|застройщик\w*\s+обязан"),
    ):
        if not re.search(pattern, title_lower):
            continue
        if not re.search(r"\bрф\b|росси", title_lower):
            continue
        if re.search(
            r"алкогол|экспорт|импорт|банков|\bсша\b|кита|регион|област|петербург|москв|[«\"]",
            title_lower,
        ):
            continue
        direction: Literal["restriction", "support"] | None = (
            "restriction"
            if re.search(
                r"ввел\w*\s+запрет|запретил|обязал|введ\w*\s+огранич|нов\w*\s+требован", title_lower
            )
            else "support"
            if re.search(r"утвердил\w*\s+поддержк|субсиди|льгот|грант", title_lower)
            else None
        )
        quote = re.search(re.escape(title), text, re.IGNORECASE)
        if direction and quote and not re.search(r"\bне\b|отмен", title_lower):
            signals.append(
                ArticleSignal(
                    topic="sector", direction=direction, target=target, evidence=_span(text, quote)
                )
            )
    # These observations describe the article only. They never infer the company's
    # settlement currency, trading direction or a personal risk/opportunity.
    quote = re.search(re.escape(title), text, re.IGNORECASE)
    if quote and not re.search(r"\bне\b|сохран|без измен", title_lower):
        action = re.match(
            r"(?P<subject>рубль|доллар|юань)\s+(?P<action>вырос\w*|укреп\w*|подорож\w*|сниз\w*|упал\w*|ослаб\w*|подешев\w*)",
            title_lower,
        )
        if action:
            signals.append(
                ArticleSignal(
                    topic="fx",
                    target=action["subject"],
                    direction="decrease"
                    if re.match(r"сниз|упал|ослаб|подешев", action["action"])
                    else "increase",
                    evidence=_span(text, quote),
                )
            )
        if (
            re.search(r"пошлин|санкци|экспорт|импорт|внешн\w* торгов", title_lower)
            and re.search(r"ввел\w*|введ\w*|повыс\w*|огранич|запрет", title_lower)
            and not re.search(r"отмен|снят|смягч|сниз", title_lower)
        ):
            signals.append(
                ArticleSignal(topic="trade", direction="restriction", evidence=_span(text, quote))
            )
    return stage, tuple(signals)


def extract_features(source: SourceRecord) -> ArticleFeatures:
    stage, signals = _signals(source.title[:600], source.text[:8000], source.pdf is not None)
    lead = source.text[:1800]
    # Mentions are not jurisdiction, operating geography or proof of an entity link.
    organizations = tuple(
        _span(lead, m)
        for m in re.finditer(
            r"Банк(?:а|ом)? России|Минфин\w*|Минтруд\w*|Росстат\w*", lead, re.IGNORECASE
        )
    )
    territories = tuple(
        _span(lead, m)
        for m in re.finditer(
            r"России|Российск\w* Федерац\w*|США|Япони\w*|Кита[йяею]|Санкт-Петербур\w*|Москв[аеу]",
            lead,
            re.IGNORECASE,
        )
    )
    return ArticleFeatures(
        source_id=source.source_id,
        content_sha256=digest(source.text),
        stage=stage,
        signals=signals,
        organization_mentions=organizations,
        territory_mentions=territories,
    )


def _positive(profile: CompanyProfile, field: str) -> SourceFragment | None:
    if field in profile.missing_fields:
        return None
    return next(
        (
            f
            for f in profile.facts
            if f.id.endswith(":" + field)
            and re.match(re.escape(field) + r":\s*1(?:\.0)?(?:\s*;|$)", f.text)
        ),
        None,
    )


def _check_features(features: ArticleFeatures, source: SourceRecord) -> None:
    if (
        features.version != FEATURE_VERSION
        or features.source_id != source.source_id
        or features.content_sha256 != digest(source.text)
    ):
        raise ValueError("Article feature provenance mismatch")
    spans = (
        *(s.evidence for s in features.signals),
        *features.organization_mentions,
        *features.territory_mentions,
    )
    for span in spans:
        if (
            not 0 <= span.start < span.end <= len(source.text)
            or source.text[span.start : span.end] != span.quote
        ):
            raise ValueError("Article feature quote mismatch")


def assess_company_article(
    profile: CompanyProfile, source: SourceRecord, cache: ImpactCache | None = None
) -> CompanyArticleAssessment:
    profile_hash = digest(profile.model_dump_json())
    content_hash = digest(source.text)
    key = digest(
        "|".join((profile_hash, source.source_id, content_hash, FEATURE_VERSION, IMPACT_VERSION))
    )
    if cache is not None:
        saved = cache.get_assessment(key)
        if saved is not None:
            if (
                saved.key != key
                or saved.profile_sha256 != profile_hash
                or saved.content_sha256 != content_hash
                or saved.company_id != profile.company_id
                or saved.source_id != source.source_id
                or saved.version != IMPACT_VERSION
            ):
                raise ValueError("Assessment provenance mismatch")
            _validate_effects(saved.effects, profile, source)
            return saved
    features = cache.get_article_features(source.source_id) if cache is not None else None
    if features is None:
        features = extract_features(source)
        if cache is not None:
            cache.save_article_features(features)
    _check_features(features, source)
    effects: list[ImpactEffect] = []

    def add(
        kind: Literal["risk", "opportunity"],
        rule: str,
        text: str,
        facts: tuple[SourceFragment, ...],
        signal: ArticleSignal,
        condition: str,
    ) -> None:
        if features.stage == "proposed":
            condition = "Если предложение будет принято; " + condition[0].lower() + condition[1:]
        elif features.stage == "announced":
            condition = "При вступлении меры в силу; " + condition[0].lower() + condition[1:]
        effects.append(
            ImpactEffect(
                kind=kind,
                rule_id=rule,
                text=text,
                company_fact_ids=tuple(f.id for f in facts),
                evidence=signal.evidence,
                conditions=(condition,),
            )
        )

    for signal in features.signals:
        if features.stage in {"forecast", "unknown"}:
            continue
        if signal.topic == "rate":
            loans = tuple(
                f
                for field in ("CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK")
                if (f := _positive(profile, field)) is not None
            )
            if loans:
                add(
                    "risk" if signal.direction == "increase" else "opportunity",
                    "financing-rate",
                    "Возможен рост стоимости финансирования."
                    if signal.direction == "increase"
                    else "Возможно снижение стоимости финансирования.",
                    loans,
                    signal,
                    "При новом заимствовании или пересмотре ставки; условия действующего договора неизвестны.",
                )
        if (
            signal.topic in {"rate", "deposit"}
            and (deposit := _positive(profile, "CL_PRODUCT_DEP_MARK")) is not None
        ):
            if signal.direction == "support":
                add(
                    "opportunity",
                    "deposit-protection",
                    "Возможно расширение страховой защиты средств.",
                    (deposit,),
                    signal,
                    "Если категория компании и банк подпадают под защиту; категория вкладчика и обслуживающий банк неизвестны.",
                )
            else:
                add(
                    "opportunity" if signal.direction == "increase" else "risk",
                    "deposit-rate",
                    "Возможен рост доходности размещения средств."
                    if signal.direction == "increase"
                    else "Возможно снижение доходности размещения средств.",
                    (deposit,),
                    signal,
                    "При новом размещении или переоформлении депозита; ставка действующего договора неизвестна.",
                )
        if (
            signal.topic == "payroll"
            and (payroll := _positive(profile, "CL_PRODUCT_ZPP_MARK")) is not None
        ):
            add(
                "risk" if signal.direction == "increase" else "opportunity",
                "payroll-cost",
                "Возможно увеличение обязательных расходов на персонал."
                if signal.direction == "increase"
                else "Возможно снижение обязательных расходов на персонал.",
                (payroll,),
                signal,
                "Если выплаты зависят от изменяемой нормы; оклады и льготы компании неизвестны.",
            )
        if signal.topic == "sector":
            okved = next((f for f in profile.facts if f.id.endswith(":MAINOKVED_CODE")), None)
            code = okved.text.partition(": ")[2] if okved else ""
            matches = (
                (signal.target == "retail" and code.startswith("47."))
                or (signal.target == "pharmacy" and code.startswith(("46.46", "47.73")))
                or (signal.target == "construction" and code.startswith(("41.", "42.", "43.")))
            )
            if matches and okved is not None:
                add(
                    "risk" if signal.direction == "restriction" else "opportunity",
                    "sector-" + (signal.target or "unknown"),
                    "Возможны новые ограничения или обязанности по виду деятельности."
                    if signal.direction == "restriction"
                    else "Возможна мера поддержки по виду деятельности.",
                    (okved,),
                    signal,
                    "Если конкретные операции и условия участия соответствуют мере; дополнительных сведений о них нет.",
                )
    _validate_effects(tuple(effects), profile, source)
    kinds = {effect.kind for effect in effects}
    kind: ImpactKind = next(iter(kinds)) if len(kinds) == 1 else "watch"
    reason = "Направление влияния на компанию пока не определено по известным данным."
    if features.stage == "forecast":
        reason = "Материал содержит прогноз; направление влияния на компанию требует проверки."
    if effects:
        reason = ("Эффекты разнонаправлены. " if len(kinds) > 1 else "") + " ".join(
            dict.fromkeys(e.text + " " + " ".join(e.conditions) for e in effects)
        )
    assessment = CompanyArticleAssessment(
        key=key,
        company_id=profile.company_id,
        source_id=source.source_id,
        profile_sha256=profile_hash,
        content_sha256=content_hash,
        kind=kind,
        reason=reason,
        stage=features.stage,
        effects=tuple(effects),
    )
    if cache is not None:
        cache.save_assessment(assessment)
    return assessment


def _validate_effects(
    effects: tuple[ImpactEffect, ...], profile: CompanyProfile, source: SourceRecord
) -> None:
    known = {
        f.id
        for f in profile.facts
        if f.kind == "company_fact" and f.company_id == profile.company_id
    }
    for effect in effects:
        span = effect.evidence
        if (
            not set(effect.company_fact_ids) <= known
            or source.text[span.start : span.end] != span.quote
            or not 0 <= span.start < span.end <= len(source.text)
        ):
            raise ValueError("Ungrounded impact effect")
