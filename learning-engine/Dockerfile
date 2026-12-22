FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    curl ca-certificates unzip \
    && curl -LO "https://dl.k8s.io/release/$(curl -Ls https://dl.k8s.io/release/stable.txt)/bin/linux/$(dpkg --print-architecture)/kubectl" \
    && chmod +x kubectl && mv kubectl /usr/local/bin/ \
    && curl "https://awscli.amazonaws.com/awscli-exe-linux-$(uname -m).zip" -o awscli.zip \
    && unzip -q awscli.zip && ./aws/install && rm -rf awscli.zip aws \
    && apt-get purge -y unzip && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

RUN pip install uv

COPY pyproject.toml .
RUN uv sync --no-dev

COPY . .

ENV PYTHONPATH=/app

CMD ["uv", "run", "uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8002"]
