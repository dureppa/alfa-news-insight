"""A narrow unsupported-contract-invariance gate, complementary to semantic VERIFY.

It only applies when the selected company evidence consists of product markers.
It is not a general financial entailment detector or a ban on rate terminology.
"""

import re

from agent.contracts import AgentContext, AnalysisDraft, GroundingIssue, GroundingReport
from agent.verification import verify_grounding

_PRODUCT = re.compile(r"^(?:CL_PRODUCT_[A-Z_]+|FACTORING_MARK)\s*:")
_INVARIANCE = re.compile(
    r"(?:доходност\w*|значени\w*|ставк\w*|расход\w*|процентн\w*\s+доход\w*)"
    r"[^.;!?]{0,120}(?:не\s+(?:меня[её]тся|измен\w*|сниз\w*)|остан\w*\s+(?:прежн\w*|неизменн\w*))",
    re.I,
)
_CAVEAT = re.compile(
    r"не\s+(?:означает|доказывает|гарантирует|устанавливает|определяет|подтверждает)|нельзя\s+(?:утверждать|считать)",
    re.I,
)


def publication_checks(context: AgentContext, draft: AnalysisDraft) -> GroundingReport:
    grounding = verify_grounding(context, draft)
    event = " ".join(f.text for f in context.event.facts).casefold()
    if "ключев" not in event or not re.search(r"сохран|неизмен|не\s+измен", event):
        return grounding
    sources = {f.id: f for f in context.company.facts}
    issues = list(grounding.issues)
    for hypothesis in draft.hypotheses:
        facts = [sources.get(i) for i in hypothesis.company_fact_ids]
        if not facts or any(f is None or not _PRODUCT.match(f.text) for f in facts):
            continue
        texts = [(f"hypothesis:{hypothesis.id}", hypothesis.mechanism)] + [
            (f"claim:{c.id}", c.text)
            for c in draft.claims
            if c.kind == "interpretation" and c.hypothesis_id == hypothesis.id
        ]
        for location, text in texts:
            for clause in re.split(r"[.;!?]\s*", text):
                if not re.search(
                    r"договор|кредит|депозит|размещен|доходност", clause, re.I
                ) or _CAVEAT.search(clause):
                    continue
                matches = (
                    _INVARIANCE.match(clause, subject.start())
                    for subject in re.finditer(
                        r"доходност\w*|значени\w*|ставк\w*|расход\w*|процентн\w*\s+доход\w*",
                        clause,
                        re.I,
                    )
                    if not re.search(r"ключев\w*\s+$", clause[: subject.start()], re.I)
                )
                if any(match is not None for match in matches):
                    issues.append(
                        GroundingIssue(
                            code="unsupported_contract_invariance",
                            location=location,
                            message="Продуктовая отметка и неизменная ключевая ставка не устанавливают неизменность ставки, доходности или расходов по договору. Уберите гарантию, сохранив неизвестные условия; регулярный пересмотр сам по себе не доказывает формулу только из ключевой ставки.",
                        )
                    )
                    break
    return GroundingReport(issues=tuple(issues), warnings=grounding.warnings)
