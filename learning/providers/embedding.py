"""文档和问题共享同一编码器标识。默认词元向量离线运行，可显式配置稠密语义模型。"""

import os
from collections.abc import Sequence
from functools import lru_cache
from hashlib import blake2b
from typing import Protocol

import numpy as np

from learning.text import counts

from .remote import Endpoint, ProviderError


class Encoder(Protocol):
    name: str

    def encode(self, texts: Sequence[str], timeout: float) -> list[np.ndarray]: ...


def normalize(vector: np.ndarray) -> np.ndarray:
    if vector.ndim != 1 or not 1 <= len(vector) <= 16_384 or not np.all(np.isfinite(vector)):
        raise ProviderError("INVALID_VECTOR")
    norm = float(np.linalg.norm(vector))
    if not np.isfinite(norm) or norm <= 0:
        raise ProviderError("INVALID_VECTOR")
    return (vector / norm).astype("<f4", copy=False)


@lru_cache(maxsize=32_768)
def _feature(term: str) -> tuple[int, int]:
    digest = int.from_bytes(blake2b(term.encode(), digest_size=4).digest(), "little")
    return digest % 512, (1 if digest & 512 else -1)


class LocalEncoder:
    """有符号特征哈希与对数词频。只测量词汇相似性，不宣称语义推断。"""

    name = "local:word-cjk2-512-v1"

    def encode(self, texts: Sequence[str], timeout: float = 2) -> list[np.ndarray]:
        vectors = []
        for text in texts:
            vector = np.zeros(512, dtype="<f4")
            for term, n in counts(text).items():
                index, sign = _feature(term)
                vector[index] += sign * (1 + np.log(n))
            if not vector.any():
                # 符号组成的公式也可保留并定位，检索须另有字词证据。
                vector[_feature(text)[0]] = 1
            vectors.append(normalize(vector))
        return vectors


class ModelEncoder:
    def __init__(self, endpoint: Endpoint, model: str):
        self.endpoint, self.model = endpoint, model
        self.name = f"model:{model}:mean-v1"

    def _batch(self, texts: list[str], timeout: float) -> list[np.ndarray]:
        if not self.model:
            raise ProviderError("MODEL_UNAVAILABLE")
        data = self.endpoint.post({"model": self.model, "input": texts}, timeout)
        try:
            rows = sorted(data["data"], key=lambda r: r["index"])
            if [r["index"] for r in rows] != list(range(len(texts))):
                raise ProviderError("INVALID_VECTOR")
            return [normalize(np.asarray(r["embedding"], dtype="<f4")) for r in rows]
        except (KeyError, TypeError, ValueError, OverflowError):
            raise ProviderError("INVALID_VECTOR") from None

    def encode(self, texts: Sequence[str], timeout: float = 15) -> list[np.ndarray]:
        # 向量服务的 token 上限独立于原文引用位置，同一片段分批编码后按长度加权。
        self.endpoint.validate()
        pieces: list[str] = []
        parents: list[int] = []
        for index, text in enumerate(texts):
            cleaned = self.endpoint.clean(text)
            for start in range(0, len(cleaned), 400):
                pieces.append(cleaned[start : start + 400])
                parents.append(index)
        totals: dict[int, np.ndarray] = {}
        dimension = None
        for offset in range(0, len(pieces), 8):
            vectors = self._batch(pieces[offset : offset + 8], timeout)
            for position, vector in enumerate(vectors, start=offset):
                if dimension is not None and len(vector) != dimension:
                    raise ProviderError("INVALID_VECTOR")
                dimension = len(vector)
                parent = parents[position]
                weighted = vector * len(pieces[position])
                totals[parent] = totals[parent] + weighted if parent in totals else weighted
        if len(totals) != len(texts):
            raise ProviderError("INVALID_VECTOR")
        return [normalize(totals[index]) for index in range(len(texts))]


def create_encoder() -> Encoder:
    if os.getenv("MP_EMBED_BASE_URL") or os.getenv("MP_EMBED_MODEL"):
        return ModelEncoder(
            Endpoint.from_env("EMBED", "/embeddings"), os.getenv("MP_EMBED_MODEL", "").strip()
        )
    return LocalEncoder()
