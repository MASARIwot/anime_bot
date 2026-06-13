FROM python:3.11-slim

WORKDIR /app

# install deps first (layer cache — only re-runs when lockfile changes)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# copy source
COPY . .

# data/ is a volume — menu.json and user memory persist across restarts
VOLUME ["/app/data"]

CMD ["python", "main.py"]
