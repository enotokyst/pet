FROM python:3.13-slim-bookworm
LABEL org.opencontainers.image.source="https://github.com/enotokyst/pet"
LABEL org.opencontainers.image.description="PresentAI FastAPI presentation builder"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
# Native libraries for Pillow/rembg and fonts for Cyrillic slide rendering.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 libglib2.0-0 libgl1 fonts-dejavu-core fonts-liberation \
    && rm -rf /var/lib/apt/lists/*
COPY requirements/runtime.txt ./requirements.txt
RUN pip install -r requirements.txt
RUN useradd --create-home --uid 10001 presentai
COPY --chown=presentai:presentai app ./app
COPY --chown=presentai:presentai scripts/prepare_database.py scripts/schema_postgres.sql ./scripts/
COPY --chown=presentai:presentai run.py ./
RUN mkdir -p uploads generated /home/presentai/.u2net && chown -R presentai:presentai /app /home/presentai/.u2net
USER presentai
ENV HOST=0.0.0.0 PORT=8000 WEB_WORKERS=1 APP_RELOAD=0
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1
CMD ["python", "run.py"]
