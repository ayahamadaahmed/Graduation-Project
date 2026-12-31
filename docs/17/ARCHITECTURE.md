# MedMind RAG and Medical Information subsystem - final architecture (Folder 17)

## 1. Layout

```text
Backend/
├── agent/
│   ├── medmind/                         Booking Agent (frozen; 3 integration imports only, section 3)
│   ├── rag_agent/                       THE RAG subsystem
│   │   ├── embeddings.py                the ONE BGE-M3 model instance (lru_cache), query cache; RAG_EMBEDDING_DEVICE
│   │   ├── embedders.py                 BGEM3Embedder (wraps embeddings.py - no second model) + offline test embedder
│   │   ├── settings.py                  MEDMIND_KB_* settings; load_env_file() (tools read <Backend>/.env like the app)
│   │   ├── evaluation.py                Recall@K / MRR / leakage / calibration
│   │   ├── knowledge/                   paths (one KB root), schema, ids, markdown reader, validate (content rules), corpus
│   │   ├── ingestion/                   chunking (deterministic), index (plan / apply into a versioned collection)
│   │   ├── vector_store/                qdrant (client factory: local persistent | remote), backup, collections (write guard)
│   │   ├── retrieval/                   scope (visibility rule), dense, lexical (BM25 + aliases), hybrid (fusion + evidence)
│   │   ├── medical_information/         agent, answer (grounding checks), safety (dose / own result / diagnosis), models
│   │   │                                (Qwen -> GPT via the shared gateway), router, stages, chat (bridge), runtime
│   │   ├── legacy/                      pre-Folder-11 code: service + retriever + vector_store + models (LIVE provider route),
│   │   │                                loader + models (your ingestion scripts), ingest/chunker/semantic_chunker/llm_semantic_planner
│   │   ├── service.py, retriever.py, models.py, loader.py, chunker.py, semantic_chunker.py, llm_semantic_planner.py, ingest.py
│   │   │                                compatibility aliases of legacy/* (same module objects)
│   │   └── knowledge_base/              V2 documents (read-only)
│   ├── medkb/                           compatibility package: every medkb.X is an alias of its rag_agent home
│   └── medical_information/             superseded (pre-Folder-14 medical agent) - untouched, see RETIREMENT_PROPOSAL.md
├── knowledge/                           Knowledge Base V3 (61 documents, 610 passages) - unchanged location
└── data/medkb_qdrant/                   persistent local index, collection medmind_kb_v3 - unchanged location
```

Single responsibilities: one embedding model (`rag_agent.embeddings`), one client factory (`vector_store.qdrant`), one corpus
(`knowledge.corpus`), one retrieval (`retrieval.hybrid`), one Medical Information Agent (`medical_information.agent`), one router.

## 2. Compatibility (why nothing outside had to change)

* `medkb.X` and the old `rag_agent.service / retriever / models / loader / chunker / semantic_chunker / llm_semantic_planner / ingest`
  paths are **`sys.modules` aliases**: importing the old name returns the very same module object as the new one. So
  `from medkb.chat import install`, `mock.patch.object(medkb.qdrant, ...)`, module state (the chat bridge singleton, the open Qdrant
  client) and the provider route's imports behave exactly as before - there is only one copy of each module.
* `rag_agent.vector_store`: the legacy MODULE `vector_store.py` and the new PACKAGE `vector_store/` cannot coexist (the package would
  shadow the module). The module moved to `legacy/vector_store.py`; the package keeps the legacy public names readable
  (`from rag_agent.vector_store import upsert_chunks, COLLECTION_NAME, ...`) through `__getattr__`. Reading works; patching legacy
  behaviour must target `rag_agent.legacy.vector_store` (no existing test or tool patches it - audited).
* `python -m rag_agent.ingest` still runs the legacy `main()`, which still refuses.

## 3. Integration interfaces (unchanged contracts)

| Booking Agent side | Imports | Contract |
|---|---|---|
| Global pipeline `read_by_code` stage (`engine/discovery/turn/pipeline.py`) | `rag_agent.medical_information.stages.global_medical_stage` (fail-safe import) | returns a `GlobalChatResponse` for a medical turn, else `None` |
| Provider pipeline `read_by_code` stage (`engine/service.py`) | `rag_agent.medical_information.stages.provider_medical_stage` (fail-safe) | returns the provider result dict, else `None` |
| App start/stop (`app/main.py`) | `rag_agent.medical_information.chat.build_from_models / install`, `rag_agent.vector_store.qdrant.close_all` | bridge with the app's Qwen + GPT clients; index released at shutdown |
| Provider knowledge route (`engine/knowledge.py`) | `rag_agent.service` (alias of `legacy.service`) - **unchanged line** | legacy collection `medmind_knowledge` |

API: the five additive response fields and their omission from booking answers are unchanged (Folder 15 contract).

## 4. Data compatibility

Point ids, chunk ids, content hashes and payloads do not depend on module paths. Test `IndexCompatibility` recomputes all 610 from
the moved code: byte-identical to the Folder 16 code (sha256 `91159311…`). The persisted `medmind_kb_v3` index is therefore used as
is - no re-embedding, no new collection; `medkb_status.py` must report `unchanged 610` (acceptance step 2).
