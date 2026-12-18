# Same image runs both processes:
#   api    : uvicorn covlens.api.main:app --host 0.0.0.0 --port 8000
#   worker : python -m covlens.worker
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1
RUN pip install --no-cache-dir uv==0.5.*
WORKDIR /app
COPY pyproject.toml ./
# The embed extra (onnxruntime, tokenizers) is for the worker's bge-m3; the api shares the image.
RUN uv pip install --system --no-cache -r pyproject.toml --extra embed
COPY src ./src
COPY alembic.ini* ./
COPY migrations ./migrations
RUN uv pip install --system --no-cache --no-deps .
RUN useradd --create-home app
USER app
EXPOSE 8000
# bge-m3 model files are NOT baked into the image (02 §6): mount at /opt/covlens/models/bge-m3
CMD ["uvicorn", "covlens.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
