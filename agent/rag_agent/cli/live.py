"""Qwen alone, then GPT alone, on three questions (real, paid calls):   python -m rag_agent live

Together, a silent fallback would hide a failing Qwen; asked one at a time, a PASS proves that this model wrote a checked, cited answer.
Uses the knowledge index if it is there and free, otherwise lexical retrieval. Prints statuses and times, never a key.
"""
from __future__ import annotations

import argparse
import asyncio
import time

QUESTIONS = (("en", "What is a CBC test?"), ("ar", "يعني إيه السكر التراكمي؟"), ("ar", "ya3ni eh el sokkar el tarakomy?"))


async def _ask(label: str, runtime) -> int:
    failed = 0
    for language, question in QUESTIONS:
        started = time.perf_counter()
        answer = await runtime.agent.answer(question, language=language)
        ok = answer.status == "answered" and answer.writer == "model" and bool(answer.sources)
        failed += not ok
        print(f"{'PASS' if ok else 'FAIL'}  {label} [{language}] status={answer.status} writer={answer.writer} sources={len(answer.sources)} "
              f"degraded={answer.degraded} {(time.perf_counter() - started) * 1000:.0f} ms")
    return failed


def main(argv=None) -> int:
    argparse.ArgumentParser(prog="python -m rag_agent live", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args(argv)
    from rag_agent.cli.app_models import models_from_env
    from rag_agent.embeddings import BGEM3Embedder
    from rag_agent.medical_information.runtime import build_runtime
    from rag_agent.vector_store.qdrant import close_all

    failed = 0
    try:
        for label, which in (("Qwen", {"gpt": False}), ("GPT fallback", {"qwen": False})):
            models = models_from_env(**which)
            if models is None:
                print(f"FAIL  {label}: its API key is not set")
                failed += 1
                continue
            failed += asyncio.run(_ask(label, build_runtime(models=models, embedder=BGEM3Embedder())))
    finally:
        close_all()
    print("RESULT:", "OK" if not failed else f"{failed} failed")
    return 1 if failed else 0
