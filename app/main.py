# app/main.py
"""
FastAPI app implementing endpoints:
- POST /generate-sql -> returns SQL for natural language
- POST /run-sql -> run a SQL statement and return rows
- POST /ask -> generate SQL, run, and summarize result

Run:
  pip install -r requirements.txt
  uvicorn app.main:app --reload --port 8000
"""

import os, uuid
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from app.schemas import (
    GenerateSQLRequest, GenerateSQLResponse,
    RunSQLRequest, RunSQLResponse,
    AskRequest, AskResponse
)
from app.ai import generate_text
from app.db import execute_sql,  create_chat_session, save_message, get_chat_history,get_chat_sessions, update_chat_feedback, delete_session
from app.utils import build_sql_generation_prompt,build_sql_generation_prompt1, build_summary_prompt,build_summary_prompt1
import logging
from fastapi.responses import StreamingResponse
import json
import re
import requests
import asyncio
from decimal import Decimal
from app.db import get_schema_details 
logger = logging.getLogger(__name__)

app = FastAPI(title="NL → SQL (Ollama) Backend")
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional

class AskRequest(BaseModel):
    query: str
    db_dialect: Optional[str] = "mysql"
    session_id: Optional[str] = None
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # or your frontend URL like ["http://localhost:5173"]
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("nl2sql")


OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "mistral:7b-instruct-q4_K_M")
MAX_GEN_TOKENS = int(os.getenv("MAX_GEN_TOKENS", "256"))
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")
TIMEOUT = 120
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")
# @app.post("/generate-sql", response_model=GenerateSQLResponse)
# def generate_sql(payload: GenerateSQLRequest):
#     """
#     Convert natural language to SQL using Ollama.
#     Returns {"sql": "<SQL string>"}.
#     """
#     prompt = build_sql_generation_prompt(
#         nl_query=payload.query,
#         db_dialect=payload.db_dialect or "ansi_sql",
#         table_names=payload.table_names or None
#     )

#     try:
#         sql_text = generate_text(prompt, model=OLLAMA_MODEL, max_tokens=MAX_GEN_TOKENS, temperature=0.0)
#     except Exception as e:
#         logger.exception("Ollama generate failed")
#         raise HTTPException(status_code=500, detail=str(e))

#     # Basic clean-up: take only the first SQL-looking line/block
#     sql_text = sql_text.strip()
#     # If the model included extra commentary, try to extract the SQL block heuristically
#     # We'll remove surrounding backticks or markdown if present:
#     if sql_text.startswith("```") and "```" in sql_text[3:]:
#         sql_text = sql_text.split("```")[1].strip()
#     # also remove single-backtick wrapping
#     if sql_text.startswith("`") and sql_text.endswith("`"):
#         sql_text = sql_text[1:-1].strip()

#     # final return
#     return GenerateSQLResponse(sql=sql_text)
@app.post("/generate-sql", response_model=GenerateSQLResponse)
def generate_sql(payload: GenerateSQLRequest):
    """
    Convert natural language to SQL using Ollama or local LLM.
    Returns {"sql": "<SQL string>"}.
    
    Handles:
    - JSON token stream outputs (Mistral-style)
    - Markdown/code block wrappers
    - Extra commentary before/after SQL
    """

    prompt = build_sql_generation_prompt(
        nl_query=payload.query,
        db_dialect=payload.db_dialect or "ansi_sql"
    )

    try:
        sql_text = generate_text(prompt, model=OLLAMA_MODEL, max_tokens=MAX_GEN_TOKENS, temperature=0.0)
    except Exception as e:
        logger.exception("Text generation failed")
        raise HTTPException(status_code=500, detail=str(e))

    sql_text = sql_text.strip()

    # --- 1️⃣ Handle Mistral JSON token streams ---
    # If the output looks like JSON objects per line, merge 'response' fields
    try:
        lines = sql_text.splitlines()
        if all(line.strip().startswith("{") for line in lines if line.strip()):
            merged_sql = ""
            for line in lines:
                obj = json.loads(line)
                merged_sql += obj.get("response", "")
            sql_text = merged_sql
    except Exception:
        # fallback: leave original text if JSON parsing fails
        pass

    # --- 2️⃣ Remove Markdown/code block wrappers ---
    code_block_match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text, re.IGNORECASE)
    if code_block_match:
        sql_text = code_block_match.group(1).strip()

    # Remove single backticks
    if sql_text.startswith("`") and sql_text.endswith("`"):
        sql_text = sql_text[1:-1].strip()

    # --- 3️⃣ Optional: extract first SQL statement heuristically ---
    # Split by semicolon and take the first complete statement
    statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]
    if statements:
        sql_text = statements[0] + ";"

    return GenerateSQLResponse(sql=sql_text)


@app.post("/run-sql", response_model=RunSQLResponse)
def run_sql(req: RunSQLRequest):
    """
    Execute a SQL statement (read-only by default).
    Returns rows, columns, rowcount.
    """
    sql = req.sql
    try:
        result = execute_sql(sql)
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except Exception as e:
        logger.exception("DB execution error")
        raise HTTPException(status_code=500, detail=str(e))

    return RunSQLResponse(rows=result["rows"], columns=result["columns"], rowcount=result["rowcount"])

# @app.post("/ask", response_model=AskResponse)
# def ask(req: AskRequest):
#     """
#     Combined flow:
#     1) generate SQL for natural language (using table hints if provided)
#     2) execute SQL (read-only by default)
#     3) summarize results via Ollama
#     """
#     # 1) Generate SQL
#     gen_prompt = build_sql_generation_prompt(req.query, db_dialect=req.db_dialect or "ansi_sql")
#     try:
#         sql_text = generate_text(gen_prompt, model=OLLAMA_MODEL, max_tokens=MAX_GEN_TOKENS, temperature=0.0)
#     except Exception as e:
#         logger.exception("Ollama generate failed during /ask")
#         raise HTTPException(status_code=500, detail=str(e))

#     # clean
#     sql_text = sql_text.strip()
#     if sql_text.startswith("```") and "```" in sql_text[3:]:
#         sql_text = sql_text.split("```")[1].strip()
#     if sql_text.startswith("`") and sql_text.endswith("`"):
#         sql_text = sql_text[1:-1].strip()

#     # 2) Execute SQL
#     try:
#         res = execute_sql(sql_text)
#     except PermissionError as pe:
#         raise HTTPException(status_code=403, detail=str(pe))
#     except Exception as e:
#         logger.exception("DB execution error in /ask")
#         raise HTTPException(status_code=500, detail=str(e))

#     rows = res.get("rows", [])
#     cols = res.get("columns", [])
#     rowcount = res.get("rowcount", 0)

#     # 3) Summarize results using Ollama
#     summary_prompt = build_summary_prompt(req.query, sql_text, rows)
#     try:
#         summary = generate_text(summary_prompt, model=OLLAMA_MODEL, max_tokens=300, temperature=0.0)
#     except Exception as e:
#         logger.warning("Summary generation failed; returning empty summary")
#         summary = "Summary not available (error generating summary)."

#     return AskResponse(sql=sql_text, data=rows, columns=cols, rowcount=rowcount, summary=summary)
@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest):
    """
    Combined flow:
    1) generate SQL for natural language using live DB schema
    2) execute SQL (read-only by default)
    3) summarize results via Ollama
    """

    # --- 2️⃣ Build prompt including schema ---
    gen_prompt = build_sql_generation_prompt(
        nl_query=req.query,
        db_dialect=req.db_dialect or "mysql"
    )

    # --- 3️⃣ Generate SQL ---
    try:
        sql_text = generate_text(gen_prompt, model=OLLAMA_MODEL, max_tokens=MAX_GEN_TOKENS, temperature=0.0)
    except Exception as e:
        logger.exception("Ollama generate failed during /ask")
        raise HTTPException(status_code=500, detail=str(e))

    # --- 4️⃣ Clean SQL output ---
    sql_text = sql_text.strip()

    # Handle Mistral-style JSON token streams
    try:
        lines = sql_text.splitlines()
        if all(line.strip().startswith("{") for line in lines if line.strip()):
            merged_sql = ""
            for line in lines:
                obj = json.loads(line)
                merged_sql += obj.get("response", "")
            sql_text = merged_sql
    except Exception:
        pass

    # Remove markdown/code block wrappers
    code_block_match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text, re.IGNORECASE)
    if code_block_match:
        sql_text = code_block_match.group(1).strip()
    if sql_text.startswith("`") and sql_text.endswith("`"):
        sql_text = sql_text[1:-1].strip()

    # Optional: keep only the first statement
    statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]
    if statements:
        sql_text = statements[0] + ";"

    # --- 5️⃣ Execute SQL ---
    try:
        res = execute_sql(sql_text)
    except PermissionError as pe:
        raise HTTPException(status_code=403, detail=str(pe))
    except Exception as e:
        logger.exception("DB execution error in /ask")
        raise HTTPException(status_code=500, detail=str(e))

    rows = res.get("rows", [])
    cols = res.get("columns", [])
    rowcount = res.get("rowcount", 0)

    # --- 6️⃣ Summarize results via Ollama ---
    summary_prompt = build_summary_prompt(req.query, sql_text, rows)
    try:
        summary = generate_text(summary_prompt, model=OLLAMA_MODEL, max_tokens=300, temperature=0.0)
        # --- parse Mistral JSON token stream ---
        summary_lines = summary.splitlines()
        merged_summary = ""
        for line in summary_lines:
            line = line.strip()
            if not line:
              continue
            try:
                obj = json.loads(line)
                merged_summary += obj.get("response", "")
            except json.JSONDecodeError:
                merged_summary += line  # fallback in case it's plain text
    
         # Final cleanup: strip extra spaces
        summary = merged_summary.strip()
    except Exception as e:
        logger.warning("Summary generation failed; returning empty summary")
        summary = "Summary not available (error generating summary)."

    return AskResponse(
        sql=sql_text,
        data=rows,
        columns=cols,
        rowcount=rowcount,
        summary=summary
    )

@app.post("/ask/stream/v1")
async def ask_stream(req: AskRequest):
    """
    Stream Ollama's SQL generation and summarization step-by-step.
    """

    def event_stream():
        # --- Step 1️⃣: Build the prompt ---
        yield "🧠 Generating SQL from natural language...\n"
        gen_prompt = build_sql_generation_prompt(
            nl_query=req.query,
            db_dialect=req.db_dialect or "mysql"
        )

        ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")

        # --- Step 2️⃣: Stream SQL generation from Ollama ---
        sql_text = ""
        payload = {"model": OLLAMA_MODEL, "prompt": gen_prompt, "stream": True}

        with requests.post(ollama_url, json=payload, stream=True) as resp:
            for line in resp.iter_lines():
                if not line:
                    continue
                data = json.loads(line.decode("utf-8"))
                if "response" in data:
                    sql_text += data["response"]
                    yield data["response"]  # stream as it comes
                if data.get("done"):
                    break

        # --- Step 3️⃣: Clean SQL output ---
        yield "\n\n🧹 Cleaning SQL...\n"
        sql_text = sql_text.strip()
        code_block_match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text, re.IGNORECASE)
        if code_block_match:
            sql_text = code_block_match.group(1).strip()
        if sql_text.startswith("`") and sql_text.endswith("`"):
            sql_text = sql_text[1:-1].strip()
        statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]
        if statements:
            sql_text = statements[0] + ";"

        yield f"\n📜 Final SQL:\n{sql_text}\n\n"

        # --- Step 4️⃣: Execute SQL ---
        try:
            yield "⚙️ Executing SQL on database...\n"
            res = execute_sql(sql_text)
        except PermissionError as pe:
            yield f"\n❌ Permission error: {pe}\n"
            return
        except Exception as e:
            yield f"\n💥 DB execution error: {e}\n"
            return

        rows = res.get("rows", [])
        cols = res.get("columns", [])
        rowcount = res.get("rowcount", 0)
        yield f"✅ Query executed successfully — {rowcount} rows.\n\n"

        # --- Step 5️⃣: Summarize results via Ollama (streamed) ---
        summary_prompt = build_summary_prompt(req.query, sql_text, rows)
        yield "🧾 Generating summary...\n"

        summary_text = ""
        payload = {"model": OLLAMA_MODEL, "prompt": summary_prompt, "stream": True}

        with requests.post(ollama_url, json=payload, stream=True) as resp:
            for line in resp.iter_lines():
                if not line:
                    continue
                data = json.loads(line.decode("utf-8"))
                if "response" in data:
                    summary_text += data["response"]
                    yield data["response"]
                if data.get("done"):
                    break

        yield "\n\n✅ Stream finished.\n"

    return StreamingResponse(event_stream(), media_type="text/plain")
@app.post("/ask/stream/v2")
async def ask_stream(req: AskRequest):
    """
    Streaming version of /ask using Ollama HTTP API instead of SDK.
    1️⃣ Stream SQL generation
    2️⃣ Execute SQL
    3️⃣ Stream summary
    """

    def stream_ollama(prompt: str):
        """Stream chunks from Ollama HTTP API."""
        url = f"{OLLAMA_HOST}/api/generate"
        payload = {"model": OLLAMA_MODEL, "prompt": prompt, "stream": True}
        with requests.post(url, json=payload, stream=True) as resp:
            resp.raise_for_status()
            for line in resp.iter_lines():
                if line:
                    data = json.loads(line.decode("utf-8"))
                    if "response" in data:
                        yield data["response"]

    async def event_stream():
        try:
            # 🧠 Step 1 — Generate SQL
            yield "🧠 Generating SQL from natural language...\n"
            prompt = build_sql_generation_prompt(req.query, db_dialect=req.db_dialect or "mysql")

            sql_text = ""
            for chunk in stream_ollama(prompt):
                sql_text += chunk
                yield chunk
            yield "\n\n🧹 Cleaning SQL...\n"

            # --- Clean SQL ---
            sql_text = sql_text.strip()
            code_block_match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text)
            if code_block_match:
                sql_text = code_block_match.group(1).strip()
            if sql_text.startswith("`") and sql_text.endswith("`"):
                sql_text = sql_text[1:-1].strip()
            statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]
            if statements:
                sql_text = statements[0] + ";"

            yield f"\n📜 Final SQL:\n{sql_text}\n"

            # ⚙️ Step 2 — Execute SQL
            yield "\n⚙️ Executing SQL on database...\n"
            await asyncio.sleep(0.2)

            try:
                result = execute_sql(sql_text)
                rows = result.get("rows", [])
                rowcount = result.get("rowcount", 0)
                yield f"✅ Query executed successfully — {rowcount} rows.\n"
            except Exception as e:
                yield f"❌ Database execution failed: {str(e)}\n"
                return

            # 🧾 Step 3 — Summarize Results
            yield "\n🧾 Generating summary...\n"
            summary_prompt = build_summary_prompt(req.query, sql_text, rows[:200])

            summary_text = ""
            for chunk in stream_ollama(summary_prompt):
                summary_text += chunk
                yield chunk

            yield "\n\n✅ Stream finished.\n"

        except Exception as e:
            yield f"\n❌ Error: {str(e)}\n"

    return StreamingResponse(event_stream(), media_type="text/plain")
@app.post("/ask/stream/v3")
async def ask_stream(req: dict):
    """
    Streams Ollama -> SQL -> DB -> Summary in real-time using requests
    """
    def stream():
        try:
            # 1️⃣ Start with SQL generation
            yield safe_json_dumps({"type": "status", "message": "🧠 Generating SQL..."}) + "\n"

            prompt = build_sql_generation_prompt1(req["query"], req.get("db_dialect", "mysql"))
            sql_text = ""

            # Stream from Ollama
            with requests.post(
                OLLAMA_URL,
                json={"model": OLLAMA_MODEL, "prompt": prompt, "stream": True},
                stream=True,
                timeout=TIMEOUT,
            ) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        if "response" in data:
                            chunk = data["response"]
                            sql_text += chunk
                            yield safe_json_dumps({"type": "partial_sql", "data": chunk}) + "\n"
                        if data.get("done"):
                            break
                    except json.JSONDecodeError:
                        continue

            sql_text = sql_text.strip()

            # Cleanup code block wrappers
            match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text)
            if match:
                sql_text = match.group(1).strip()

            # --- 2️⃣ Clean SQL using clean_sql function ---
            sql_text = clean_sql(sql_text)

            yield safe_json_dumps({"type": "sql", "data": sql_text}) + "\n"
            yield safe_json_dumps({"type": "status", "message": "⚙️ Executing SQL on database..."}) + "\n"

            # 3️⃣ Execute SQL locally
            try:
                res = execute_sql(sql_text)
                rows = res.get("rows", [])
                cols = res.get("columns", [])
                rowcount = res.get("rowcount", 0)
                yield safe_json_dumps({
                    "type": "data",
                    "columns": cols,
                    "rows": rows[:10],  # preview first 10 rows
                    "rowcount": rowcount
                }) + "\n"
            except Exception as e:
                yield safe_json_dumps({"type": "error", "message": f"SQL error: {str(e)}"}) + "\n"
                return

            # 4️⃣ Summarization
            yield safe_json_dumps({"type": "status", "message": "🧾 Generating summary..."}) + "\n"

            summary_prompt = build_summary_prompt1(req["query"], sql_text, rows)
            summary = ""

            with requests.post(
                OLLAMA_URL,
                json={"model": OLLAMA_MODEL, "prompt": summary_prompt, "stream": True},
                stream=True,
                timeout=TIMEOUT,
            ) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        if "response" in data:
                            chunk = data["response"]
                            summary += chunk
                            yield safe_json_dumps({"type": "partial_summary", "data": chunk}) + "\n"
                        if data.get("done"):
                            break
                    except json.JSONDecodeError:
                        continue

            yield safe_json_dumps({"type": "summary", "message": summary.strip()}) + "\n"
            yield safe_json_dumps({"type": "done", "message": "✅ Stream finished."}) + "\n"

        except Exception as e:
            yield safe_json_dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(stream(), media_type="application/json")
@app.post("/ask/stream/v4")
async def ask_stream(req: dict):
    """
    Streams Ollama -> SQL -> DB -> Summary in real-time using requests,
    with MySQL-based memory persistence and retrieval.
    """

    session_id = req.get("session_id")
    user_query = req["query"]
    db_dialect = req.get("db_dialect", "mysql")

    def stream():
        try:
            # 🧠 0️⃣ Retrieve memory context
            memory_context = ""
            if session_id:
                past_messages = get_chat_history(session_id, limit=10)
                if past_messages:
                    memory_context = "\n".join(
                        [f"{m['role']}: {m['content']}" for m in past_messages]
                    )
            user_message_id = str(uuid.uuid4())
            assistant_message_id = str(uuid.uuid4())
            save_message(session_id, "user", user_query, user_message_id)

            # 1️⃣ SQL generation phase
            yield safe_json_dumps({"type": "status","message_id": assistant_message_id, "message": "🧠 Generating SQL..."}) + "\n"

            # Use existing SQL prompt builder with memory context
            sql_prompt = build_sql_generation_prompt(user_query, db_dialect,memory_context)

            sql_text = ""
            with requests.post(
                OLLAMA_URL,
                json={"model": OLLAMA_MODEL, "prompt": sql_prompt, "stream": True},
                stream=True,
                timeout=TIMEOUT,
            ) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        if "response" in data:
                            chunk = data["response"]
                            sql_text += chunk
                            yield safe_json_dumps({"type": "partial_sql", "data": chunk}) + "\n"
                        if data.get("done"):
                            break
                    except json.JSONDecodeError:
                        continue

            sql_text = sql_text.strip()

            # 🧹 Clean markdown / code block wrappers
            match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text)
            if match:
                sql_text = match.group(1).strip()

            sql_text = clean_sql(sql_text)

            yield safe_json_dumps({"type": "sql", "data": sql_text}) + "\n"
            yield safe_json_dumps({"type": "status", "message": "⚙️ Executing SQL on database..."}) + "\n"

            # 2️⃣ Execute SQL query
            try:
                res = execute_sql(sql_text)
                rows = res.get("rows", [])
                cols = res.get("columns", [])
                rowcount = res.get("rowcount", 0)
                yield safe_json_dumps({
                    "type": "data",
                    "columns": cols,
                    "rows": rows[:10],  # preview first 10 rows
                    "rowcount": rowcount
                }) + "\n"
            except Exception as e:
                yield safe_json_dumps({"type": "error", "message": f"SQL error: {str(e)}"}) + "\n"
                return

            # 3️⃣ Generate summary
            yield safe_json_dumps({"type": "status", "message": "🧾 Generating summary..."}) + "\n"

            # Use your existing summary builder
            summary_prompt = build_summary_prompt(user_query, sql_text, rows, memory_context)

            summary = ""
            with requests.post(
                OLLAMA_URL,
                json={"model": OLLAMA_MODEL, "prompt": summary_prompt, "stream": True},
                stream=True,
                timeout=TIMEOUT,
            ) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        data = json.loads(line)
                        if "response" in data:
                            chunk = data["response"]
                            summary += chunk
                            yield safe_json_dumps({"type": "partial_summary", "data": chunk}) + "\n"
                        if data.get("done"):
                            break
                    except json.JSONDecodeError:
                        continue

            # 🧠 Save assistant response to memory
            save_message(
                session_id,
                "assistant",
                f"SQL:\n{sql_text}\n\nSummary:\n{summary.strip()}",
                assistant_message_id
            )

            # ✅ Final responses
            yield safe_json_dumps({"type": "summary", "message": summary.strip()}) + "\n"
            yield safe_json_dumps({"type": "done", "message": "✅ Stream finished."}) + "\n"

        except Exception as e:
            yield safe_json_dumps({"type": "error", "message": str(e)}) + "\n"

    return StreamingResponse(stream(), media_type="application/json")

@app.post("/ask/stream")
async def ask_stream(req: AskRequest):
    """
    Stream Ollama-generated SQL response token-by-token.
    1. Build SQL generation prompt
    2. Call Ollama /api/generate with stream=True
    3. Stream response text chunks to client as they arrive
    """

    def stream():
        prompt = build_sql_generation_prompt(req.query, db_dialect=req.db_dialect or "mysql")

        payload = {
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": True
        }

        ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate")

        with requests.post(ollama_url, json=payload, stream=True) as response:
            if response.status_code != 200:
                yield f"Error: Ollama returned {response.status_code}\n"
                return
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line.decode("utf-8"))
                    if "response" in data:
                        yield data["response"]
                    if data.get("done"):
                        break
                except Exception as e:
                    yield f"[stream error: {e}]"
            yield "\n\n✅ Stream finished.\n"

    return StreamingResponse(stream(), media_type="text/plain")


# ✅ 1. Helper function to safely convert non-serializable objects
def safe_json_dumps(data):
    """Safe json.dumps that handles Decimal, bytes, etc."""
    def default(obj):
        if isinstance(obj, Decimal):
            return float(obj)
        if isinstance(obj, bytes):
            return obj.decode("utf-8", errors="ignore")
        return str(obj)

    return json.dumps(data, default=default, ensure_ascii=False)
# Function to clean SQL before execution
def clean_sql(sql_text: str) -> str:
    # Remove markdown/code blocks
    code_block_match = re.search(r"```(?:sql)?\s*([\s\S]+?)\s*```", sql_text, re.IGNORECASE)
    if code_block_match:
        sql_text = code_block_match.group(1).strip()
    # Remove inline backticks
    if sql_text.startswith("`") and sql_text.endswith("`"):
        sql_text = sql_text[1:-1].strip()
    # Keep only first statement
    statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]
    if statements:
        sql_text = statements[0] + ";"
    return sql_text

@app.post("/chat/new")
def new_chat():
    """Create a new chat session."""
    session_name = f"Session-{str(len(get_chat_sessions())+1)}"
    session_id = create_chat_session(session_name)
    return {"session_id": session_id, "session_name": session_name}


@app.get("/chat/list")
def list_chats():
    """Return recent chat sessions."""
    return get_chat_sessions()


@app.get("/chat/{session_id}/history")
def get_history(session_id: str):
    """Return chat message history."""
    return get_chat_history(session_id)

# POST /chat/{session_id}/feedback
@app.post("/chat/{session_id}/feedback")
def update_feedback(session_id: str, payload: dict):
    """
    feedback ∈ {"approved", "disapproved"}
    """
    message_id = payload.get("message_id")
    feedback = payload.get("feedback")
    return update_chat_feedback(session_id, message_id, feedback)

@app.delete("/chat/{session_id}/delete")
def delete_chat_session(session_id: str):
    """
    Delete a chat session and all its messages.
    """
    return delete_session(session_id)