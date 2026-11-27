FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py ./
COPY loanlens ./loanlens
COPY static ./static
COPY demo/key_fact_statement.pdf demo/loan_statement.pdf ./demo/

RUN useradd --create-home loanlens
USER loanlens

# Cloud Run sets PORT
CMD exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8080}
