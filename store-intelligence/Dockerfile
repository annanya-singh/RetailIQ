FROM python:3.10-slim-bookworm AS base

RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libgl1-mesa-glx \
    libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Upgrade pip to avoid resolution issues with older pip 23
RUN pip3 install --no-cache-dir --upgrade pip

# Copy only requirements first for layer caching
COPY requirements.txt .

# Install CPU-only PyTorch first. Once installed, pip skips it
# when resolving requirements.txt (no --extra-index-url needed).
RUN pip3 install --no-cache-dir torch torchvision --index-url https://download.pytorch.org/whl/cpu
RUN pip3 install --no-cache-dir -r requirements.txt

# ========== Pipeline stage ==========
FROM base AS pipeline

COPY pipeline/ /app/pipeline/
COPY data/ /app/data/

ENTRYPOINT ["python3", "/app/pipeline/run.py"]

# ========== API stage ==========
FROM base AS api

COPY app/ /app/app/
COPY data/ /app/data/

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ========== Dashboard stage ==========
FROM base AS dashboard

COPY dashboard/ /app/dashboard/
COPY app/ /app/app/
COPY data/ /app/data/

CMD ["python3", "-u", "/app/dashboard/dashboard.py"]
