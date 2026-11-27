"""LoanLens web service (FastAPI), the one process deployed to Cloud Run."""

from __future__ import annotations

import json
import os
from typing import AsyncIterator

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from loanlens import pipeline, settings
from loanlens.extract import Document

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "demo")
MAX_BYTES = 15 * 1024 * 1024
ALLOWED = {"application/pdf", "image/png", "image/jpeg", "image/webp"}
DEMO_FILES = ["key_fact_statement.pdf", "loan_statement.pdf"]

app = FastAPI(title="LoanLens")


async def _events(docs: list[Document], language: str) -> AsyncIterator[bytes]:
    async for event in pipeline.run(docs, language):
        yield (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")


@app.get("/api/health")
def health() -> dict[str, object]:
    return {"ok": True, "agent": "Google ADK", "model": settings.MODEL, "check_model": settings.CHECK_MODEL,
            "key_set": settings.key_set()}


@app.post("/api/check")
async def check(files: list[UploadFile] = File(...), language: str = Form("English")) -> StreamingResponse:
    if not files or len(files) > 5:
        raise HTTPException(400, "Upload between one and five files.")
    docs = []
    for f in files:
        data = await f.read()
        mime = (f.content_type or "").lower()
        if mime not in ALLOWED:
            raise HTTPException(400, f"{f.filename}: only PDF, PNG, JPEG or WebP files are accepted.")
        if len(data) > MAX_BYTES:
            raise HTTPException(400, f"{f.filename}: larger than 15 MB.")
        docs.append(Document(name=f.filename or "document", mime_type=mime, data=data))
    return StreamingResponse(_events(docs, language), media_type="application/x-ndjson")


@app.post("/api/demo")
def demo(language: str = Form("English")) -> StreamingResponse:
    docs = []
    for name in DEMO_FILES:
        with open(os.path.join(DEMO, name), "rb") as fh:
            docs.append(Document(name=name, mime_type="application/pdf", data=fh.read()))
    return StreamingResponse(_events(docs, language), media_type="application/x-ndjson")


@app.get("/demo/{name}")
def demo_file(name: str) -> FileResponse:
    if name not in DEMO_FILES:
        raise HTTPException(404)
    return FileResponse(os.path.join(DEMO, name), media_type="application/pdf")


app.mount("/", StaticFiles(directory=os.path.join(HERE, "static"), html=True), name="static")
