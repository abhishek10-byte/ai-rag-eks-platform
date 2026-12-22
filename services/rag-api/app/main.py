import hashlib
import json
import os
import time
from typing import List

import pika
import psycopg
import redis
from fastapi import FastAPI, HTTPException, Response
from pgvector.psycopg import register_vector
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from pydantic import BaseModel

app = FastAPI(title="AI RAG Inference API", version="1.0.0")

# Config from environment variables
DB_DSN = os.getenv("DB_DSN", "postgresql://raguser:ragpassword@localhost:5432/ragdb")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "raguser")
RABBITMQ_PASS = os.getenv("RABBITMQ_PASS", "ragpassword")
INGEST_QUEUE = os.getenv("INGEST_QUEUE", "document_ingestion")

# Prometheus metrics
QUERY_COUNT = Counter("rag_queries_total", "Total RAG queries", ["cache_hit"])
INGEST_COUNT = Counter("rag_ingest_jobs_total", "Total ingestion jobs queued")
QUERY_LATENCY = Histogram("rag_query_latency_seconds", "RAG query latency in seconds")

redis_client = redis.from_url(REDIS_URL, decode_responses=True)


def fake_embed(text: str, dim: int = 384) -> List[float]:
    """Deterministic 384-dim embedding for local $0 testing (swap with real model on GPU/EKS)."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    vals = [(digest[i % len(digest)] / 255.0) - 0.5 for i in range(dim)]
    norm = sum(v * v for v in vals) ** 0.5 or 1.0
    return [v / norm for v in vals]


class QueryRequest(BaseModel):
    question: str
    top_k: int = 3


class IngestRequest(BaseModel):
    source: str
    text: str


@app.get("/health")
def health():
    return {"status": "ok", "service": "rag-api"}


@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/ingest")
def ingest(req: IngestRequest):
    try:
        creds = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASS)
        params = pika.ConnectionParameters(host=RABBITMQ_HOST, credentials=creds)
        with pika.BlockingConnection(params) as conn:
            channel = conn.channel()
            channel.queue_declare(queue=INGEST_QUEUE, durable=True)
            payload = json.dumps({"source": req.source, "text": req.text})
            channel.basic_publish(
                exchange="",
                routing_key=INGEST_QUEUE,
                body=payload,
                properties=pika.BasicProperties(delivery_mode=2),
            )
        INGEST_COUNT.inc()
        return {"status": "queued", "queue": INGEST_QUEUE, "source": req.source}
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"RabbitMQ error: {exc}")


@app.post("/query")
def query(req: QueryRequest):
    start = time.time()
    cache_key = f"rag:q:{hashlib.sha256(f'{req.question}:{req.top_k}'.encode()).hexdigest()}"

    # 1. Check Redis cache
    try:
        cached = redis_client.get(cache_key)
        if cached:
            QUERY_COUNT.labels(cache_hit="true").inc()
            QUERY_LATENCY.observe(time.time() - start)
            data = json.loads(cached)
            data["cache_hit"] = True
            return data
    except Exception:
        pass  # Fall through to DB if Redis is temporarily unavailable

    # 2. Vector similarity search in pgvector
    q_vec = fake_embed(req.question)
    results = []
    try:
        with psycopg.connect(DB_DSN) as conn:
            register_vector(conn)
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT source, chunk_text, 1 - (embedding <=> %s::vector) AS score
                    FROM documents
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s;
                    """,
                    (q_vec, q_vec, req.top_k),
                )
                for row in cur.fetchall():
                    results.append({"source": row[0], "chunk": row[1], "score": round(float(row[2]), 4)})
    except Exception as exc:
        raise HTTPException(status_code=503, detail=f"Database error: {exc}")

    answer = {
        "question": req.question,
        "cache_hit": False,
        "matches": results,
        "answer": results[0]["chunk"] if results else "No relevant documents found yet. Call /ingest first.",
    }

    # 3. Store in Redis cache (5 min TTL)
    try:
        redis_client.setex(cache_key, 300, json.dumps(answer))
    except Exception:
        pass

    QUERY_COUNT.labels(cache_hit="false").inc()
    QUERY_LATENCY.observe(time.time() - start)
    return answer
