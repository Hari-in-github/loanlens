"""Serve the app with a fake model behind the ADK agent, to look at the screen without an API key or cost.

    .venv\\Scripts\\python.exe tests\\fake_server.py   then open http://localhost:8081

The fake answers for the sample whose files were given (home or personal); FAKE_DELAY seconds per model call.
"""

import os

import uvicorn

import fake_gemini
from loanlens import agent, pipeline

DELAY = float(os.environ.get("FAKE_DELAY", "4"))


def _fake_agent(documents):
    names = [d.name for d in documents]
    sample = next((s for s in ("personal", "car") if any(n.startswith(s) for n in names)), "home")
    fake = fake_gemini.FakeLlm(sample=sample, delay=DELAY)
    return agent.build_root_agent(fake, fake)


pipeline.make_agent = _fake_agent

from app import app  # noqa: E402

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8081")))
