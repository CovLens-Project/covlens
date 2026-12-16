"""Embedder interface, fake embedder and the bge-m3 ONNX embedder (02 §6, D-13).

Only the worker loads the real model. CI and local runs use `FakeEmbedder`, which has the
same interface and gives fixed hash vectors. Logs carry counts only, never text.
"""

import hashlib
import logging
import math
import re
import struct
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Protocol

from covlens.settings import Settings

logger = logging.getLogger("covlens.search.embedder")

EMBEDDING_DIM = 1024
MAX_TOKENS = 512
# CLS and EOS are added around the content tokens by the real tokenizer.
SPECIAL_TOKENS = 2

TokenSpan = tuple[int, int]


class Embedder(Protocol):
    dim: int
    max_tokens: int
    reserved_tokens: int

    def token_spans(self, text: str) -> list[TokenSpan]:
        """Character span of each content token (no special tokens)."""
        ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """Unit-length vectors. bge-m3 needs no query/document prefix, so one method serves both."""
        ...


def count_tokens(embedder: Embedder, text: str) -> int:
    return len(embedder.token_spans(text))


def content_budget(embedder: Embedder) -> int:
    """Content tokens that fit in one chunk once special tokens are added."""
    return embedder.max_tokens - embedder.reserved_tokens


def _normalize(vec: Sequence[float]) -> list[float]:
    norm = math.sqrt(sum(x * x for x in vec))
    if norm == 0.0:
        raise ValueError("cannot normalize a zero vector")
    return [x / norm for x in vec]


class FakeEmbedder:
    """Deterministic hash vectors. Same text gives the same vector; no external packages."""

    def __init__(self, dim: int = EMBEDDING_DIM, max_tokens: int = MAX_TOKENS) -> None:
        self.dim = dim
        self.max_tokens = max_tokens
        self.reserved_tokens = SPECIAL_TOKENS

    def token_spans(self, text: str) -> list[TokenSpan]:
        return [m.span() for m in re.finditer(r"\S+", text)]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        raw = hashlib.shake_256(text.encode("utf-8")).digest(4 * self.dim)
        ints = struct.unpack(f"<{self.dim}I", raw)
        return _normalize([i / 2**32 - 0.5 for i in ints])


class BgeM3OnnxEmbedder:
    """bge-m3 dense embedding from an ONNX export.

    Dense vector = last hidden state at the CLS position, L2-normalized (BGE-M3 paper
    arXiv:2402.03216 §3 and FlagEmbedding `BGEM3FlagModel` dense_embedding, which uses
    `last_hidden_state[:, 0]` then `normalize`). Some exports already output the
    pooled vector (`dense_vecs`); both shapes are handled. Not verified against a real
    model in this repository's CI (the model is not available there).
    """

    def __init__(
        self,
        model_dir: str | Path,
        max_tokens: int = MAX_TOKENS,
        *,
        tokenizer_factory: Callable[[Path], Any] | None = None,
        session: Any | None = None,
    ) -> None:
        """`tokenizer_factory` and `session` exist so tests can inject fakes without the model."""
        directory = Path(model_dir)
        tokenizer_path = directory / "tokenizer.json"
        onnx_files = sorted(directory.glob("*.onnx"))
        needs_files = tokenizer_factory is None or session is None
        if needs_files and (not tokenizer_path.is_file() or not onnx_files):
            raise FileNotFoundError(
                f"bge-m3 model directory must hold tokenizer.json and .onnx file: {directory}"
            )
        if tokenizer_factory is None:
            # Imported here because CI installs only `--extra dev` (no onnxruntime/tokenizers).
            from tokenizers import Tokenizer  # type: ignore[import-untyped,import-not-found,unused-ignore]

            def tokenizer_factory(path: Path) -> Any:
                return Tokenizer.from_file(str(path))

        if session is None:
            import onnxruntime as ort  # type: ignore[import-untyped,import-not-found,unused-ignore]

            session = ort.InferenceSession(str(onnx_files[0]), providers=["CPUExecutionProvider"])
            logger.info("loaded bge-m3 onnx model, file=%s", onnx_files[0].name)
        self.dim = EMBEDDING_DIM
        self.max_tokens = max_tokens
        self.reserved_tokens = SPECIAL_TOKENS
        # Two tokenizers on purpose: truncation is a property of the tokenizer object, and the
        # splitter must see every token while the model input must stay within max_tokens.
        self._split_tokenizer = tokenizer_factory(tokenizer_path)
        self._split_tokenizer.no_truncation()
        self._embed_tokenizer = tokenizer_factory(tokenizer_path)
        self._embed_tokenizer.enable_truncation(max_length=max_tokens)
        self._embed_tokenizer.enable_padding()
        self._session = session
        self._input_names = {i.name for i in self._session.get_inputs()}

    def token_spans(self, text: str) -> list[TokenSpan]:
        # Uses the untruncated tokenizer: chunking must see every token of a long clause.
        encoding = self._split_tokenizer.encode(text, add_special_tokens=False)
        return [
            (s, e)
            for (s, e), mask in zip(encoding.offsets, encoding.special_tokens_mask, strict=True)
            if not mask and e > s
        ]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        import numpy as np

        encodings = self._embed_tokenizer.encode_batch(list(texts))
        feeds: dict[str, Any] = {
            "input_ids": np.array([e.ids for e in encodings], dtype=np.int64),
            "attention_mask": np.array([e.attention_mask for e in encodings], dtype=np.int64),
        }
        feeds = {k: v for k, v in feeds.items() if k in self._input_names}
        outputs = self._session.run(None, feeds)
        names = [o.name for o in self._session.get_outputs()]
        picked = outputs[names.index("dense_vecs")] if "dense_vecs" in names else outputs[0]
        array = np.asarray(picked)
        if array.ndim == 3:
            array = array[:, 0, :]
        result = [_normalize(row.tolist()) for row in array]
        logger.info("embedded %d texts", len(result))
        return result


def get_embedder(settings: Settings) -> Embedder:
    if settings.bge_m3_path:
        return BgeM3OnnxEmbedder(settings.bge_m3_path)
    if settings.app_env == "prod":
        # Settings already reject this; kept so a bypassed check still cannot fall back.
        raise RuntimeError("BGE_M3_PATH is required in prod; refusing to use the fake embedder")
    return FakeEmbedder()
