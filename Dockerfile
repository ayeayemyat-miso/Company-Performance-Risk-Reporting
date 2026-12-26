FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config config
COPY sql sql
COPY reporting reporting
# Run as a normal user, not as root
RUN useradd --create-home app && mkdir -p /data && chown app /data
USER app
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"]
CMD ["uvicorn", "reporting.api:app", "--host", "0.0.0.0", "--port", "8000"]
