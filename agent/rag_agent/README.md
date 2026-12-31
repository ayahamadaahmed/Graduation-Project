# rag_agent - MedMind Medical RAG

Everything of the Medical RAG is in this folder. The rest of the Backend only calls it.

| Responsibility | Where |
|---|---|
| Knowledge base (the only one) | `knowledge_base/` - `kb.json` and the documents, version 3.0-demo |
| Knowledge model, validation | `knowledge/` |
| Chunking, ingestion | `ingestion/` |
| Embeddings (one BGE-M3 instance) | `embeddings.py` |
| Qdrant: client, backups, protected collections, compatibility check | `vector_store/` |
| Retrieval and ranking, tenant visibility | `retrieval/` |
| Routing, safety, prompts, grounded answers, models, chat stage | `medical_information/` |
| Provider (reception) knowledge | `service.py` |
| Start and stop | `lifecycle.py` |
| Configuration | `settings.py` |
| Metrics, operator commands | `evaluation.py`, `cli/` |

Ranking is rank fusion of the dense and lexical results, with documents the question names first (`retrieval/hybrid.py`). There is no
separate reranking model.

## Who calls it

| Caller | Call |
|---|---|
| `app/main.py` | `lifecycle.start(qwen, gpt)` and `lifecycle.stop()` |
| `medmind/engine/discovery/turn/pipeline.py` | `global_medical_stage`, one stage of the one chat pipeline (Global chat and every provider's chat) |
| `medmind/engine/knowledge.py` | `create_rag_service().answer(...)`, what a provider published about itself |

Routes and schemas stay in `app/`, tests in `tests/rag_agent/`, the index in `data/medkb_qdrant/`. Bookings, doctors, prices, services,
schedules and provider-specific preparation belong to SQL Server through MCP.

## Commands (from the Backend folder)

    python -m rag_agent check              knowledge base
    python -m rag_agent status --verify    index, vectors, probe questions, latency
    python -m rag_agent ingest --collection medmind_kb_v3_r2 --apply
    python -m rag_agent backup --create
    python -m rag_agent evaluate --models
    python -m rag_agent live               Qwen alone, then GPT alone (paid calls)
    python -m rag_agent acceptance         a running server

In local mode only one process may open the index: stop the server before `status`, `ingest`, `backup` and `live`.

## Rules

* To change content: edit `knowledge_base/`, build a new collection version, set `MEDMIND_KB_COLLECTION`, restart. The old collection stays.
* An index that differs from the knowledge base or was built with another model is refused at start-up (`medkb_index_incompatible`);
  lexical retrieval continues.
* No RAG problem stops the Backend or a booking.
* `demo_only` content is labelled in every answer. A real deployment sets `MEDMIND_KB_ALLOWED_REVIEW=reviewed`.
* Do not add an `__init__.py` to `tests/rag_agent`: a second package of that name could hide this one from the tests.

## Settings

| Variable | Default |
|---|---|
| `MEDMIND_KB_MODE` | `local` (embedded storage) or `remote` (a Qdrant server at `QDRANT_URL`, key `QDRANT_API_KEY`) |
| `MEDMIND_KB_LOCAL_PATH` | `data/medkb_qdrant` |
| `MEDMIND_KB_COLLECTION` | `medmind_kb_v3` |
| `MEDMIND_KB_ALLOWED_REVIEW`, `MEDMIND_KB_ENVIRONMENTS` | `reviewed,demo_only`; `graduation_demo,production` |
| `MEDMIND_KB_MIN_SCORE`, `MEDMIND_KB_PROVIDER_MIN_SCORE` | `0.50`, `0.35` |
| `MEDMIND_KB_RETRIEVAL_TIMEOUT` | `4` seconds, then lexical only |
| `MEDMIND_KB_CORROBORATION`, `MEDMIND_KB_CORROBORATED_MIN_SCORE` | `off`, `0.40` |
| `MEDMIND_MEDICAL_INFO` | `on` |
| `MEDMIND_MEDICAL_PRIMARY_TIMEOUT`, `MEDMIND_MEDICAL_FALLBACK_TIMEOUT` | `5`, `8` seconds |
| `RAG_EMBEDDING_DEVICE`, `RAG_QUERY_EMBEDDING_CACHE_SIZE` | `cpu`, `256` |
