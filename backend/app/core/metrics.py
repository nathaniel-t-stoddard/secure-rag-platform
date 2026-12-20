from __future__ import annotations

from prometheus_client import Counter, Histogram

QUERIES = Counter("rag_queries_total", "Answered questions by how the answer was produced", ["answer_mode"])
LATENCY = Histogram("rag_answer_seconds", "End-to-end answer latency", buckets=(0.1, 0.25, 0.5, 1, 2, 4, 8, 16, 32))
TOKENS = Counter("rag_llm_tokens_total", "Live LLM tokens", ["kind"])
UPLOADS = Counter("rag_uploads_total", "Documents uploaded", ["classification"])
HTTP_REQUESTS = Counter("rag_http_requests_total", "HTTP requests", ["method", "route", "status"])
