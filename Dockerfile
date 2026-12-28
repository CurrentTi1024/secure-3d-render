# Use an approved immutable base digest via --build-arg PYTHON_BASE for release.
ARG PYTHON_BASE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
ARG NODE_BASE=node:24.24.0-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202
FROM ${NODE_BASE} AS glb-compat
WORKDIR /glb_compat
COPY glb_compat/package*.json ./
RUN npm ci --omit=dev --ignore-scripts --no-audit --no-fund
COPY glb_compat/normalize.mjs ./

FROM ${PYTHON_BASE}

WORKDIR /app
RUN apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install -y --no-install-recommends libosmesa6 libgl1 libx11-6 libxext6 libxrender1 && rm -rf /var/lib/apt/lists/*
COPY requirements-prod.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements-prod.txt
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src \
    PIP_DISABLE_PIP_VERSION_CHECK=1 RENDER_DEVICE=cpu \
    GALLIUM_DRIVER=llvmpipe LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=1 \
    VTK_SMP_MAX_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 WORKER_MAX_INFLIGHT=1 \
    WORKER_HARD_EXIT_ON_STALL=1
COPY --from=glb-compat /usr/local/bin/node /usr/local/bin/node
COPY --from=glb-compat /glb_compat /app/glb_compat
COPY src ./src
USER 10001:10001
EXPOSE 8921
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 CMD ["python", "-c", "import json,urllib.request; r=json.load(urllib.request.urlopen('http://127.0.0.1:8921/health/ready',timeout=2)); assert r['code']==0 and r['data']['ready'] is True"]
CMD ["python", "-m", "uvicorn", "workshop_render.main:app", "--host", "0.0.0.0", "--port", "8921", "--no-proxy-headers", "--timeout-graceful-shutdown", "15"]
