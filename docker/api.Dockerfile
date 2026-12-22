FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web .
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY requirements-api.txt .
RUN pip install --no-cache-dir --retries 10 -r requirements-api.txt
COPY auditlens/__init__.py auditlens/schema.py auditlens/
COPY api api
COPY tests/test_api.py tests/
COPY --from=web /web/dist web/dist
USER nobody
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
