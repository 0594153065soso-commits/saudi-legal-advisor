FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY static ./static
COPY scripts ./scripts
ENV APP_ENV=production SEED_DEMO_DATA=false DATABASE_PATH=/data/app.db STORAGE_DIR=/data/files
VOLUME ["/data"]
EXPOSE 8000
USER 1000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
