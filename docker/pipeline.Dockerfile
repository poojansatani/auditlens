FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends default-jre-headless procps \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-pipeline.txt .
# PySpark is a 450 MB download; resuming keeps a slow network from failing the build.
RUN pip install --no-cache-dir -U pip \
    && pip install --no-cache-dir --retries 10 --resume-retries 50 -r requirements-pipeline.txt
COPY auditlens auditlens
COPY tests tests
CMD ["python", "-m", "auditlens.pipeline"]
