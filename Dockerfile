FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
	PYTHONUNBUFFERED=1

# ffmpeg is required for video keyframe extraction (services/video.py)
RUN apt-get update \
	&& apt-get install -y --no-install-recommends ffmpeg \
	&& rm -rf /var/lib/apt/lists/*

# install deps first (layer cache — only re-runs when lockfile changes)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# copy only runtime source files
COPY main.py config.py persona.py alembic.ini ./
COPY handlers ./handlers
COPY services ./services
COPY agent ./agent
COPY yuko ./yuko
# Support /docs reads architecture.md from disk inside the image
COPY docs ./docs

# create runtime data dir and run as non-root
RUN useradd --create-home --shell /bin/bash appuser \
	&& mkdir -p /app/data \
	&& chown -R appuser:appuser /app
USER appuser

# data/ is a volume — SQLite yuko.db (live bot / importer source) persists across restarts.
# Compose mounts ./data and runs the rewrite via: python -m yuko.main
VOLUME ["/app/data"]

CMD ["python", "main.py"]
