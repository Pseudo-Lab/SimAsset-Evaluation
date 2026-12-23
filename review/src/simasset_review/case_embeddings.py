"""Opt-in, server-side passage ranking. Never send reviewer identifiers or files."""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import math
from pathlib import Path
import re
import sqlite3
import threading
import time

MODEL = "text-embedding-3-small"
DIMENSIONS = 512


class KeyRejected(ValueError):
    """The provider refused the key: expired, revoked or without permission."""


def documents(rows):
    for row in rows:
        for opinion in row["s"]["opinions"]:
            if text := (opinion["memo"] or "").strip():
                yield (row["id"], opinion["reviewer_id"]), text
        if row["team"] and (text := (row["team"]["details"]["memo"] or "").strip()):
            yield (row["id"], "@team"), text


def prepare(text, reviewers):
    # Only the text itself is sent. Avoid including names and links in free-form commentary.
    for name in reviewers:
        if len(name) > 1:
            text = text.replace(name, " ")
    text = re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+|sk-[\w-]+", " ", text)
    return text.strip()


def normalized(vector):
    if len(vector) != DIMENSIONS:
        raise ValueError("unexpected dimensions")
    norm = math.hypot(*vector)
    if not math.isfinite(norm) or not norm:
        raise ValueError("invalid embedding")
    return [v / norm for v in vector]


class Embeddings:
    """A bounded, single-process cache. Document vectors on disk, questions in memory only."""
    def __init__(self, key, cache: Path, request_limit=250):
        self.key = key
        self.cache = cache
        self.remaining = request_limit
        self.tokens = 0
        self.query_vectors = {}
        self.lock = threading.Lock()
        self.retry_at = 0
        self.key_rejected = False

    def request(self, texts):
        if self.remaining < 1:
            raise ValueError("request cap")
        self.remaining -= 1
        conn = http.client.HTTPSConnection("api.openai.com", timeout=15)
        try:
            conn.request("POST", "/v1/embeddings", json.dumps({
                "input": texts, "model": MODEL, "dimensions": DIMENSIONS, "encoding_format": "float"
            }).encode(), {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
            response = conn.getresponse()
            if response.status in (401, 403):
                raise KeyRejected
            if response.status != 200:
                raise ValueError("embedding provider unavailable")
            data = json.load(response)
            items = sorted(data["data"], key=lambda item: item["index"])
            if [item["index"] for item in items] != list(range(len(texts))):
                raise ValueError("missing embeddings")
            self.tokens += data["usage"]["total_tokens"]
            return [normalized(item["embedding"]) for item in items]
        finally:
            conn.close()

    def index(self, passages):
        # No raw text, API keys, author names, asset IDs or query vectors in the SQLite file.
        self.cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.cache.touch(mode=0o600, exist_ok=True)
        conn = sqlite3.connect(self.cache)
        vectors = {}
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS vectors(digest TEXT PRIMARY KEY, data TEXT)")
            digests = {t: hashlib.sha256(f"{MODEL}:{DIMENSIONS}:{t}".encode()).hexdigest()
                       for t in passages}
            missing = []
            for text, digest in digests.items():
                row = conn.execute("SELECT data FROM vectors WHERE digest=?", (digest,)).fetchone()
                if row:
                    vectors[text] = normalized(json.loads(row[0]))
                else:
                    missing.append(text)
            for start in range(0, len(missing), 64):
                batch = missing[start:start + 64]
                with conn:
                    for text, vector in zip(batch, self.request(batch), strict=True):
                        vectors[text] = vector
                        conn.execute("INSERT OR REPLACE INTO vectors VALUES (?,?)",
                                     (digests[text], json.dumps(vector)))
            return vectors
        finally:
            conn.close()

    def scores(self, rows, query):
        if not self.key or time.monotonic() < self.retry_at:
            return None
        names = sorted({o["reviewer_name"] for row in rows for o in row["s"]["opinions"]}, key=len, reverse=True)
        question = prepare(query, names)
        if not question:
            return None
        docs = {}
        for identity, text in documents(rows):
            # Safely below 8192 tokens even at four bytes per character.
            if value := prepare(text, names):
                docs[identity] = [value[i:i+1800] for i in range(0, len(value), 1800)]
        if not docs:
            return {}
        with self.lock:
            try:
                vectors = self.index(part for parts in docs.values() for part in parts)
                if question not in self.query_vectors:
                    if len(self.query_vectors) >= 64:
                        self.query_vectors.pop(next(iter(self.query_vectors)))
                    self.query_vectors[question] = self.request([question])[0]
                self.key_rejected = False
                q = self.query_vectors[question]
                return {k: max(sum(a * b for a, b in zip(q, vectors[p])) for p in parts)
                        for k, parts in docs.items()}
            except KeyRejected:
                self.key_rejected = True
                self.retry_at = time.monotonic() + 30
                logging.getLogger('uvicorn.error').warning('OpenAI rejected OPENAI_API_KEY; using keyword search only')
                return None
            except (OSError, ValueError, KeyError, TypeError, IndexError, http.client.HTTPException, sqlite3.Error):
                self.key_rejected = False
                self.retry_at = time.monotonic() + 30
                return None
