from __future__ import annotations
import os
from pathlib import Path
from typing import Any
import joblib
import pandas as pd
from ..schemas import DecisionFeatures

BASE_DIR = Path(__file__).resolve().parent
MODEL_PATH = Path(os.getenv("BRIEFREADY_TREE_MODEL", BASE_DIR / "artifacts" / "decision_tree.joblib"))
CATEGORICAL = ["project_domain", "requirement_category", "ambiguity_type", "detail_state", "reference_type", "related_decision_state"]
NUMERIC = ["evidence_present", "implementation_impact", "dependency_count", "blocks_delivery"]
FEATURE_COLUMNS = CATEGORICAL + NUMERIC

class DecisionTreeEngine:
    """Optional advisory classifier; it cannot select, suppress or approve requirements."""
    def __init__(self, model_path: Path = MODEL_PATH):
        self.model_path = Path(model_path)
        self.pipeline = None
        self.metadata: dict[str, Any] = {}
        self.load()

    def load(self) -> bool:
        if not self.model_path.is_file():
            self.pipeline, self.metadata = None, {}
            return False
        try:
            artifact = joblib.load(self.model_path)
            self.pipeline = artifact["pipeline"]
            self.metadata = artifact.get("metadata", {})
            return True
        except Exception:
            # The classifier is optional. A missing or incompatible artifact must
            # not prevent the evidence-grounded LLM workflow from starting.
            self.pipeline, self.metadata = None, {}
            return False

    @property
    def ready(self) -> bool:
        return self.pipeline is not None

    def predict(self, features: DecisionFeatures) -> dict[str, Any]:
        if not self.ready:
            raise RuntimeError("Decision Tree is not trained. Run: python -m app.ai.ml.train")
        row = features.model_dump()
        frame = pd.DataFrame([{key: row[key] for key in FEATURE_COLUMNS}])
        probabilities = self.pipeline.predict_proba(frame)[0]
        ranked = sorted(
            [{"category": label, "confidence": float(prob)}
             for label, prob in zip(self.pipeline.classes_, probabilities)],
            key=lambda item: item["confidence"], reverse=True,
        )
        return {
            "category": ranked[0]["category"],
            "confidence": ranked[0]["confidence"],
            "ranked": ranked,
            "model_version": self.metadata.get("model_version", "unversioned"),
        }
