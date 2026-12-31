from __future__ import annotations
from enum import Enum
from pydantic import BaseModel, Field, ConfigDict

class ClarificationCategory(str, Enum):
    VISUAL_DESIGN = "visual_design"
    CORE_FUNCTIONALITY = "core_functionality"
    USER_ROLES = "user_roles"
    CONTENT_ASSETS = "content_assets"
    PAYMENT_FULFILMENT = "payment_fulfilment"
    SCHEDULE = "schedule"
    ACCEPTANCE_CRITERIA = "acceptance_criteria"
    DATA_INTEGRATIONS = "data_integrations"
    SECURITY_PRIVACY = "security_privacy"
    PLATFORM_COMPATIBILITY = "platform_compatibility"
    PERFORMANCE_ACCESSIBILITY = "performance_accessibility"

class EvidenceReference(BaseModel):
    source_id: str
    source_type: str = "text"
    quote: str = Field(min_length=1, max_length=1000)
    start_char: int | None = None
    end_char: int | None = None
    page_number: int | None = None

class RequirementCandidate(BaseModel):
    requirement_id: str
    statement: str = Field(min_length=3, max_length=1500)
    category: str
    actor: str | None = None
    action: str | None = None
    constraints: list[str] = Field(default_factory=list)
    ambiguity_type: str = "none"
    unresolved_details: list[str] = Field(default_factory=list)
    status: str = "candidate"
    evidence: list[EvidenceReference] = Field(default_factory=list)
    model_inference: bool = False

class SourceSegment(BaseModel):
    source_id: str
    source_type: str
    text: str
    page_number: int | None = None
    extraction_method: str
    extraction_status: str = "success"

class ExtractionResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str
    requirements: list[RequirementCandidate]
    contradictions: list[str] = Field(default_factory=list)
    missing_context: list[str] = Field(default_factory=list)

class DecisionFeatures(BaseModel):
    project_domain: str = "other"
    requirement_category: str = "other"
    ambiguity_type: str = "none"
    evidence_present: bool = False
    detail_state: str = "missing"
    implementation_impact: int = Field(default=3, ge=1, le=5)
    dependency_count: int = Field(default=0, ge=0, le=20)
    blocks_delivery: bool = False
    reference_type: str = "none"
    related_decision_state: str = "unresolved"

class QuestionCandidate(BaseModel):
    category: ClarificationCategory
    priority_score: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    rationale: str
    question: str
    options: list[str] = Field(default_factory=list)
    evidence: list[EvidenceReference] = Field(default_factory=list)
    allows_free_text: bool = True
    allows_defer: bool = True

class AnalyseRequest(BaseModel):
    project_domain: str = "other"
    request_text: str = Field(min_length=10, max_length=20000)
    source_id: str = "request-text"
    decision_context: list[str] = Field(default_factory=list)
    answered_categories: list[ClarificationCategory] = Field(default_factory=list)
    deferred_categories: list[ClarificationCategory] = Field(default_factory=list)
    not_applicable_categories: list[ClarificationCategory] = Field(default_factory=list)
    question_budget: int = Field(default=7, ge=1, le=7)

class AnalyseResponse(BaseModel):
    provider: str
    extraction: ExtractionResult
    selected_category: ClarificationCategory | None
    confidence: float | None
    priority_score: float | None
    questions: list[QuestionCandidate]
    unresolved_categories: list[ClarificationCategory]
    model_status: str
    analysis_id: int | None = None
    source_warnings: list[str] = Field(default_factory=list)
    retrieval_method: str = "all_short_sources"
    ml_advisory: list[dict] = Field(default_factory=list)
