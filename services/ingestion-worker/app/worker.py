import hashlib
import json
import os
import time
from typing import List

import pika
import psycopg
from pgvector.psycopg import register_vector

DB_DSN = os.getenv("DB_DSN", "postgresql://raguser:ragpassword@localhost:5432/ragdb")
RABBITMQ_HOST = os.getenv("RABBITMQ_HOST", "localhost")
RABBITMQ_USER = os.getenv("RABBITMQ_USER", "raguser")
RABBITMQ_PASS = os.getenv("RABBITMQ_PASS", "ragpassword")
INGEST_QUEUE = os.getenv("INGEST_QUEUE", "document_ingestion")


def fake_embed(text: str, dim: int = 384) -> List[float]:
    """Deterministic 384-dim embedding matching rag-api."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    vals = [(digest[i % len(digest)] / 255.0) - 0.5 for i in range(dim)]
    norm = sum(v * v for v in vals) ** 0.5 or 1.0
    return [v / norm for v in vals]


def chunk_text(text: str, chunk_size: int = 400) -> List[str]:
    words = text.split()
    chunks, current = [], []
    length = 0
    for w in words:
        if length + len(w) + 1 > chunk_size and current:
            chunks.append(" ".join(current))
            current, length = [w], len(w)
        else:
            current.append(w)
            length += len(w) + 1
    if current:
        chunks.append(" ".join(current))
    return chunks


def store_chunks(source: str, text: str):
    chunks = chunk_text(text)
    with psycopg.connect(DB_DSN) as conn:
        register_vector(conn)
        with conn.cursor() as cur:
            for c in chunks:
                emb = fake_embed(c)
                cur.execute(
                    "INSERT INTO documents (source, chunk_text, embedding) VALUES (%s, %s, %s::vector)",
                    (source, c, emb),
                )
        conn.commit()
    print(f"[worker] Stored {len(chunks)} chunk(s) from '{source}'", flush=True)


def on_message(ch, method, properties, body):
    try:
        payload = json.loads(body.decode("utf-8"))
        store_chunks(payload["source"], payload["text"])
        ch.basic_ack(delivery_tag=method.delivery_tag)
    except Exception as exc:
        print(f"[worker] ERROR processing message: {exc}", flush=True)
        ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)


def main():
    creds = pika.PlainCredentials(RABBITMQ_USER, RABBITMQ_PASS)
    params = pika.ConnectionParameters(host=RABBITMQ_HOST, credentials=creds, heartbeat=600)
    while True:
        try:
            conn = pika.BlockingConnection(params)
            ch = conn.channel()
            ch.queue_declare(queue=INGEST_QUEUE, durable=True)
            ch.basic_qos(prefetch_count=1)
            ch.basic_consume(queue=INGEST_QUEUE, on_message_callback=on_message)
            print(f"[worker] Listening on queue '{INGEST_QUEUE}'...", flush=True)
            ch.start_consuming()
        except Exception as exc:
            print(f"[worker] Connection lost ({exc}), retrying in 3s...", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
