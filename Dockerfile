# syntax=docker/dockerfile:1

# Stage 1: install the dependencies into /deps. Nothing from this stage ships except /deps.
FROM python:3.12-slim AS build
ENV PIP_NO_CACHE_DIR=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt --target /deps

# Stage 2: the runtime image.
FROM python:3.12-slim
# PATH: pip --target puts the uvicorn program in /deps/bin, which isn't on the default PATH.
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/deps PATH=/deps/bin:$PATH
RUN useradd -u 10001 -r -s /usr/sbin/nologin appuser
WORKDIR /app
COPY --from=build /deps /deps
COPY src/ ./src/
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request, sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/healthz').status == 200 else 1)"
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
