"""Run the demo loan through the real ADK agent and Gemini (costs a few model calls).

    .venv\\Scripts\\python.exe tests\\live_demo.py [language]
"""

import asyncio
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from loanlens import pipeline  # noqa: E402
from loanlens.extract import Document  # noqa: E402


async def main(language: str) -> None:
    docs = []
    for name in ("key_fact_statement.pdf", "loan_statement.pdf"):
        with open(os.path.join(os.path.dirname(HERE), "demo", name), "rb") as fh:
            docs.append(Document(name, "application/pdf", fh.read()))
    async for ev in pipeline.run(docs, language):
        if ev["status"] == "running":
            print(f"[{ev['stage']}] {ev['message']}", flush=True)
        elif ev["stage"] == "read":
            d = ev["data"]
            print(f"[read] {len(d['loan_terms'])} terms, {d['instalments']} rows, notices: {len(d['notices'])}")
            for t in d["loan_terms"]:
                print(f"   {t['name']}: {t['value']}  found={t.get('found_in_file')}")
        elif ev["stage"] == "calculate":
            for c in ev["data"]["calculations"]:
                print(f"[calc {c['label']}] {c['model']} runs={c['runs']} assumptions={c['assumptions']} "
                      f"missing={c['missing']}\n   method: {c['method'][:300]}")
        elif ev["stage"] == "compare":
            print("[compare]", json.dumps(ev["data"]["summary"], ensure_ascii=False))
            for r in ev["data"]["rows"]:
                print("  ", r["n"], r["due_date"], {f: (c["status"], c["bank"], c["ours"]) for f, c in r["cells"].items()})
        elif ev["stage"] == "explain":
            print("[explain]", ev["data"]["headline"])
            print(ev["data"]["explanation"][:600])
        elif ev["stage"] == "done":
            print("[calls]", json.dumps(ev["data"]["calls"]))
        elif ev["stage"] == "error":
            print("[ERROR]", ev["message"], json.dumps(ev["data"]["calls"]))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "English"))
