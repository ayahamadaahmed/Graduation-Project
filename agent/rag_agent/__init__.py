"""MedMind Medical RAG - one implementation per responsibility.

    knowledge/             knowledge-base model: root, metadata, ids, Markdown reader, content rules, corpus
    knowledge_base/        THE knowledge base (kb.json + documents). There is no second copy and no second version
    ingestion/             chunking, and the plan / apply into a versioned Qdrant collection
    embeddings.py          the one BGE-M3 instance and its adapter (+ the offline test embedder)
    vector_store/          Qdrant client, writable-collection guard, backups, index compatibility check
    retrieval/             visibility rule, dense, lexical, hybrid fusion and the evidence decision
    medical_information/   router, safety boundaries, prompts, grounded answers, models (Qwen -> GPT), chat bridge, the pipeline stage
    service.py             provider (reception) knowledge for the provider chat, over the same retriever and answer writer
    lifecycle.py           start / stop, the only calls app/main.py makes
    settings.py            the one configuration path     evaluation.py  retrieval metrics     cli/  ``python -m rag_agent <command>``

Bookings, doctors, prices, services, schedules and provider-specific preparation are NOT here: SQL Server through MCP owns them.
API routes and schemas stay in ``app/``; the conversation engine stays in ``medmind``, which calls this package in two places: the
``read_by_code`` stage of the turn pipeline and ``medmind.engine.knowledge`` (a provider's published information).
"""
