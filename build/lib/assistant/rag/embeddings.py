"""Embedding backends.

- ``hashing`` (default): dependency-free feature-hashed word + char-trigram vectors. Lets the
  whole project, tests and CI run offline. Swap for a neural model for real semantic recall.
- ``sentence_transformers``: local model (default all-MiniLM-L6-v2).
- ``openai`` / ``bedrock``: hosted embedding APIs.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod

import numpy as np

from assistant.config import Settings
from assistant.rag.text import tokenize


class Embedder(ABC):
    dim: int
    name: str

    @abstractmethod
    def embed(self, texts: list[str]) -> np.ndarray: ...


class HashingEmbedder(Embedder):
    def __init__(self, dim: int = 512):
        self.dim, self.name = dim, f"hashing-{dim}"

    def _idx(self, feat: str) -> tuple[int, float]:
        h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "little")
        return h % self.dim, (1.0 if (h >> 63) & 1 else -1.0)

    def embed(self, texts):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, t in enumerate(texts):
            toks = tokenize(t)
            feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
            for tok in toks:
                padded = f"#{tok}#"
                feats += [padded[j : j + 3] for j in range(len(padded) - 2)]
            for f in feats:
                j, sign = self._idx(f)
                out[i, j] += sign
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


class SentenceTransformerEmbedder(Embedder):
    def __init__(self, model: str = ""):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model or "sentence-transformers/all-MiniLM-L6-v2")
        self.dim = self.model.get_sentence_embedding_dimension()
        self.name = f"st-{model or 'all-MiniLM-L6-v2'}"

    def embed(self, texts):
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


class OpenAIEmbedder(Embedder):
    def __init__(self, s: Settings):
        from openai import OpenAI

        self.client = OpenAI(api_key=s.openai_api_key or None)
        self.model = s.embedding_model or "text-embedding-3-small"
        self.dim, self.name = 1536, f"openai-{self.model}"

    def embed(self, texts):
        r = self.client.embeddings.create(model=self.model, input=texts)
        v = np.asarray([d.embedding for d in r.data], dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)


class BedrockEmbedder(Embedder):
    def __init__(self, s: Settings):
        import boto3

        self.client = boto3.client("bedrock-runtime", region_name=s.aws_region)
        self.model = s.embedding_model or "amazon.titan-embed-text-v2:0"
        self.dim, self.name = 1024, f"bedrock-{self.model}"

    def embed(self, texts):
        vecs = []
        for t in texts:
            r = self.client.invoke_model(modelId=self.model, body=json.dumps({"inputText": t}))
            vecs.append(json.loads(r["body"].read())["embedding"])
        v = np.asarray(vecs, dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)


def get_embedder(s: Settings) -> Embedder:
    match s.embedding_provider:
        case "hashing":
            return HashingEmbedder(s.embedding_dim)
        case "sentence_transformers":
            return SentenceTransformerEmbedder(s.embedding_model)
        case "openai":
            return OpenAIEmbedder(s)
        case "bedrock":
            return BedrockEmbedder(s)
    raise ValueError(s.embedding_provider)
