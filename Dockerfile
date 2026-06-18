FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
	PYTHONUNBUFFERED=1

# install deps first (layer cache — only re-runs when lockfile changes)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# copy only runtime source files
COPY main.py config.py persona.py ./
COPY handlers ./handlers
COPY services ./services

# create runtime data dir and run as non-root
RUN useradd --create-home --shell /bin/bash appuser \
	&& mkdir -p /app/data \
	&& chown -R appuser:appuser /app
USER appuser

# data/ is a volume — menu.json and user memory persist across restarts
VOLUME ["/app/data"]

CMD ["python", "main.py"]
