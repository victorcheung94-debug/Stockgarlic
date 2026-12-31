FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 monitor
COPY monitor.py worker.py ./
COPY extra_sources.example.json ./
COPY seen.json /app/seed.json
ENV SEED_FILE=/app/seed.json
USER monitor
CMD ["python","worker.py"]
