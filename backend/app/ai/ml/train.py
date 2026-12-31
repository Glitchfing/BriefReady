from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.metrics import (
    accuracy_score, balanced_accuracy_score, classification_report,
    confusion_matrix, f1_score,
)
from sklearn.model_selection import GridSearchCV, StratifiedKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeClassifier, export_text

from .decision_tree import CATEGORICAL, NUMERIC, FEATURE_COLUMNS

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "data" / "clarification_scenarios.csv"
ARTIFACT_DIR = ROOT / "artifacts"
ARTIFACT = ARTIFACT_DIR / "decision_tree.joblib"
METRICS = ARTIFACT_DIR / "evaluation.json"
TARGET, GROUP = "target_category", "scenario_group"


def main() -> None:
    data = pd.read_csv(DATASET)
    required = set(FEATURE_COLUMNS + [TARGET])
    missing = required - set(data.columns)
    if missing:
        raise ValueError(f"Dataset missing columns: {sorted(missing)}")
    if data[list(required)].isnull().any().any():
        raise ValueError("Null values found in required training columns.")

    counts = data[TARGET].value_counts()
    if len(counts) != 7 or int(counts.min()) < 5:
        raise ValueError("Need at least five labelled rows for each of seven classes.")

    X, y = data[FEATURE_COLUMNS], data[TARGET]
    # scenario_group currently contains one unique identifier per row, not repeated
    # independent source groups. StratifiedKFold is more honest than claiming
    # grouped leakage protection that this dataset cannot provide.
    outer = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    train_idx, test_idx = next(outer.split(X, y))
    X_train, X_test = X.iloc[train_idx], X.iloc[test_idx]
    y_train, y_test = y.iloc[train_idx], y.iloc[test_idx]

    pipeline = Pipeline([
        ("preprocess", ColumnTransformer([
            ("categorical", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
            ("numeric", "passthrough", NUMERIC),
        ])),
        ("classifier", DecisionTreeClassifier(class_weight="balanced", random_state=42)),
    ])
    inner = StratifiedKFold(n_splits=3, shuffle=True, random_state=21)
    search = GridSearchCV(
        pipeline,
        {
            "classifier__max_depth": [3, 4, 5, 6, None],
            "classifier__min_samples_leaf": [1, 2, 3],
            "classifier__min_samples_split": [2, 4, 6],
        },
        scoring="f1_macro",
        cv=inner,
        n_jobs=-1,
        refit=True,
    )
    search.fit(X_train, y_train)
    predictions = search.predict(X_test)
    labels = sorted(y.unique())

    baseline = DummyClassifier(strategy="most_frequent")
    baseline.fit(X_train, y_train)
    baseline_predictions = baseline.predict(X_test)

    feature_names = search.best_estimator_.named_steps["preprocess"].get_feature_names_out()
    classifier = search.best_estimator_.named_steps["classifier"]
    feature_importance = sorted(
        [
            {"feature": str(name), "importance": float(value)}
            for name, value in zip(feature_names, classifier.feature_importances_)
        ],
        key=lambda item: item["importance"],
        reverse=True,
    )

    metrics = {
        "model_version": "briefready-decision-tree-v1",
        "trained_at_utc": datetime.now(timezone.utc).isoformat(),
        "dataset": DATASET.name,
        "dataset_rows": int(len(data)),
        "scenario_groups": int(data[GROUP].nunique()) if GROUP in data.columns else None,
        "target_class_counts": {str(k): int(v) for k, v in y.value_counts().items()},
        "split": "StratifiedKFold; held-out rows (scenario_group is unique per row, so no group-level leakage claim)",
        "best_parameters": search.best_params_,
        "cross_validation_macro_f1": float(search.best_score_),
        "held_out_accuracy": float(accuracy_score(y_test, predictions)),
        "held_out_macro_f1": float(f1_score(y_test, predictions, average="macro", zero_division=0)),
        "held_out_balanced_accuracy": float(balanced_accuracy_score(y_test, predictions)),
        "frequency_baseline": {
            "strategy": "most_frequent",
            "held_out_accuracy": float(accuracy_score(y_test, baseline_predictions)),
            "held_out_macro_f1": float(f1_score(y_test, baseline_predictions, average="macro", zero_division=0)),
            "held_out_balanced_accuracy": float(balanced_accuracy_score(y_test, baseline_predictions)),
        },
        "feature_importance": feature_importance,
        "learned_tree_rules": export_text(
            classifier, feature_names=list(feature_names), max_depth=6
        ),
        "classification_report": classification_report(
            y_test, predictions, labels=labels, output_dict=True, zero_division=0
        ),
        "confusion_matrix_labels": labels,
        "confusion_matrix": confusion_matrix(y_test, predictions, labels=labels).tolist(),
        "data_disclosure": (
            "Initial manually authored scenario dataset for prototype validation; "
            "not production user data and not evidence of production generalisation."
        ),
    }

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "pipeline": search.best_estimator_,
            "metadata": {
                "model_version": metrics["model_version"],
                "target_classes": labels,
                "data_disclosure": metrics["data_disclosure"],
            },
        },
        ARTIFACT,
    )
    METRICS.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print(json.dumps({
        "artifact": str(ARTIFACT),
        "metrics": str(METRICS),
        "held_out_macro_f1": metrics["held_out_macro_f1"],
        "held_out_balanced_accuracy": metrics["held_out_balanced_accuracy"],
        "frequency_baseline": metrics["frequency_baseline"],
        "best_parameters": metrics["best_parameters"],
        "data_disclosure": metrics["data_disclosure"],
    }, indent=2))


if __name__ == "__main__":
    main()
