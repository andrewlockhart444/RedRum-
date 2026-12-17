FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 REDRUM_DB=/data/paper.sqlite
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown 10001:10001 /data
COPY *.py dashboard.html closing.html ./
USER 10001:10001
CMD ["python", "worker.py", "paper", "--port", "0"]
