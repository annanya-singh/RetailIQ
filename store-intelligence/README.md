# Store Intelligence API

Real-time retail analytics from CCTV footage. Built for the Purplle Tech Challenge 2026.

## Quick Start (5 Commands)

```bash
# 1. Clone the repository
git clone <your-repo-url>
cd store-intelligence

# 2. Place CCTV clips
# Copy your clips into: ../CCTV\ Footage/
# The pipeline expects: CAM 1.mp4 through CAM 5.mp4

# 3. Start the API
sudo docker compose up -d api

# 4. Verify it's running
curl http://localhost:8000/health

# 5. Run the detection pipeline (generates events from clips)
# Choose one:
sudo docker compose --profile run-pipeline run --rm pipeline
# OR via the convenience script:
bash pipeline/run.sh
```

## Accessing the API

Once running:

| Resource | URL |
|----------|-----|
| API Documentation | http://localhost:8000/docs |
| Health Check | http://localhost:8000/health |
| Store Metrics | http://localhost:8000/stores/ST1008/metrics |
| Conversion Funnel | http://localhost:8000/stores/ST1008/funnel |
| Zone Heatmap | http://localhost:8000/stores/ST1008/heatmap |
| Anomaly Detection | http://localhost:8000/stores/ST1008/anomalies |

## Running the Detection Pipeline

### Via Docker (recommended)

```bash
# Process all clips and output to data/events/events.jsonl
sudo docker compose --profile run-pipeline run --rm pipeline \
    --input /app/clips \
    --output /app/data/events/events.jsonl \
    --fps 3
```

### Feeding Events into the API

```bash
# After pipeline completes, ingest events:
python3 -c "
import json, requests
with open('data/events/events.jsonl') as f:
    batch = [json.loads(line) for line in f]
# Send in batches of 500
for i in range(0, len(batch), 500):
    resp = requests.post('http://localhost:8000/events/ingest',
                        json=batch[i:i+500])
    print(f'Batch {i//500}: {resp.json()}')
"
```

## Architecture

See [docs/DESIGN.md](docs/DESIGN.md) for the full architecture overview.

Key decisions are documented in [docs/CHOICES.md](docs/CHOICES.md).

## Running Tests

```bash
# Install test dependencies
pip install -r requirements.txt

# Run with coverage
cd store-intelligence && python -m pytest tests/ -v --cov=app --cov=pipeline --cov-report=term-missing
```

## Live Dashboard

```bash
# Start the dashboard (requires API to be running)
sudo docker compose --profile dashboard up -d dashboard
```

Or run directly:
```bash
cd store-intelligence && python dashboard/dashboard.py
```

## Project Structure

```
store-intelligence/
├── pipeline/           # Detection pipeline
│   ├── detect.py       # Main detection orchestration
│   ├── tracker.py      # ByteTrack + appearance ReID
│   ├── zone.py         # Zone polygon classification
│   ├── staff.py        # Staff uniform detection
│   ├── emit.py         # Event schema + JSONL output
│   └── run.sh          # Convenience script
├── app/                # FastAPI application
│   ├── main.py         # App entrypoint + middleware
│   ├── models.py       # Pydantic schemas
│   ├── db.py           # SQLite setup
│   ├── ingestion.py    # Event ingestion endpoint
│   ├── metrics.py      # Store metrics endpoint
│   ├── funnel.py       # Conversion funnel endpoint
│   ├── heatmap.py      # Zone heatmap endpoint
│   ├── anomalies.py    # Anomaly detection endpoint
│   ├── health.py       # Health check endpoint
│   └── logging_config.py  # Structured logging
├── dashboard/          # Live terminal dashboard
├── data/               # Store config + output
├── tests/              # Test suite
├── docs/               # Design documentation
├── docker-compose.yml
├── Dockerfile
└── README.md
```

## Docker Compose Services

| Service | Profile | Command |
|---------|---------|---------|
| `api` | (default) | `docker compose up -d api` |
| `pipeline` | run-pipeline | `docker compose --profile run-pipeline run --rm pipeline` |
| `dashboard` | dashboard | `docker compose --profile dashboard up -d dashboard` |

## Requirements

- Docker & Docker Compose
- 8+ GB RAM recommended
- No GPU required (CPU inference)
- 2+ GB free disk for Docker images + model cache

## Note on Docker Permissions

If you encounter `permission denied` for Docker, prefix commands with `sudo` or add your user to the docker group:

```bash
sudo usermod -aG docker $USER
# Log out and back in for changes to take effect
```
