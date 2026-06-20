# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

A natural-language-to-SQL data query agent. Users submit questions in Chinese (e.g., "统计去年各地区的销售总额"), and the agent retrieves relevant tables/columns/metrics from a knowledge base, generates SQL, validates it, and executes it against a data warehouse — streaming progress back via SSE.

## Development Commands

### Backend (Python)

```bash
# Install dependencies
uv sync

# Run the FastAPI server
uv run python main.py

# Run a LangGraph agent test (simulates one query end-to-end)
uv run python -m app.agent.graph
```

No test suite exists yet. Use `uv run python -m <module>` for ad-hoc testing of individual modules.

### Frontend

```bash
cd data-agent-fronted
npm run dev      # Start Vite dev server
npm run build    # Production build
npm run preview  # Preview production build
```

### Infrastructure (Docker)

```bash
# Start all services (MySQL, ES, Qdrant, Embedding)
docker compose -f docker/docker-compose.yaml up -d

# Start only a specific service
docker compose -f docker/docker-compose.yaml up -d mysql
```

Requires `conf/app_config.yaml` (gitignored — copy from `conf/app_config.example.yaml` and fill in credentials).

## Architecture

### LangGraph Agent Pipeline

The core query flow is a **LangGraph StateGraph** defined in `app/agent/graph.py`. It processes queries through 12 nodes in a DAG:

```
START → extract_keywords ─┬→ recall_column ──┬→ merge_retrieved_info ─┬→ filter_table ──┬→ add_extra_context → generate_sql → validate_sql
                           ├→ recall_value ───┤                        ├→ filter_metric ──┘                                       │
                           └→ recall_metric ──┘                        ┘                                                  ┌───────┘
                                                                                                              error is None? 
                                                                                                              │          │
                                                                                                              │   correct_sql
                                                                                                              │          │
                                                                                                              └→ execute_sql → END
```

- **State** (`DataAgentState` in `app/agent/state.py`): TypedDict carrying the query, extracted keywords, retrieved metadata, generated SQL, and errors across nodes.
- **Context** (`DataAgentContext` in `app/agent/context.py`): TypedDict holding runtime dependencies (embedding client, repository instances). Passed via LangGraph's `context` mechanism, not serialized in state.
- **Streaming**: Each node writes progress/result events via `runtime.stream_writer`. The API wraps these as SSE (`text/event-stream`).

### Node Responsibilities

| Node | Purpose |
|---|---|
| `extract_keywords` | Jieba TF-IDF keyword extraction with POS filtering |
| `recall_column/metric/value` | Use LLM to expand keywords, then semantic search against Qdrant (columns/metrics) or Elasticsearch (values) |
| `merge_retrieved_info` | Consolidate retrieved columns/values/metrics, look up table metadata from MySQL |
| `filter_table/metric` | LLM-based relevance filtering of candidate tables and metrics |
| `add_extra_context` | Inject date info, DB dialect/version into state |
| `generate_sql` | LLM generates SQL from retrieved context using `prompts/generate_sql.prompt` |
| `validate_sql` | LLM validates the generated SQL |
| `correct_sql` | LLM corrects invalid SQL (conditional edge from validate) |
| `execute_sql` | Execute validated SQL against the `dw` (data warehouse) database |

### Data Layer

Three data sources form the retrieval backend:

- **MySQL (meta)**: Table/column/ metric metadata. Used via `MetaMySQLRepository` (SQLAlchemy async, `asyncmy` driver). Schema defined in `docker/mysql/meta.sql`.
- **MySQL (dw)**: The actual data warehouse (fact/dimension tables). Used via `DWMySQLRepository` for SQL execution. Schema in `docker/mysql/dw.sql`.
- **Qdrant**: Vector database storing embeddings of column names/metrics for semantic recall. Dimension 1024 (BGE-large-zh).
- **Elasticsearch**: Stores distinct column values for value-level recall (e.g., region names).

Repository pattern: `app/repositories/` contains `es/`, `mysql/`, `qdrant/` subpackages, each wrapping their respective client.

### Key External Dependencies

- **LLM**: DeepSeek via `langchain-deepseek`, initialized in `app/agent/llm.py` from `app_config.llm`.
- **Embeddings**: HuggingFace `bge-large-zh-v1.5` served via TEI (Text Embeddings Inference) container on port 8081.
- **Prompt files**: Live in `prompts/` directory as `.prompt` files (plain text), loaded by `app/prompt/prompt_loader.py`. The `generate_sql.prompt` is the most critical — it defines the SQL generation strategy.

### Configuration Flow

`app/conf/app_config.py` loads `conf/app_config.yaml` via OmegaConf, then merges it with a structured dataclass schema (`AppConfig`). The resulting `app_config` singleton is imported throughout the app. Config file itself is gitignored (contains secrets); template at `conf/app_config.example.yaml`.

### API Surface

Single endpoint: `POST /api/query` with JSON body `{"query": "..."}`, returns `text/event-stream` (SSE). Events are JSON: either `{"type": "progress", "step": "...", "status": "..."}` or `{"type": "result", "data": [...]}`.

### Client Manager Pattern

External service connections (MySQL, Qdrant, ES, Embedding) use manager classes in `app/clients/`. Each manager wraps a connection pool and follows `init()` → use → `close()` lifecycle, coordinated by the FastAPI lifespan in `app/core/lifespan.py`.
