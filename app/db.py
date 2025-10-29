# app/db.py
"""
Database connection and query execution utilities.
Supports: sqlite, postgres, mysql (via SQLAlchemy).

This module builds SQLAlchemy engine dynamically from env vars.
It exposes `execute_readonly_sql(sql)` and `execute_sql(sql)`.

By default only read queries (SELECT / WITH / EXPLAIN / PRAGMA) are allowed.
Set ALLOW_WRITE_SQL=true if you understand the risk and want to allow non-read statements.
"""

import os, uuid
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.engine import Engine
from typing import List, Any, Dict

DB_TYPE = os.getenv("DB_TYPE", "mysql").lower()
MAX_ROWS = int(os.getenv("MAX_ROWS", "500"))
ALLOW_WRITE_SQL = os.getenv("ALLOW_WRITE_SQL", "false").lower() in ("1", "true", "yes")

_engine: Engine = None

def get_database_url() -> str:
    if DB_TYPE == "sqlite":
        sqlite_file = os.getenv("SQLITE_FILE", "./data/app.db")
        return f"sqlite:///{sqlite_file}"
    elif DB_TYPE in ("postgres", "postgresql"):
        user = os.getenv("DB_USER", "postgres")
        pw = os.getenv("DB_PASSWORD", "")
        host = os.getenv("DB_HOST", "localhost")
        port = os.getenv("DB_PORT", "5432")
        name = os.getenv("DB_NAME", "postgres")
        return f"postgresql+psycopg2://{user}:{pw}@{host}:{port}/{name}"
    elif DB_TYPE == "mysql":
        user = os.getenv("DB_USER", "root")
        pw = os.getenv("DB_PASSWORD", "root")
        host = os.getenv("DB_HOST", "localhost")
        port = os.getenv("DB_PORT", "3306")
        name = os.getenv("DB_NAME", "company_db")
        return f"mysql+pymysql://{user}:{pw}@{host}:{port}/{name}"
    else:
        raise ValueError(f"Unsupported DB_TYPE: {DB_TYPE}")

def get_engine() -> Engine:
    global _engine
    if _engine is None:
        db_url = get_database_url()
        _engine = create_engine(db_url, future=True)
    return _engine

def is_read_query(sql: str) -> bool:
    s = sql.strip().lower()
    for prefix in ("select", "with", "explain", "pragma"):
        if s.startswith(prefix):
            return True
    return False

def execute_sql(sql: str) -> Dict[str, Any]:
    engine = get_engine()
    if not is_read_query(sql) and not ALLOW_WRITE_SQL:
        raise PermissionError("Only read-only queries are allowed. Set ALLOW_WRITE_SQL=true to override.")

    with engine.connect() as conn:
        result = conn.execute(text(sql))
        if result.returns_rows:
            rows = result.fetchall()
            columns = result.keys()
            row_dicts = [dict(zip(columns, r)) for r in rows]
            if len(row_dicts) > MAX_ROWS:
                row_dicts = row_dicts[:MAX_ROWS]
            return {"rows": row_dicts, "columns": list(columns), "rowcount": len(row_dicts)}
        else:
            return {"rows": [], "columns": [], "rowcount": result.rowcount}

def get_schema_details(schema: str = None) -> Dict[str, list]:
    """
    Fetch tables and columns dynamically using SQLAlchemy inspector.
    Works for SQLite, MySQL, and PostgreSQL.
    """
    engine = get_engine()
    inspector = inspect(engine)
    schema_info = {}

    if DB_TYPE == "sqlite":
        tables = inspector.get_table_names()
    else:
        # for MySQL/Postgres
        tables = inspector.get_table_names(schema=schema)

    for table in tables:
        columns = [col["name"] for col in inspector.get_columns(table, schema=schema)]
        schema_info[table] = columns

    return schema_info

# --- Chat session helper functions ---
def create_chat_session(session_name: str):
    session_id = str(uuid.uuid4())
    sql = text("INSERT INTO chat_sessions (session_id, session_name) VALUES (:id, :name)")
    with get_engine().begin() as conn:
        conn.execute(sql, {"id": session_id, "name": session_name})
        conn.commit()
    return session_id


def get_chat_sessions(limit=20):
    sql = text("SELECT session_id, session_name, created_at FROM chat_sessions ORDER BY created_at DESC LIMIT :limit")
    with get_engine().connect() as conn:
        rows = conn.execute(sql, {"limit": limit}).fetchall()
        return [dict(r._mapping) for r in rows]


def save_message(session_id: str, role: str, content: str, message_id: str):
    sql = text("INSERT INTO chat_messages (message_id, session_id, role, content) VALUES (:message_id, :session_id, :role, :content)")
    with get_engine().begin() as conn:
        conn.execute(sql, {"session_id": session_id,"message_id": message_id, "role": role, "content": content})
        conn.commit()


def get_chat_history(session_id: str, limit=10):
    sql = text("""
        SELECT session_id, message_id, role, content FROM chat_messages 
        WHERE session_id = :sid ORDER BY created_at DESC LIMIT :limit
    """)
    with get_engine().connect() as conn:
        rows = conn.execute(sql, {"sid": session_id, "limit": limit}).fetchall()
        return [{"role": r.role, "content": r.content} for r in rows]
    
def update_chat_feedback(session_id: str, message_id: str, feedback: str):
    """
    feedback ∈ {"approved", "disapproved"}
    """
    with get_engine().connect() as conn:
        conn.execute(
            text("UPDATE chat_messages SET feedback = :feedback WHERE session_id = :session_id AND message_id = :message_id"),
            {"feedback": feedback, "message_id": message_id, "session_id": session_id}
        )
        conn.commit()
    return {"status": "ok", "feedback": feedback}

def delete_session(session_id: str):
    """
    Delete a chat session and all its messages.
    """
    with get_engine().begin() as conn:
        # Delete all messages belonging to the session
        conn.execute(text("DELETE FROM chat_messages WHERE session_id = :sid"), {"sid": session_id})
        # Delete the session itself
        conn.execute(text("DELETE FROM chat_sessions WHERE session_id = :sid"), {"sid": session_id})
        conn.commit()
    return {"status": "ok", "session_id": session_id, "message": "Session deleted successfully"}