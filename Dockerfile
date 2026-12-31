# =============================================================
# Multi-stage Dockerfile (ShelfAware v2.0 - ARM64 / Raspberry Pi 5 Optimized)
# =============================================================

FROM python:3.13.2-slim-bookworm AS base
WORKDIR /app

RUN apt-get update && apt-get install -y \
    curl \
    --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

# uv (package manager)
RUN curl -LsSf https://astral.sh/uv/install.sh | sh \
    && mv /root/.local/bin/uv /usr/local/bin/uv \
    && mv /root/.local/bin/uvx /usr/local/bin/uvx

ENV PATH="/app/.venv/bin:$PATH"

COPY pyproject.toml uv.lock ./

# === Local SLM Server (llama.cpp C++ binary with OpenBLAS, pinned release tag) ===
FROM base AS llm
ARG LLAMA_CPP_TAG=b4760

RUN apt-get update && apt-get install -y \
    git \
    build-essential \
    cmake \
    libopenblas-dev \
    curl \
    pkg-config \
    --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

RUN git clone --depth 1 --branch "${LLAMA_CPP_TAG}" https://github.com/ggml-org/llama.cpp \
    && cd llama.cpp \
    && cmake -B build \
        -DGGML_BLAS=ON -DGGML_BLAS_VENDOR=OpenBLAS \
        -DBUILD_SHARED_LIBS=OFF \
    && cmake --build build --config Release -j$(nproc) --target llama-server \
    && cp build/bin/llama-server /usr/local/bin/llama-server \
    && cd .. \
    && rm -rf llama.cpp

EXPOSE 8001
CMD ["llama-server", "--host", "0.0.0.0", "--port", "8001", "--model", "/models/gemma-2-2b-jpn-it-Q4_K_M.gguf", "--ctx-size", "4096", "--n-gpu-layers", "0"]

# === RAG & Digital Twin API (Lightweight ONNX Runtime, zero PyTorch/ChromaDB) ===
FROM base AS api
RUN uv sync --extra api --no-dev
COPY src/ ./src/
COPY scripts/ ./scripts/
EXPOSE 8000
CMD ["uv", "run", "uvicorn", "src.shelf_aware.main:app", "--host", "0.0.0.0", "--port", "8000"]

# === Benchmark Runner (api + dev deps + tests) ===
FROM base AS benchmark
RUN uv sync --extra api
COPY src/ ./src/
COPY tests/ ./tests/
CMD ["uv", "run", "pytest", "tests/benchmark/", "-v", "-s", "-m", "benchmark"]
