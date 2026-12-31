"""Lightweight local ONNX embedding client for intfloat/multilingual-e5-small (INT8).

Loads Xenova/multilingual-e5-small quantized ONNX directly via onnxruntime + tokenizers
with zero PyTorch dependency. Enforces E5 'query: ' / 'passage: ' prefixes by API design.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Sequence

import numpy as np

from shelf_aware.config import settings
from shelf_aware.constants import EMBEDDING_CACHE_DIR

logger = logging.getLogger(__name__)


class EmbeddingClient:
    """Direct ONNX Runtime wrapper for multilingual-e5-small (384-dim, L2-normalized)."""

    def __init__(
        self,
        repo_id: str | None = None,
        onnx_file: str | None = None,
        cache_dir: Path | None = None,
        num_threads: int | None = None,
    ):
        self.repo_id = repo_id or settings.EMBEDDING_MODEL
        self.onnx_file = onnx_file or settings.EMBEDDING_ONNX_FILE
        self.version = settings.EMBEDDING_VERSION
        self.dim = settings.EMBEDDING_DIM
        self.cache_dir = Path(cache_dir or EMBEDDING_CACHE_DIR)
        self.num_threads = num_threads or settings.EMBEDDING_THREADS

        self._session = None
        self._tokenizer = None
        self._input_names: set[str] = set()

    def _ensure_loaded(self) -> None:
        if self._session is not None and self._tokenizer is not None:
            return

        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        self.cache_dir.mkdir(parents=True, exist_ok=True)
        logger.info(f"Loading ONNX embedding model: {self.repo_id} ({self.onnx_file})")

        model_path = hf_hub_download(
            repo_id=self.repo_id,
            filename=self.onnx_file,
            cache_dir=str(self.cache_dir),
        )
        tokenizer_path = hf_hub_download(
            repo_id=self.repo_id,
            filename="tokenizer.json",
            cache_dir=str(self.cache_dir),
        )

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = max(1, int(self.num_threads))
        sess_opts.inter_op_num_threads = 1
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL

        self._session = ort.InferenceSession(
            model_path,
            sess_options=sess_opts,
            providers=["CPUExecutionProvider"],
        )
        self._input_names = {inp.name for inp in self._session.get_inputs()}

        tokenizer = Tokenizer.from_file(tokenizer_path)
        tokenizer.enable_truncation(max_length=256)
        tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        self._tokenizer = tokenizer
        logger.info(f"ONNX embedding model loaded (dim={self.dim}, inputs={sorted(self._input_names)})")

    def _encode_prefixed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)

        self._ensure_loaded()
        assert self._session is not None and self._tokenizer is not None

        encodings = self._tokenizer.encode_batch(list(texts))
        input_ids = np.array([e.ids for e in encodings], dtype=np.int64)
        attention_mask = np.array([e.attention_mask for e in encodings], dtype=np.int64)

        feeds: dict[str, np.ndarray] = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }
        if "token_type_ids" in self._input_names:
            feeds["token_type_ids"] = np.zeros_like(input_ids, dtype=np.int64)

        outputs = self._session.run(None, feeds)
        token_embeddings = np.asarray(outputs[0], dtype=np.float32)

        # Mean pooling weighted by attention mask
        mask_expanded = attention_mask[:, :, np.newaxis].astype(np.float32)
        summed = np.sum(token_embeddings * mask_expanded, axis=1)
        counts = np.clip(mask_expanded.sum(axis=1), a_min=1e-9, a_max=None)
        pooled = summed / counts

        # L2 normalization
        norms = np.linalg.norm(pooled, axis=1, keepdims=True)
        normalized = pooled / np.clip(norms, a_min=1e-12, a_max=None)
        return normalized.astype(np.float32)

    def embed_query(self, text: str) -> np.ndarray:
        """Encode a search query with mandatory E5 'query: ' prefix."""
        cleaned = (text or "").strip()
        prefixed = cleaned if cleaned.startswith("query: ") else f"query: {cleaned}"
        return self._encode_prefixed([prefixed])[0]

    def embed_passages(self, texts: Sequence[str]) -> np.ndarray:
        """Encode inventory/annotation passages with mandatory E5 'passage: ' prefix."""
        prefixed = [
            (t.strip() if t.strip().startswith("passage: ") else f"passage: {t.strip()}")
            for t in texts
        ]
        return self._encode_prefixed(prefixed)

    @staticmethod
    def to_blob(vec: np.ndarray) -> bytes:
        return np.asarray(vec, dtype=np.float32).tobytes()

    @staticmethod
    def from_blob(blob: bytes | None, dim: int = 384) -> np.ndarray | None:
        if not blob:
            return None
        arr = np.frombuffer(blob, dtype=np.float32)
        if arr.shape[0] != dim:
            return None
        return arr
