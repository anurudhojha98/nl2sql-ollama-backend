NL → SQL Backend (Ollama) - Quickstart
=====================================

Prereqs:
- Python 3.10+
- Ollama installed & a local model available (e.g., 'mistral')
  - Ensure Ollama HTTP API is available at the URL in OLLAMA_API_URL (default: http://localhost:11434)

Install:
  python -m venv venv
  source venv/bin/activate
  pip install -r requirements.txt

Configure:
  cp .env.example .env
  Edit environment variables.

Initialize SQLite (if using sqlite):
  mkdir -p data
  sqlite3 data/app.db "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, created_at TEXT);"
  sqlite3 data/app.db "INSERT INTO users (name, created_at) VALUES ('Alice','2025-10-17'),('Bob','2025-10-16');"

Run:
  uvicorn app.main:app --reload --port 8000

Endpoints:
- POST /generate-sql  { "query": "list users created in last 7 days" }
- POST /run-sql       { "sql": "SELECT * FROM users;" }
- POST /ask           { "query": "show number of users created per day" }

Security:
- By default only read queries (SELECT/WITH/EXPLAIN/PRAGMA) are allowed.
- To allow write queries enable the env var ALLOW_WRITE_SQL=true (NOT recommended in public deployments).

Notes:
- The Ollama response format varies across versions. If you get unexpected output, inspect the raw HTTP response from Ollama and adapt `app/ai.py`.
