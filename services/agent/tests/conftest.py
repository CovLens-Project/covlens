import os

# Tests never call real LLMs, embedders or external services.
os.environ.setdefault("LLM_BACKEND", "fake")
os.environ.setdefault("EMBEDDER", "fake")
