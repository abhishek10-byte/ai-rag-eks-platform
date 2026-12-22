# AI / RAG Inference Platform on AWS EKS

Production-style Retrieval-Augmented Generation (RAG) platform built with FastAPI, pgvector, Redis, RabbitMQ, Terraform (AWS EKS + GPU node groups), Helm, Prometheus, and GitHub Actions.

## Architecture

Client -> FastAPI (rag-api) -> Redis 7 (query cache) -> PostgreSQL 16 (pgvector)
                   |
                   v (/ingest)
               RabbitMQ 4 -> ingestion-worker

- Local Development (): Full stack via docker-compose.yml.
- Cloud Infrastructure: Modular Terraform in infra/terraform/ targeting eu-central-1 (dev and prod with GPU node groups scaled to zero when idle).
- Kubernetes & Observability: Helm charts with HPA (k8s/helm/) and Prometheus ServiceMonitor / alert rules (k8s/monitoring/).
- CI: GitHub Actions (.github/workflows/ci.yml) runs Python syntax checks, Docker builds, and terraform fmt -check.

## Quick Start (Local)

Run: docker compose up -d --build
Check: docker compose ps

- Health check: http://localhost:8000/health
- Metrics: http://localhost:8000/metrics
- RabbitMQ UI: http://localhost:15672 (raguser / ragpassword)

## Documentation
- ADR 001: docs/adr/001-rag-eks-architecture.md
