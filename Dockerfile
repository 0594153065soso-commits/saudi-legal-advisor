FROM python:3.13-slim
WORKDIR /app
COPY requirements.lock requirements-collect.txt ./
RUN pip install --no-cache-dir -r requirements.lock -r requirements-collect.txt
COPY app ./app
COPY static ./static
COPY scripts ./scripts
COPY run_local.py ./
# scripts/collect.py وscripts/backup.py يعملان داخل الحاوية بالمستخدم نفسه
RUN useradd --uid 1000 --create-home app && mkdir -p /data/files && chown -R 1000:1000 /data
ENV APP_ENV=production DATABASE_PATH=/data/app.db STORAGE_DIR=/data/files PYTHONUNBUFFERED=1
VOLUME ["/data"]
EXPOSE 8000
USER 1000
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health', timeout=8)"]
# عملية واحدة: قاعدة SQLite وفهرس البحث في الذاكرة لا يُقسمان على عمليات. عنوان الزائر من FORWARDED_ALLOW_IPS وحده.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
