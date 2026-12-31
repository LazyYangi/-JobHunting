# Local Job Collector

A local Python tool for collecting job listings, viewing job details, filtering and deduplicating results, and saving them in SQLite. The project includes a browser dashboard and a command-line collector.

## Requirements

- Python 3.10 or newer
- [uv](https://docs.astral.sh/uv/)
- An account session with access to the supported job-list endpoints

## Quick start

```bash
uv sync --locked
cp config.example.json config.json
cp matching.example.json matching.json
```

Put your own current session values in `config.json`, then start the local dashboard:

```bash
uv run --locked panel.py --open
```

The dashboard listens on `http://127.0.0.1:8765/`. To run the command-line collector instead:

```bash
uv run main.py --page 1 --page-size 20 --limit 20 -o jobs.json
```

The command refuses to overwrite an existing output file. Credentials can also be supplied with `ZHIPIN_MPT` and `ZHIPIN_WT2` environment variables.

Edit `matching.json` to set the minimum salary, preferred cities and weights, accepted education labels, experience ceiling, and whether to exclude deep AI roles. Matching detects file changes automatically. Keep your profile file local; only `matching.example.json` belongs in the repository.

## Docker

Docker Engine and the Compose plugin are required. Create a local environment file, add your own current session values, and start the container:

```bash
cp .env.example .env
cp matching.example.json matching.json
docker compose up -d --build
```

Open `http://127.0.0.1:8766/`. The dashboard port is published on localhost only; port 8766 keeps it separate from a native instance on 8765. SQLite data is kept in the named `panel_data` volume across container rebuilds. To stop the service, run `docker compose down`. To also remove its database and history, run `docker compose down -v`.

Check container output with `docker compose logs -f`. After changing credentials in `.env`, recreate the container with `docker compose up -d --force-recreate`.

## Features

- Collects listing cards and requests details for selected jobs.
- Applies local filters for salary, city, experience, education, company, industry, company size, and keywords.
- Deduplicates jobs by their stable listing ID and stores dashboard history in SQLite.
- Exports filtered results as JSON or CSV.
- Supports scheduled collection. Scheduling starts paused on a fresh install.
- Keeps collection data and account credentials on the local machine.

The listing endpoint returns the feed available to the signed-in account. Collection filters run locally and do not change the platform's recommendation feed. The collector currently requests the endpoint's first page by default; additional pages can be configured in the dashboard.

## Data and credentials

`config.json` contains account session credentials. `.panel/` contains the local database, collection history, contact state, and service logs. `jobs*.json` may contain collected job descriptions. These files are excluded from Git. Do not commit or share them.

The dashboard binds to localhost by default. Keep it on a trusted machine. Collection does not contact recruiters. The optional communication controls make requests only when explicitly activated in the dashboard.

## Development

```bash
uv sync --locked
uv run panel.py
```

The offline test suite can be run with:

```bash
uv run --locked python -m unittest -v
```

## Project layout

- `main.py` — HTTP client and command-line entry point
- `collector.py` — filtering and collection flow
- `panel.py` — local Flask dashboard and SQLite persistence
- `matching.py` — job-fit rule engine
- `matching.example.json` — public, non-personal matching profile template
- `static/` — dashboard assets
- `schema.sql`, `queries.sql` — database schema and read-only query examples
- `config.example.json` — empty credential template
- `Dockerfile`, `compose.yaml`, `.env.example` — optional Docker setup

The job service may change its endpoints or response format at any time. This project is an independent local client and is not affiliated with the job platform.
