FROM python:3.11-slim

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
COPY main.py config.py persona.py ./
COPY handlers ./handlers
COPY services ./services
COPY agent ./agent

# create runtime data dir and run as non-root
RUN useradd --create-home --shell /bin/bash appuser \
	&& mkdir -p /app/data \
	&& chown -R appuser:appuser /app
USER appuser

# data/ is a volume — yuko.db (menu, blocklist, per-user memory) persists across restarts
VOLUME ["/app/data"]

CMD ["python", "main.py"]
