from __future__ import annotations

import json
from typing import Any

from .llm import HybridLLM
from .schemas import (
    AnalyseRequest,
    AnalyseResponse,
    ClarificationCategory,
    DecisionFeatures,
    EvidenceReference,
    ExtractionResult,
    SourceSegment,
    QuestionCandidate,
)
from .ml.decision_tree import DecisionTreeEngine
from .retrieval import retrieve_relevant_segments

EXTRACTION_SYSTEM = """You are BriefReady's requirement-analysis component.
Return only valid JSON with keys: summary, requirements, contradictions, missing_context.
Each requirement must contain: requirement_id, statement, category, actor, action,
constraints, ambiguity_type, unresolved_details, status, evidence, model_inference.
Break the request into distinct, atomic requirements rather than merging unrelated
features into one broad requirement. Extract every materially different workflow,
user role, visual preference, content/asset need, payment/fulfilment rule, schedule
constraint and acceptance condition that is actually mentioned. Aim for 3-8
requirements when the source contains that many distinct details; do not invent
requirements merely to reach a count. Preserve uncertainty as unresolved_details.
category must be one of visual_design, core_functionality, user_roles, content_assets,
payment_fulfilment, schedule, acceptance_criteria, data_integrations, security_privacy,
platform_compatibility, performance_accessibility. Use the additional technical categories
only when the client's request or project context makes them relevant. ambiguity_type must be one of none,
vague, subjective, missing, contradictory or partial.
Evidence must quote an exact substring from one supplied source segment and include its source_id. Never invent quotes,
source spans, client decisions, constraints or facts. Mark interpretations as candidates.
Client decisions supplied separately are authoritative responses, but they are not source quotations.
Do not treat visual or inferred suggestions as confirmed requirements. If uncertain,
state the uncertainty in ambiguity_type or unresolved_details."""

QUESTION_SYSTEM = """You are BriefReady's senior business analyst. Your job is to ask the
smallest number of high-value questions needed to remove uncertainty from a client's
actual project request, not to ask generic design or implementation trivia.

Return only JSON:
{ "questions": [ { "category": "...", "rationale": "...", "question": "...",
"options": ["...", "..."] } ] }.

For every supplied decision candidate:
- Base the question on the requirement and unresolved_details. It must resolve a real
  ambiguity in the client's request, not merely be related to its topic.
- Return a concise, relevance-ranked set: normally at least 3 when 3 or more distinct,
  material uncertainties exist, and up to 7 only when each extra question resolves a
  separate important uncertainty. There is no need to fill the count. Return fewer than
  3 when fewer than 3 material uncertainties genuinely exist. Never pad with generic
  or speculative questions.
- Prioritise the actual workflow, essential functionality, user roles, content/data ownership,
  integrations, privacy/security, platform constraints, performance/accessibility, deadlines
  and measurable acceptance only where they affect the described project.
  When the described project actually involves commerce, bookings, transactions or
  physical fulfilment, clarify the relevant workflow and operational handoff only if
  those details are missing. Do not assume every project is a website, marketplace,
  freelance engagement or customer-ordering system.
  Do not ask about image formats unless file-format constraints were raised.
- Do not turn vague words like "modern", "engaging" or "smooth animations" into
  implementation-specific questions. If visual direction genuinely matters, ask about
  brand feel or references.
- Do not invent features, rules, deadlines, roles, payment methods or delivery modes.
- Ask one decision per question. Options must be distinct, concise, non-technical and
  grounded in the request. Do not repeat details already stated or answered. Avoid
  near-duplicates. Explain briefly why the answer matters.
Never present model inferences as confirmed scope."""

CATEGORY_VALUES = {item.value for item in ClarificationCategory}
AMBIGUITY_UNCERTAINTY = {
    "none": 0.10, "vague": 0.65, "subjective": 0.60,
    "missing": 0.75, "contradictory": 1.0, "partial": 0.45,
}
CATEGORY_TEMPLATES = {
    "visual_design": ("What visual direction or reference should guide this part of the project?", ["Follow an existing brand or reference", "Use a new direction proposed for review", "Visual design is not important for this requirement"]),
    "core_functionality": ("What should the system or service do when this workflow is used?", ["Describe the expected outcome", "Describe the steps and expected outcome", "This behaviour is not needed"]),
    "user_roles": ("Which user groups need access, and what should each group be allowed to do?", ["One user group with the same permissions", "Separate user groups with different permissions", "Access rules are not needed for this part"]),
    "content_assets": ("What content, data or materials are required, and who will provide or maintain them?", ["The client will provide and maintain them", "The provider will create or configure them", "Use existing materials or data sources"]),
    "payment_fulfilment": ("What payment, transaction or fulfilment rules must this part of the solution support?", ["No payment or fulfilment is involved", "Use an existing payment or fulfilment service", "Requirements need to be defined with the provider"]),
    "schedule": ("Which dates or milestones are fixed, and which parts of the schedule can be adjusted?", ["A fixed completion date", "Milestones with review points", "A flexible schedule"]),
    "acceptance_criteria": ("What observable result would demonstrate that this requirement is complete and working correctly?", ["A functional checklist", "A measurable quality or performance target", "A client review and sign-off"]),
    "data_integrations": ("Which systems or data sources must exchange information, and what information should flow between them?", ["No external integration is required", "Connect to an existing system or API", "The data source and ownership need to be decided"]),
    "security_privacy": ("Does this project handle sensitive or personal information, and what access or protection rules are required?", ["Only public or non-sensitive information", "Role-based access and basic data protection", "Specific privacy, retention or compliance rules apply"]),
    "platform_compatibility": ("Which devices, operating systems, browsers or deployment environments must this work with?", ["Web browsers across desktop and mobile", "Specific devices or operating systems", "A defined hosting or deployment environment"]),
    "performance_accessibility": ("Are there measurable performance, availability or accessibility expectations for this project?", ["Standard usability and responsive behaviour", "Defined performance or availability targets", "Specific accessibility requirements"]),
}


def _normalise_string_list(value: Any) -> list[str]:
    """Coerce inconsistent LLM list fields into clean string lists."""
    if value is None:
        return []
    if isinstance(value, str):
        # The model commonly serialises list items as semicolon/newline-separated text.
        parts = value.replace("\\r", "\\n").replace(";", "\\n").split("\\n")
        return [part.strip(" -\\t") for part in parts if part.strip(" -\\t")]
    if isinstance(value, list):
        result: list[str] = []
        for item in value:
            if item is None:
                continue
            if isinstance(item, str):
                cleaned = item.strip()
                if cleaned:
                    result.append(cleaned)
            elif isinstance(item, (int, float, bool)):
                result.append(str(item))
            elif isinstance(item, dict):
                text = item.get("detail") or item.get("description") or item.get("text")
                if text:
                    result.append(str(text).strip())
        return result
    return [str(value).strip()] if str(value).strip() else []


def _verify_evidence(
    raw: dict[str, Any],
    sources: dict[str, SourceSegment],
    default_source_id: str,
) -> tuple[list[EvidenceReference], bool]:
    verified: list[EvidenceReference] = []
    had_unverified = False
    for item in raw.get("evidence", []) or []:
        # LLMs sometimes return evidence as a plain quoted string instead of
        # the documented {source_id, quote} object. Accept both safely.
        if isinstance(item, str):
            quote = item.strip()
            source_id = default_source_id
        elif isinstance(item, dict):
            quote = str(item.get("quote", "")).strip()
            source_id = str(item.get("source_id") or default_source_id)
        else:
            had_unverified = True
            continue

        segment = sources.get(source_id)
        if segment is None:
            matches = [candidate for candidate in sources.values() if quote and quote in candidate.text]
            segment = matches[0] if len(matches) == 1 else None
        if not quote or segment is None or quote not in segment.text:
            had_unverified = True
            continue
        start = segment.text.find(quote)
        verified.append(EvidenceReference(
            source_id=segment.source_id,
            source_type=segment.source_type,
            quote=quote,
            start_char=start,
            end_char=start + len(quote),
            page_number=segment.page_number,
        ))
    return verified, had_unverified


def _impact(requirement: dict[str, Any]) -> int:
    text = " ".join([
        str(requirement.get("statement", "")),
        " ".join(requirement.get("unresolved_details", []) or []),
    ]).lower()
    if any(word in text for word in (
        "payment", "security", "privacy", "personal data", "sensitive information",
        "access", "permissions", "checkout", "booking", "data source", "encryption",
        "compliance", "authentication",
    )):
        return 5
    if any(word in text for word in (
        "workflow", "integration", "api", "database", "delivery", "reporting",
        "availability", "performance", "deployment",
    )):
        return 4
    return 3


def _normalise_domain(domain: str) -> str:
    value = domain.lower().replace(" ", "_")
    if "web" in value or "website" in value:
        return "website"
    if "mobile" in value or "app" in value:
        return "mobile_app"
    if "dashboard" in value or "analytics" in value:
        return "dashboard"
    if "design" in value or "creative" in value:
        return "design_project"
    return value or "other"


def _features(req: dict[str, Any], domain: str) -> DecisionFeatures:
    ambiguity = str(req.get("ambiguity_type", "none")).lower()
    unresolved = req.get("unresolved_details", []) or []
    evidence_refs = req.get("evidence", []) or []
    evidence = bool(evidence_refs)
    ref_types = {str(item.get("source_type", "text")) for item in evidence_refs}
    reference_type = ("image" if any("image" in value or "visual" in value for value in ref_types)
                      else "document" if "pdf" in ref_types else "text" if evidence else "none")
    impact = _impact(req)
    return DecisionFeatures(
        project_domain=_normalise_domain(domain),
        requirement_category=str(req.get("category", "other")).lower().replace(" ", "_"),
        ambiguity_type=ambiguity,
        evidence_present=evidence,
        detail_state=(
            "contradictory" if ambiguity == "contradictory" else
            "vague" if ambiguity in {"vague", "subjective"} else
            "partial" if ambiguity == "partial" else
            "missing" if unresolved or ambiguity == "missing" else "complete"
        ),
        implementation_impact=impact,
        dependency_count=min(len(unresolved), 20),
        blocks_delivery=impact >= 5,
        reference_type=reference_type,
        related_decision_state="unresolved",
    )


def _priority(features: DecisionFeatures) -> float:
    impact = features.implementation_impact / 5
    uncertainty = AMBIGUITY_UNCERTAINTY.get(features.ambiguity_type, 0.5)
    dependency = min(features.dependency_count / 5, 1.0)
    blocking = 1.0 if features.blocks_delivery else 0.0
    # Prototype weights are configurable/evaluable and remain separate from classification.
    return round(0.35 * impact + 0.25 * uncertainty + 0.25 * dependency + 0.15 * blocking, 4)


class BriefReadyPipeline:
    def __init__(self, llm: HybridLLM | None = None, tree: DecisionTreeEngine | None = None):
        self.llm = llm or HybridLLM()
        self.tree = tree or DecisionTreeEngine()

    async def analyse(
        self,
        request: AnalyseRequest,
        source_segments: list[SourceSegment] | None = None,
        source_warnings: list[str] | None = None,
    ) -> AnalyseResponse:
        sources = {
            request.source_id: SourceSegment(
                source_id=request.source_id,
                source_type="text",
                text=request.request_text,
                extraction_method="direct_input",
            )
        }
        for segment in source_segments or []:
            sources[segment.source_id] = segment
        retrieved_segments, retrieval_method, retrieval_warnings = retrieve_relevant_segments(
            request.request_text + " " + " ".join(request.decision_context),
            list(source_segments or []),
            top_k=8,
        )
        selected_sources = [sources[request.source_id], *retrieved_segments]
        source_context = [
            {
                "source_id": segment.source_id,
                "source_type": segment.source_type,
                "page_number": segment.page_number,
                "extraction_method": segment.extraction_method,
                "extraction_status": segment.extraction_status,
                "text": segment.text[:12000],
            }
            for segment in selected_sources
        ]
        raw, provider = await self.llm.generate_json(
            EXTRACTION_SYSTEM,
            "PROJECT DOMAIN: " + request.project_domain +
            "\nSOURCE CONTEXT:\n" + json.dumps(source_context, ensure_ascii=False) +
            "\nCLIENT DECISIONS SO FAR:\n" + json.dumps(request.decision_context, ensure_ascii=False),
        )
        raw_requirements = raw.get("requirements", [])
        if not isinstance(raw_requirements, list):
            raw_requirements = []
        normalised_requirements: list[dict[str, Any]] = []
        for index, item in enumerate(raw_requirements, start=1):
            if not isinstance(item, dict):
                continue
            item["constraints"] = _normalise_string_list(item.get("constraints"))
            item["unresolved_details"] = _normalise_string_list(item.get("unresolved_details"))
            evidence, unverified = _verify_evidence(item, sources, request.source_id)
            item["requirement_id"] = str(item.get("requirement_id") or f"REQ-{index:03d}")
            item["evidence"] = [entry.model_dump() for entry in evidence]
            item["model_inference"] = bool(item.get("model_inference", False) or unverified or not evidence or any(ref.source_type == "visual_reference_suggestion" for ref in evidence))
            item.setdefault("status", "candidate")
            normalised_requirements.append(item)
        raw["requirements"] = normalised_requirements
        raw["summary"] = str(raw.get("summary") or "Requirements extracted from the supplied project description.")
        raw["contradictions"] = _normalise_string_list(raw.get("contradictions"))
        raw["missing_context"] = _normalise_string_list(raw.get("missing_context"))
        extraction = ExtractionResult.model_validate(raw)

        # Clarification categories are mapped from the extracted requirement itself.
        # The Decision Tree is deliberately advisory only: the current 70-row,
        # manually authored dataset is too small to decide which business question
        # should be asked. A classifier must never invent a question category.
        excluded = {
            category.value for category in (
                request.answered_categories + request.deferred_categories + request.not_applicable_categories
            )
        }
        eligible = CATEGORY_VALUES - excluded
        requirement_category_map = {
            "visual_design": "visual_design",
            "core_functionality": "core_functionality",
            "user_roles": "user_roles",
            "content_assets": "content_assets",
            "payment_fulfilment": "payment_fulfilment",
            "schedule": "schedule",
            "acceptance_criteria": "acceptance_criteria",
            "data_integrations": "data_integrations",
            "security_privacy": "security_privacy",
            "platform_compatibility": "platform_compatibility",
            "performance_accessibility": "performance_accessibility",
        }
        ranked: dict[str, dict[str, Any]] = {}
        for req in extraction.requirements:
            raw_category = str(req.category).lower().replace(" ", "_")
            category = requirement_category_map.get(raw_category)
            unresolved_details = list(req.unresolved_details or [])
            ambiguity = str(req.ambiguity_type or "none").lower()
            # Only ask about genuine uncertainty. Complete, evidenced requirements
            # are retained in the scope but do not generate filler questions.
            if not category or category not in eligible or (ambiguity == "none" and not unresolved_details):
                continue
            features = _features(req.model_dump(), request.project_domain)
            score = _priority(features)
            if ambiguity == "none" and unresolved_details:
                score = max(score, 0.35)
            current = ranked.get(category)
            if current is None or score > current["priority_score"]:
                ranked[category] = {
                    "category": category,
                    "confidence": 1.0,
                    "priority_score": score,
                    "selection_score": score,
                    "rationale": (
                        "Selected because this extracted requirement contains unresolved "
                        "details or an explicit ambiguity. Priority reflects implementation "
                        "impact, uncertainty and delivery dependencies."
                    ),
                    "requirement": req.model_dump(),
                }

        # The trained classifier is retained as an advisory diagnostic. It is not
        # allowed to override the requirement's semantic category or suppress a
        # relevant question. This avoids over-trusting a small synthetic dataset.
        ml_advisory: list[dict[str, Any]] = []
        if self.tree.ready:
            for item in ranked.values():
                try:
                    prediction = self.tree.predict(_features(item["requirement"], request.project_domain))
                    ml_advisory.append({
                        "requirement_id": item["requirement"].get("requirement_id"),
                        "requirement_category": item["category"],
                        "model_prediction": prediction.get("category"),
                        "confidence": prediction.get("confidence"),
                        "agrees_with_requirement_mapping": prediction.get("category") == item["category"],
                        "model_version": prediction.get("model_version"),
                        "role": "advisory_only",
                    })
                except Exception:
                    ml_advisory.append({
                        "requirement_id": item["requirement"].get("requirement_id"),
                        "requirement_category": item["category"],
                        "role": "advisory_only",
                        "status": "unavailable",
                    })

        ordered = sorted(ranked.values(), key=lambda item: item["priority_score"], reverse=True)
        selected = ordered[:min(request.question_budget, 7)]
        questions: list[QuestionCandidate] = []
        _question_provider = None
        if selected:
            question_context = [{
                "category": item["category"],
                "requirement": item["requirement"]["statement"],
                "unresolved_details": item["requirement"]["unresolved_details"],
                "ambiguity_type": item["requirement"]["ambiguity_type"],
                "verified_evidence": [e["quote"] for e in item["requirement"]["evidence"]],
                "priority_score": item["priority_score"],
            } for item in selected]
            try:
                generated, _question_provider = await self.llm.generate_json(
                    QUESTION_SYSTEM,
                    "ORIGINAL REQUEST:\\n" + request.request_text +
                    "\\nDECISION CANDIDATES:\\n" + json.dumps(question_context, ensure_ascii=False),
                )
                by_category = {
                    item.get("category"): item
                    for item in generated.get("questions", [])
                    if isinstance(item, dict) and item.get("category") in eligible
                }
            except Exception:
                by_category = {}

            for item in selected:
                category = item["category"]
                draft = by_category.get(category)
                # A successful LLM response may omit a candidate to indicate that
                # it is not worth asking. Only use a fallback after provider failure.
                if _question_provider and not isinstance(draft, dict):
                    continue
                fallback_question, fallback_options = CATEGORY_TEMPLATES[category]
                draft = draft if isinstance(draft, dict) else {}
                question_text = str(draft.get("question") or fallback_question).strip()
                options = draft.get("options") or fallback_options
                options = [str(value).strip() for value in options if str(value).strip()] if isinstance(options, list) else []
                if not question_text or len(options) < 2:
                    continue
                # Reject generic model output that does not refer to the actual
                # requirement or its missing details; fall back to a category prompt.
                context_terms = [term.lower() for term in item["requirement"]["statement"].split() if len(term) > 5]
                if _question_provider and context_terms and not any(term in question_text.lower() for term in context_terms):
                    question_text = fallback_question
                questions.append(QuestionCandidate(
                    category=ClarificationCategory(category),
                    priority_score=item["priority_score"],
                    confidence=item["confidence"],
                    rationale=str(draft.get("rationale") or item["rationale"]),
                    question=question_text,
                    options=options[:4],
                    evidence=item["requirement"]["evidence"],
                ))

        unresolved = [ClarificationCategory(value) for value in sorted(ranked.keys())]
        return AnalyseResponse(
            provider=provider,
            extraction=extraction,
            selected_category=ClarificationCategory(selected[0]["category"]) if selected else None,
            confidence=selected[0]["confidence"] if selected else None,
            priority_score=selected[0]["priority_score"] if selected else None,
            questions=questions,
            unresolved_categories=unresolved,
            model_status="ready" if questions else "no_material_questions",
            source_warnings=(source_warnings or []) + retrieval_warnings,
            retrieval_method=retrieval_method,
            ml_advisory=ml_advisory,
        )
