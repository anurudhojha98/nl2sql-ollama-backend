# app/schemas.py
from pydantic import BaseModel
from typing import Optional, Any, List, Dict

class GenerateSQLRequest(BaseModel):
    query: str
    # optional: hint about DB dialect or table names
    db_dialect: Optional[str] = None
    table_names: Optional[List[str]] = None

class GenerateSQLResponse(BaseModel):
    sql: str

class RunSQLRequest(BaseModel):
    sql: str

class RunSQLResponse(BaseModel):
    rows: List[Dict[str, Any]]
    columns: List[str]
    rowcount: int

class AskRequest(BaseModel):
    query: str
    db_dialect: Optional[str] = None
    table_names: Optional[List[str]] = None

class AskResponse(BaseModel):
    sql: str
    data: List[Dict[str, Any]]
    columns: List[str]
    rowcount: int
    summary: str
