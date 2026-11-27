"""LoanLens web service (FastAPI), the one process deployed to Cloud Run."""

from __future__ import annotations

import asyncio
import json
import os
from typing import AsyncIterator

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from loanlens import pipeline, settings
from loanlens.extract import Document, password_protected, unlock

HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "demo")
MAX_BYTES = 15 * 1024 * 1024
SAMPLES = {
    "home": ["home_key_fact_statement.pdf", "home_loan_statement.pdf"],
    "personal": ["personal_key_fact_statement.pdf", "personal_loan_statement.pdf"],
    "car": ["car_key_fact_statement.pdf", "car_loan_statement.pdf"],
}
DEMO_FILES = [name for files in SAMPLES.values() for name in files]
LANGUAGES = {"English", "Hindi", "Tamil", "Telugu", "Kannada", "Malayalam", "Marathi", "Bengali", "Gujarati"}
# Each check makes several paid model calls on the owner's key; a public URL must not run them without limit.
MAX_CHECKS = int(os.environ.get("LOANLENS_MAX_CHECKS", "3"))
_slots = asyncio.Semaphore(MAX_CHECKS)

app = FastAPI(title="LoanLens")


def sniff(data: bytes) -> str | None:
    """The file's type from its own first bytes; the name and the browser's label are not trusted."""
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


async def _take_slot() -> None:
    if _slots.locked():
        raise HTTPException(429, "LoanLens is busy with other checks right now. Please try again in a minute.")
    await _slots.acquire()


async def _events(docs: list[Document], language: str) -> AsyncIterator[bytes]:
    try:
        async for event in pipeline.run(docs, language):
            yield (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8")
    finally:
        _slots.release()  # also when the browser goes away mid-check


def _language(value: str) -> str:
    return value if value in LANGUAGES else "English"


@app.get("/api/health")
def health() -> dict[str, object]:
    return {"ok": True, "agent": "Google ADK", "model": settings.MODEL, "check_model": settings.CHECK_MODEL,
            "key_set": settings.key_set()}


@app.post("/api/check")
async def check(files: list[UploadFile] = File(...), language: str = Form("English"),
                password: str = Form("")) -> StreamingResponse:
    if not files or len(files) > 5:
        raise HTTPException(400, "Upload between one and five files.")
    docs = []
    for f in files:
        name = f.filename or "document"
        if f.size is not None and f.size > MAX_BYTES:
            raise HTTPException(400, f"{name} is larger than 15 MB.")
        data = await f.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(400, f"{name} is larger than 15 MB.")
        mime = sniff(data)
        if mime is None:
            raise HTTPException(400, f"{name} isn’t a PDF or a photo (PNG, JPEG or WebP).")
        if mime == "application/pdf" and password_protected(data):
            if not password:
                raise HTTPException(400, f"{name} is protected with a password. Enter it under “My PDF has a "
                                         "password” and run the check again.")
            opened = unlock(data, password)
            if opened is None:
                raise HTTPException(400, f"That password didn’t open {name}. Check it and try again.")
            data = opened
        docs.append(Document(name=name, mime_type=mime, data=data))
    await _take_slot()
    return StreamingResponse(_events(docs, _language(language)), media_type="application/x-ndjson")


@app.post("/api/demo")
async def demo(language: str = Form("English"), sample: str = Form("home")) -> StreamingResponse:
    if sample not in SAMPLES:
        raise HTTPException(400, "There is no such sample loan.")
    docs = []
    for name in SAMPLES[sample]:
        with open(os.path.join(DEMO, name), "rb") as fh:
            docs.append(Document(name=name, mime_type="application/pdf", data=fh.read()))
    await _take_slot()
    return StreamingResponse(_events(docs, _language(language)), media_type="application/x-ndjson")


@app.get("/demo/{name}")
def demo_file(name: str) -> FileResponse:
    if name not in DEMO_FILES:
        raise HTTPException(404)
    return FileResponse(os.path.join(DEMO, name), media_type="application/pdf")


app.mount("/", StaticFiles(directory=os.path.join(HERE, "static"), html=True), name="static")
