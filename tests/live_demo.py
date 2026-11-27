"""Run a sample loan through the real ADK agent and Gemini (costs a few model calls).

    .venv\\Scripts\\python.exe tests\\live_demo.py [home|personal] [language]
"""

import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from loanlens import pipeline  # noqa: E402
from loanlens.extract import Document  # noqa: E402


async def main(sample: str, language: str) -> None:
    docs = []
    for name in (f"{sample}_key_fact_statement.pdf", f"{sample}_loan_statement.pdf"):
        with open(os.path.join(os.path.dirname(HERE), "demo", name), "rb") as fh:
            docs.append(Document(name, "application/pdf", fh.read()))
    async for ev in pipeline.run(docs, language):
        if ev["status"] == "running":
            print(f"[{ev['stage']}] running", flush=True)
        elif ev["stage"] == "read":
            d = ev["data"]
            print(f"[read] {len(d['loan_terms'])} terms, {d['instalments']} rows, {len(d['charges'])} charges")
        elif ev["stage"] == "rates":
            r = ev["data"]
            print(f"[rates] applies={r['applies']} used={r['used']} {r.get('benchmark')} start={r.get('value_at_start')}"
                  f" changes={r.get('changes')} sources={len(r['sources'])} reason={r.get('reason')!r}")
        elif ev["stage"] == "calculate":
            for c in ev["data"]["calculations"]:
                print(f"[calc {c['label']}] assumptions={c['assumptions']} missing={c['missing']}")
        elif ev["stage"] == "compare":
            print("[compare]", json.dumps(ev["data"]["summary"], ensure_ascii=False))
            for c in ev["data"]["charges"]:
                print("   charge", c["k"], c["description"], c["status"], c["bank"], "allowed", c["allowed"], "-", c["reason"])
        elif ev["stage"] == "explain":
            print("[explain]", ev["data"]["headline"])
        elif ev["stage"] == "done":
            print("[calls]", [(c["job"], c["seconds"]) for c in ev["data"]["calls"]])
        elif ev["stage"] == "error":
            print("[ERROR]", ev["message"])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "home", sys.argv[2] if len(sys.argv) > 2 else "English"))
