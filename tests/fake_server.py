"""Serve the app with a fake model behind the ADK agent, to look at the screen without an API key or cost.

    .venv\\Scripts\\python.exe tests\\fake_server.py   then open http://localhost:8081
"""

import os

import uvicorn

import fake_gemini
from loanlens import agent, pipeline

DELAY = float(os.environ.get("FAKE_DELAY", "4"))
pipeline.make_agent = lambda: agent.build_root_agent(fake_gemini.FakeLlm(delay=DELAY), fake_gemini.FakeLlm(delay=DELAY))

from app import app  # noqa: E402

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", "8081")))
