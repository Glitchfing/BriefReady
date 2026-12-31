import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.ai.pipeline import _features, _normalise_domain, _priority, _verify_evidence
from app.ai.schemas import DecisionFeatures, SourceSegment
from app.ai.ml.decision_tree import DecisionTreeEngine


def test_evidence_verification_accepts_only_exact_source_quotes():
    source = "Customers can browse products and place orders online."
    segment = SourceSegment(source_id="source-1", source_type="text", text=source, extraction_method="test")
    verified, unverified = _verify_evidence(
        {"evidence": [{"source_id": "source-1", "quote": "place orders online"}]},
        {"source-1": segment},
        "source-1",
    )
    assert unverified is False
    assert len(verified) == 1
    assert source[verified[0].start_char:verified[0].end_char] == verified[0].quote


def test_evidence_verification_discards_invented_quotes():
    segment = SourceSegment(source_id="source-1", source_type="text", text="Customers can browse products.", extraction_method="test")
    verified, unverified = _verify_evidence(
        {"evidence": [{"source_id": "source-1", "quote": "supports cryptocurrency payments"}]},
        {"source-1": segment},
        "source-1",
    )
    assert verified == []
    assert unverified is True


def test_priority_score_is_bounded_and_blocking_increases_priority():
    low = DecisionFeatures(
        ambiguity_type="none", implementation_impact=1,
        dependency_count=0, blocks_delivery=False,
    )
    high = DecisionFeatures(
        ambiguity_type="contradictory", implementation_impact=5,
        dependency_count=5, blocks_delivery=True,
    )
    assert 0 <= _priority(low) <= 1
    assert 0 <= _priority(high) <= 1
    assert _priority(high) > _priority(low)


def test_feature_builder_preserves_unresolved_state():
    features = _features({
        "category": "core_functionality",
        "ambiguity_type": "missing",
        "unresolved_details": ["checkout flow", "payment method"],
        "evidence": [],
        "statement": "Customers can order online",
    }, "website")
    assert features.project_domain == "website"
    assert features.detail_state == "missing"
    assert features.dependency_count == 2
    assert features.evidence_present is False


def test_untrained_tree_fails_explicitly(tmp_path):
    engine = DecisionTreeEngine(tmp_path / "not-trained.joblib")
    assert engine.ready is False
    try:
        engine.predict(DecisionFeatures())
    except RuntimeError as exc:
        assert "Decision Tree is not trained" in str(exc)
    else:
        raise AssertionError("Untrained model must not silently fall back to a fake prediction")


def test_training_dataset_has_seven_documented_classes():
    import csv
    dataset = BACKEND / "app" / "ai" / "ml" / "data" / "clarification_scenarios.csv"
    with dataset.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) >= 35
    assert len({row["target_category"] for row in rows}) == 7
    assert len({row["scenario_group"] for row in rows}) == len(rows)


def test_domain_normalisation_matches_training_vocabulary():
    assert _normalise_domain("Website development") == "website"
    assert _normalise_domain("Mobile application") == "mobile_app"
    assert _normalise_domain("Data & analytics") == "dashboard"


def test_visual_reference_evidence_retains_visual_provenance():
    segment = SourceSegment(source_id="image-visual", source_type="visual_reference_suggestion", text="A centered hero section with a dark navigation bar.", extraction_method="gemini_multimodal", extraction_status="suggestion")
    verified, unverified = _verify_evidence(
        {"evidence": [{"source_id": "image-visual", "quote": "centered hero section"}]},
        {"image-visual": segment},
        "request-text",
    )
    assert unverified is False
    assert verified[0].source_type == "visual_reference_suggestion"


def test_image_ingestion_degrades_gracefully_without_cloud_credentials(tmp_path, monkeypatch):
    from app.ai.ingestion import extract_source_file
    image = tmp_path / "reference.png"
    image.write_bytes(b"not-a-real-image-but-credentials-are-checked-first")
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    segments, warnings = extract_source_file(image, "image-1", "image/png")
    assert segments == []
    assert len(warnings) == 1


def test_long_source_retrieval_uses_top_k_lexical_fallback_without_gemini(monkeypatch):
    from app.ai.retrieval import retrieve_relevant_segments
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    segments = [
        SourceSegment(source_id=f"src-{i}", source_type="pdf", text=text, page_number=i + 1, extraction_method="pymupdf")
        for i, text in enumerate([
            "Typography and color palette guide the visual design system.",
            "Payment gateway configuration and checkout transactions.",
            "User roles and administrator permissions.",
            "Project timeline and milestone delivery dates.",
            "Acceptance tests and measurable performance criteria.",
        ])
    ]
    selected, method, warnings = retrieve_relevant_segments("payment gateway checkout", segments, top_k=2)
    assert method == "tfidf_cosine_fallback"
    assert selected[0].source_id == "src-1"
    assert len(selected) <= 2



def test_questions_are_requirement_grounded_and_do_not_require_a_trained_tree():
    import asyncio
    from app.ai.pipeline import BriefReadyPipeline
    from app.ai.schemas import AnalyseRequest

    class FakeLLM:
        async def generate_json(self, system, user):
            if "requirement-analysis component" in system:
                return ({
                    "summary": "A site with a contact form and a specified visual direction.",
                    "requirements": [
                        {
                            "requirement_id": "REQ-001",
                            "statement": "Visitors can submit a contact form.",
                            "category": "core_functionality",
                            "ambiguity_type": "missing",
                            "unresolved_details": ["Where should form messages be delivered?"],
                            "constraints": [],
                            "evidence": [{"source_id": "brief", "quote": "contact form"}],
                            "status": "candidate",
                        },
                        {
                            "requirement_id": "REQ-002",
                            "statement": "Use the supplied blue brand palette.",
                            "category": "visual_design",
                            "ambiguity_type": "none",
                            "unresolved_details": [],
                            "constraints": [],
                            "evidence": [{"source_id": "brief", "quote": "blue brand palette"}],
                            "status": "candidate",
                        },
                    ],
                    "contradictions": [],
                    "missing_context": [],
                }, "fake")
            return ({
                "questions": [{
                    "category": "core_functionality",
                    "question": "Where should contact form messages be delivered?",
                    "rationale": "The destination determines the required workflow.",
                    "options": ["Email inbox", "Project dashboard", "Both"],
                }]
            }, "fake")

    class UntrainedTree:
        ready = False

    result = asyncio.run(BriefReadyPipeline(llm=FakeLLM(), tree=UntrainedTree()).analyse(
        AnalyseRequest(
            project_domain="website",
            request_text="Build a site with a contact form and blue brand palette.",
            source_id="brief",
            question_budget=7,
        )
    ))
    assert len(result.questions) == 1
    assert result.questions[0].category.value == "core_functionality"
    assert "contact form" in result.questions[0].question.lower()
    assert result.model_status == "ready"


def test_digital_pdf_extraction_does_not_require_ocr(tmp_path, monkeypatch):
    import fitz
    from app.ai.ingestion import extract_source_file

    path = tmp_path / "digital-brief.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Build a website with a searchable contact form and project dashboard.")
    document.save(path)
    document.close()

    def ocr_must_not_run(_image):
        raise AssertionError("OCR should not run for a searchable digital PDF.")

    monkeypatch.setattr("app.ai.ingestion._vision_text", ocr_must_not_run)
    segments, warnings = extract_source_file(path, "digital-brief", "application/pdf")
    assert any("searchable contact form" in segment.text for segment in segments)
    assert all(segment.extraction_method == "pymupdf" for segment in segments)
    assert warnings == []
