FROM mcr.microsoft.com/playwright/python:v1.49.0-noble

WORKDIR /app

RUN pip install --no-cache-dir playwright==1.49.0 pyyaml pymupdf psycopg[binary]

COPY config ./config
COPY skills ./skills
COPY services/collector ./services/collector

ENTRYPOINT ["python", "-m", "services.collector"]