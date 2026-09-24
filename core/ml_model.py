"""
ML signal model — XGBoost classifier (upgraded from RandomForest).

WHAT IT ACTUALLY IS (no hype):
  An XGBoost gradient-boosted classifier, trained on real historical
  candles. For each historical bar it computes the SAME normalised features
  the rule-based engine uses, then labels that bar by the direction of the
  forward return over the next HORIZON bars (up = 1, down = 0).

WHY XGBOOST (upgraded from RandomForest):
  - Better regularization (L1 + L2) prevents overfitting on financial data
  - Handles missing values natively (important for incomplete crypto data)
  - More precise feature importance (gain-based, not just split count)
  - Faster inference (leaf-wise growth vs level-wise)
  - Proven in multiple quant trading repos to outperform RandomForest

HOW IT GROWS:
  - On startup it pulls ~1-3 months of real history per asset and trains.
  - Every closed trade (win/loss vs predicted direction) is logged as a new
    labelled sample. After LEARN_THRESHOLD new samples, it retrains.
  - Falls back to RandomForest → Logistic Regression if XGBoost unavailable.

PERSISTENCE:
  The model is serialized with joblib. Metadata saved as JSON.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from .config import get_settings, BASE_DIR
from .signal_engine import extract_features, FEATURE_ORDER

log = logging.getLogger("quarshfx.ml")
settings = get_settings()

HORIZON = 6          # bars forward to define the label (e.g. 6 hourly bars)
LEARN_THRESHOLD = 25 # new outcome samples before an automatic retrain
MODEL_PATH = BASE_DIR / "ml_model.json"
RF_MODEL_PATH = BASE_DIR / "ml_model_rf.joblib"  # backward-compat path name

# Try XGBoost first, then RandomForest, then logistic regression
_MODEL_TYPE = "logistic"  # default fallback
try:
    from xgboost import XGBClassifier
    _MODEL_TYPE = "xgboost"
    SKLEARN_AVAILABLE = True
except ImportError:
    try:
        from sklearn.ensemble import RandomForestClassifier
        _MODEL_TYPE = "randomforest"
        SKLEARN_AVAILABLE = True
    except ImportError:
        SKLEARN_AVAILABLE = False
        log.warning("[ml] neither xgboost nor sklearn available — using logistic regression")


class MLSignalModel:
    """XGBoost classifier (with RandomForest and logistic regression fallbacks)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._model = None
        # Logistic regression fallback weights
        self.weights: np.ndarray = np.zeros(len(FEATURE_ORDER))
        self.bias: float = 0.0
        self.trained: bool = False
        self.n_samples: int = 0
        self.train_accuracy: float = 0.0
        self.holdout_accuracy: float = 0.0
        self.trained_at: str = ""
        self.outcomes: list[dict] = []
        self.training: bool = False
        self.feature_importances: dict[str, float] = {}

    # ------------------------------------------------------------------ #
    #  Prediction
    # ------------------------------------------------------------------ #
    @staticmethod
    def _sigmoid(z: np.ndarray) -> np.ndarray:
        return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))

    def predict_proba(self, features: dict[str, float]) -> float | None:
        """P(price up) in (0,1), or None if the model isn't trained."""
        if not self.trained:
            return None
        x = np.array([[features.get(k, 0.0) for k in FEATURE_ORDER]])
        if _MODEL_TYPE in ("xgboost", "randomforest") and self._model is not None:
            proba = self._model.predict_proba(x)
            if proba.shape[1] >= 2:
                return float(proba[0][1])
            return 0.5
        else:
            xf = x[0]
            return float(self._sigmoid(np.dot(self.weights, xf) + self.bias))

    # ------------------------------------------------------------------ #
    #  Training
    # ------------------------------------------------------------------ #
    def _build_dataset(self, series_map: dict[str, list[float]]) -> tuple[np.ndarray, np.ndarray]:
        """Walk each historical series, build (features, forward-label) pairs."""
        X, y = [], []
        for symbol, closes in series_map.items():
            n = len(closes)
            if n < 26 + HORIZON:
                continue
            for i in range(26, n - HORIZON):
                window = closes[:i + 1]
                feats = extract_features(window, HORIZON)
                if not feats:
                    continue
                forward_ret = (closes[i + HORIZON] - closes[i]) / closes[i]
                if abs(forward_ret) < 1e-6:
                    continue
                X.append([feats.get(k, 0.0) for k in FEATURE_ORDER])
                y.append(1 if forward_ret > 0 else 0)
        if not X:
            return np.empty((0, len(FEATURE_ORDER))), np.empty((0,))
        return np.array(X), np.array(y)

    def _fit_model(self, X: np.ndarray, y: np.ndarray) -> tuple:
        """Train XGBoost (or RandomForest fallback). Returns (accuracy, holdout)."""
        split = int(len(X) * 0.8)
        X_train, X_test = X[:split], X[split:]
        y_train, y_test = y[:split], y[split:]

        if _MODEL_TYPE == "xgboost":
            self._model = XGBClassifier(
                n_estimators=150,
                max_depth=5,
                learning_rate=0.1,
                subsample=0.8,
                colsample_bytree=0.8,
                reg_alpha=0.1,       # L1 regularization
                reg_lambda=1.0,      # L2 regularization
                min_child_weight=10,
                random_state=42,
                n_jobs=1,
                eval_metric="logloss",
            )
            self._model.fit(X_train, y_train)
            train_acc = float(self._model.score(X_train, y_train))
            holdout_acc = float(self._model.score(X_test, y_test)) if len(X_test) > 0 else train_acc
            # Feature importances (gain-based for XGBoost)
            importances = self._model.feature_importances_
            self.feature_importances = {
                FEATURE_ORDER[i]: round(float(importances[i]), 3)
                for i in range(len(FEATURE_ORDER))
            }
            # Refit on ALL data
            self._model.fit(X, y)
            final_acc = float(self._model.score(X, y))
            return final_acc, holdout_acc

        elif _MODEL_TYPE == "randomforest":
            self._model = RandomForestClassifier(
                n_estimators=100,
                max_depth=8,
                min_samples_split=20,
                min_samples_leaf=10,
                random_state=42,
                n_jobs=1,
            )
            self._model.fit(X_train, y_train)
            train_acc = float(self._model.score(X_train, y_train))
            holdout_acc = float(self._model.score(X_test, y_test)) if len(X_test) > 0 else train_acc
            importances = self._model.feature_importances_
            self.feature_importances = {
                FEATURE_ORDER[i]: round(float(importances[i]), 3)
                for i in range(len(FEATURE_ORDER))
            }
            self._model.fit(X, y)
            final_acc = float(self._model.score(X, y))
            return final_acc, holdout_acc

        return 0.0, 0.0

    def _fit_lr(self, X: np.ndarray, y: np.ndarray, epochs: int = 400,
                lr: float = 0.1, l2: float = 0.01) -> float:
        """Logistic regression fallback."""
        n, d = X.shape
        self.weights = np.zeros(d)
        self.bias = 0.0
        for _ in range(epochs):
            z = X @ self.weights + self.bias
            p = self._sigmoid(z)
            err = p - y
            grad_w = (X.T @ err) / n + l2 * self.weights
            grad_b = err.mean()
            self.weights -= lr * grad_w
            self.bias -= lr * grad_b
        preds = (self._sigmoid(X @ self.weights + self.bias) >= 0.5).astype(int)
        return float((preds == y).mean())

    def train(self, series_map: dict[str, list[float]]) -> dict:
        """Train from scratch on historical candles. Thread-safe."""
        with self._lock:
            self.training = True
            try:
                X, y = self._build_dataset(series_map)
                if len(X) < 50:
                    msg = f"insufficient training data ({len(X)} samples)"
                    log.warning("[ml] %s", msg)
                    self.training = False
                    return {"ok": False, "error": msg}

                if _MODEL_TYPE in ("xgboost", "randomforest"):
                    acc_all, acc_hold = self._fit_model(X, y)
                    log.info("[ml] %s trained on %d samples | train=%.3f holdout=%.3f",
                             _MODEL_TYPE, len(X), acc_all, acc_hold)
                else:
                    split = int(len(X) * 0.8)
                    self._fit_lr(X[:split], y[:split])
                    acc_hold = float((self._sigmoid(X[split:] @ self.weights + self.bias) >= 0.5).astype(int) == y[split:]).mean() if len(X[split:]) > 0 else 0.0
                    acc_all = self._fit_lr(X, y)
                    log.info("[ml] LogisticRegression trained on %d samples | train=%.3f holdout=%.3f",
                             len(X), acc_all, acc_hold)

                self.trained = True
                self.n_samples = len(X)
                self.train_accuracy = round(acc_all, 3)
                self.holdout_accuracy = round(acc_hold, 3)
                self.trained_at = _now_iso()
                self._save()
                return {"ok": True, "samples": len(X), "train_acc": acc_all,
                        "holdout_acc": acc_hold, "algorithm": _MODEL_TYPE}
            finally:
                self.training = False

    # ------------------------------------------------------------------ #
    #  Learning from real outcomes
    # ------------------------------------------------------------------ #
    def record_outcome(self, features: dict[str, float], won: bool) -> None:
        with self._lock:
            self.outcomes.append({**features, "label": int(won)})
            if len(self.outcomes) > 2000:
                self.outcomes = self.outcomes[-2000:]
        log.info("[ml] outcome logged (%d/%d toward retrain)",
                 len(self.outcomes), LEARN_THRESHOLD)

    def maybe_retrain_from_outcomes(self, series_map: dict[str, list[float]]) -> bool:
        if len(self.outcomes) < LEARN_THRESHOLD:
            return False
        with self._lock:
            samples = list(self.outcomes)
            self.outcomes.clear()
        X_h, y_h = [], []
        for s in samples:
            X_h.append([s.get(k, 0.0) for k in FEATURE_ORDER])
            y_h.append(s["label"])
        X, y = self._build_dataset(series_map)
        if len(X):
            X = np.vstack([X, np.array(X_h)])
            y = np.concatenate([y, np.array(y_h)])
        else:
            X, y = np.array(X_h), np.array(y_h)

        if _MODEL_TYPE in ("xgboost", "randomforest"):
            acc_all, _ = self._fit_model(X, y)
        else:
            acc_all = self._fit_lr(X, y)

        self.trained = True
        self.n_samples = len(X)
        self.train_accuracy = round(acc_all, 3)
        self.trained_at = _now_iso()
        self._save()
        log.info("[ml] RETRAINED from %d historical + %d real-outcome samples (acc=%.3f)",
                 len(X) - len(y_h), len(y_h), acc_all)
        return True

    # ------------------------------------------------------------------ #
    #  Persistence
    # ------------------------------------------------------------------ #
    def _save(self) -> None:
        try:
            MODEL_PATH.write_text(json.dumps({
                "weights": self.weights.tolist(), "bias": self.bias,
                "trained": self.trained, "n_samples": self.n_samples,
                "train_accuracy": self.train_accuracy,
                "holdout_accuracy": self.holdout_accuracy,
                "trained_at": self.trained_at,
                "algorithm": _MODEL_TYPE,
                "feature_importances": self.feature_importances,
            }))
            if _MODEL_TYPE in ("xgboost", "randomforest") and self._model is not None:
                import joblib
                joblib.dump(self._model, RF_MODEL_PATH)
        except Exception as exc:
            log.warning("[ml] save failed: %s", exc)

    def load(self) -> bool:
        try:
            if MODEL_PATH.exists():
                d = json.loads(MODEL_PATH.read_text())
                self.weights = np.array(d["weights"])
                self.bias = d["bias"]
                self.trained = d.get("trained", True)
                self.n_samples = d.get("n_samples", 0)
                self.train_accuracy = d.get("train_accuracy", 0.0)
                self.holdout_accuracy = d.get("holdout_accuracy", 0.0)
                self.trained_at = d.get("trained_at", "")
                self.feature_importances = d.get("feature_importances", {})

                if d.get("algorithm") in ("xgboost", "randomforest") and _MODEL_TYPE in ("xgboost", "randomforest"):
                    try:
                        import joblib
                        if RF_MODEL_PATH.exists():
                            self._model = joblib.load(RF_MODEL_PATH)
                            log.info("[ml] loaded %s model (%d samples, acc=%.3f)",
                                     _MODEL_TYPE, self.n_samples, self.train_accuracy)
                            return True
                    except Exception:
                        log.warning("[ml] model load failed — will retrain on next scan")

                log.info("[ml] loaded metadata (%d samples, acc=%.3f)",
                         self.n_samples, self.train_accuracy)
                return True
        except Exception as exc:
            log.warning("[ml] load failed: %s", exc)
        return False

    # ------------------------------------------------------------------ #
    #  Status for the API / dashboard
    # ------------------------------------------------------------------ #
    def status(self) -> dict:
        algo_names = {
            "xgboost": "xgboost (gradient boosting)",
            "randomforest": "randomforest (sklearn)",
            "logistic": "logistic regression (numpy, L2)",
        }
        return {
            "trained": self.trained,
            "training_now": self.training,
            "algorithm": algo_names.get(_MODEL_TYPE, _MODEL_TYPE),
            "features": FEATURE_ORDER,
            "n_samples": self.n_samples,
            "train_accuracy": self.train_accuracy,
            "holdout_accuracy": self.holdout_accuracy,
            "horizon_bars": HORIZON,
            "outcomes_buffered": len(self.outcomes),
            "retrain_threshold": LEARN_THRESHOLD,
            "trained_at": self.trained_at,
            "feature_importances": self.feature_importances if self.trained else {},
            "weights": {k: round(float(w), 3) for k, w in zip(FEATURE_ORDER, self.weights)}
                       if (self.trained and _MODEL_TYPE == "logistic") else {},
        }


def _now_iso() -> str:
    import datetime as _dt
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


ml_model = MLSignalModel()


async def train_async(series_map: dict[str, list[float]] | None = None) -> dict:
    """Train (or retrain) the model off the event loop thread."""
    if series_map is None:
        from .data_engine import fetch_training_data
        series_map = await fetch_training_data()
    return await asyncio.to_thread(ml_model.train, series_map)
