# app/utils.py
"""
Helper utilities: SQL safety checks, prompt builders.
"""

import json
from typing import List, Dict
from app.db import get_schema_details 
# def build_sql_generation_prompt(nl_query: str, schema:str= "public", db_dialect: str = "ansi_sql") -> str:
#     """
#     Build a prompt to instruct the LLM to output a single SQL statement.
#     We request only the SQL and nothing else to make parsing easier.
#     """
#     tables_hint = ""
#     if table_names:
#         tables_hint = " Tables and columns available (informational):\n" + json.dumps(table_names, indent=2) + "\n"

#     prompt = f"""
# You are an expert SQL generator. Convert the user's natural language request into a single syntactically correct SQL query.

# Constraints:
# - Output ONLY the SQL statement (no explanation, no markdown, no backticks).
# - If the request can be answered with a SELECT statement, produce a SELECT (or WITH ... SELECT) statement.
# - Use standard SQL syntax. If the target dialect is {db_dialect}, keep dialect-specific functions minimal.
# - Add reasonable LIMIT if the user didn't imply returning all rows (but don't change semantics).
# - Use table/column names as-is where possible.

# {tables_hint}
# User request: {nl_query}
# """
#     return prompt
# def build_sql_generation_prompt(nl_query: str, db_dialect: str = "ansi_sql") -> str:
#     """
#     Build a prompt to instruct the LLM to output a single SQL statement.
#     Dynamically fetches schema info from the connected database.
#     """
#     # 1️⃣ Fetch schema automatically from DB
#     schema_info = get_schema_details()
    
#     # 2️⃣ Prepare schema hint for the model
#     tables_hint = ""
#     if schema_info:
#         tables_hint = "Tables and columns available:\n" + json.dumps(schema_info, indent=2) + "\n"

#     # 3️⃣ Build final LLM prompt
#     prompt = f"""
# You are an expert SQL generator. Convert the user's natural language request into a single, syntactically correct SQL query.

# Constraints:
# - Output ONLY the SQL statement (no explanations, no markdown, no backticks).
# - Use standard SQL syntax. If the target dialect is {db_dialect}, keep dialect-specific functions minimal.
# - Add a reasonable LIMIT if not specified.
# - Use the provided schema context only; do not hallucinate columns or tables.

# {tables_hint}
# User request: {nl_query}
# """
#     return prompt
# Enhanced SQL generation prompt
def build_sql_generation_prompt1(nl_query: str, db_dialect: str = "ansi_sql") -> str:
    schema_info = get_schema_details()
    tables_hint = ""
    if schema_info:
        tables_hint = "Tables and columns available:\n" + json.dumps(schema_info, indent=2) + "\n"
    prompt = f"""
You are an expert SQL generator. Convert the user's natural language request into a single, syntactically correct SQL query.

Constraints:
1. Output ONLY the SQL statement (no explanations, no markdown, no backticks, no comments).
2. Use standard SQL syntax. Keep dialect-specific functions minimal for {db_dialect}.
3. Include a reasonable LIMIT if the query might return many rows.
4. Use the provided schema context only; do not hallucinate columns or tables.
5. Handle:
   - LIKE patterns correctly using '%' wildcards
   - AND / OR logical operators
   - Numeric, string, and date comparisons
   - Case-insensitive matches when appropriate
6. Ensure the SQL runs on {db_dialect} without syntax errors.

Schema context:
{tables_hint}

User request: {nl_query}
"""
    return prompt
def build_summary_prompt1(nl_query: str, sql: str, rows: List[Dict]) -> str:
    """
    Ask the LLM to summarize results in concise, human-readable form.
    Provide up to (say) first 200 rows for summarization if dataset large.
    """
    sample_rows = rows[:200]
    prompt = f"""
You are an assistant that summarizes SQL query results.

User request: {nl_query}

SQL executed:
{sql}

First {min(len(sample_rows), 200)} rows (JSON):
{json.dumps(sample_rows, default=str, indent=2)}

Provide a short summary (2-5 sentences) of the result: mention totals, top items, or key insights.
"""
    return prompt
def build_sql_generation_prompt(
    nl_query: str,
    db_dialect: str = "ansi_sql",
    memory_context: str = "",
) -> str:
    """
    Build a rich prompt for generating SQL from natural language,
    using schema info + conversation memory.
    """
    schema_info = get_schema_details()
    tables_hint = ""
    if schema_info:
        tables_hint = "Tables and columns available:\n" + json.dumps(schema_info, indent=2) + "\n"

    memory_hint = f"""
Prior conversation context (for reference only):
{memory_context}
""" if memory_context else ""

    prompt = f"""
You are an expert SQL generator. Convert the user's natural language request into a single, syntactically correct SQL query.

{memory_hint}

Constraints:
1. Output ONLY the SQL statement — no explanations, markdown, or comments.
2. Use standard SQL syntax compatible with {db_dialect}.
3. Add a reasonable LIMIT if many rows may be returned.
4. Use the provided schema context only; do not make up table or column names.
5. Correctly handle:
   - LIKE patterns with '%' wildcards
   - AND / OR logical conditions
   - Numeric, string, and date comparisons
   - Case-insensitive text matching when suitable
6. Ensure the SQL runs cleanly on {db_dialect}.

Schema context:
{tables_hint}

User request: {nl_query}
"""
    return prompt.strip()
def build_summary_prompt(
    nl_query: str,
    sql: str,
    rows: List[Dict],
    memory_context: str = "",
) -> str:
    """
    Build a context-aware summarization prompt for LLM,
    using query, SQL, results, and prior conversation memory.
    """
    sample_rows = rows[:200]
    memory_hint = f"""
Prior conversation context:
{memory_context}
""" if memory_context else ""

    prompt = f"""
You are a helpful data assistant. Summarize the SQL query results clearly and concisely.

{memory_hint}

User request:
{nl_query}

SQL executed:
{sql}

First {min(len(sample_rows), 200)} rows (JSON):
{json.dumps(sample_rows, default=str, indent=2)}

Instructions:
- Summarize key insights, totals, or top items.
- Avoid restating the SQL.
- Keep it brief: 2–5 sentences max.
"""
    return prompt.strip()
