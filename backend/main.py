"""PART 2 - API.

Run with:  uvicorn main:app --reload --port 8000
Docs at:   http://localhost:8000/docs

Reads the `sales` table that pipeline.py builds (run `python pipeline.py`
first). One row there is one lease unit (tenant_code) in one month.

  GET /api/tenants                  paginated lease units, filter by mall/category
  GET /api/tenants/{tenant_code}    one lease unit with its monthly sales history
  GET /api/sales/summary            total sales by mall or category over a month range
  GET /api/sales/monthly            total sales per month (feeds the front-end chart)

Months are "YYYY-MM" throughout and ranges are inclusive. Errors use FastAPI's
standard shape: {"detail": ...}, 422 for bad input, 404 for an unknown tenant,
503 if the database has not been built yet.
"""
import sqlite3
from enum import Enum
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from db import DB_PATH, get_conn
from pipeline import CATEGORIES, MALLS, parse_tenant_code

app = FastAPI(title="DBI Take-Home API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Filter values come from the pipeline's canonical names, so the API rejects
# a misspelt mall with a 422 instead of quietly returning an empty page.
Mall = Enum("Mall", {v: v for v in sorted(set(MALLS.values()))}, type=str)
Category = Enum("Category", {v: v for v in sorted(set(CATEGORIES.values()))}, type=str)

MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
Month = Annotated[str, Query(pattern=MONTH_PATTERN, examples=["2024-01"],
                             description="Month as YYYY-MM (inclusive)")]


# --- response models -------------------------------------------------------

class TenantSummary(BaseModel):
    tenant_code: str
    tenant_name: str
    unit_no: str
    mall: str
    category: str
    floor_area_sqm: float | None
    months_reported: int
    total_sales: float


class TenantPage(BaseModel):
    items: list[TenantSummary]
    page: int
    page_size: int
    total_items: int
    total_pages: int


class MonthlySales(BaseModel):
    month: str
    gross_sales: float


class TenantDetail(TenantSummary):
    first_month: str
    last_month: str
    history: list[MonthlySales]


class SummaryGroup(BaseModel):
    key: str
    total_sales: float
    unit_count: int
    unit_months: int


class SalesSummary(BaseModel):
    group_by: Literal["mall", "category"]
    start: str
    end: str
    total_sales: float
    groups: list[SummaryGroup]


class MonthlySeries(BaseModel):
    mall: str | None
    category: str | None
    points: list[MonthlySales]


# --- helpers ---------------------------------------------------------------

def db():
    """One connection per request. A missing database is a setup problem,
    reported as 503 with the fix, not a bare 500."""
    if not DB_PATH.exists():
        raise HTTPException(503, "Database not built yet - run `python pipeline.py`.")
    conn = get_conn()
    try:
        conn.execute("SELECT 1 FROM sales LIMIT 1")
    except sqlite3.OperationalError:
        conn.close()
        raise HTTPException(503, "Sales table missing - run `python pipeline.py`.")
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(db)]


def where(**filters):
    """Build a WHERE clause from the filters that were actually given.
    Column names come from our own keyword arguments, never from the caller."""
    clauses, params = [], []
    for column, value in filters.items():
        if value is not None:
            clauses.append(f"{column} = ?")
            params.append(value.value if isinstance(value, Enum) else value)
    return (" WHERE " + " AND ".join(clauses)) if clauses else "", params


def check_range(start, end):
    if start > end:
        raise HTTPException(422, f"start ({start}) must not be after end ({end}).")


# Name, unit, mall, category and floor area are constant per unit (the
# pipeline canonicalises them), so MAX() just picks that single value.
UNIT_COLUMNS = """
    tenant_code,
    MAX(tenant_name)    AS tenant_name,
    MAX(unit_no)        AS unit_no,
    MAX(mall)           AS mall,
    MAX(category)       AS category,
    MAX(floor_area_sqm) AS floor_area_sqm,
    COUNT(*)            AS months_reported,
    ROUND(SUM(gross_sales), 2) AS total_sales
"""


# --- endpoints -------------------------------------------------------------

@app.get("/api/health")
def health():
    """Already works. Use it to confirm your setup before you start."""
    return {"status": "ok"}


@app.get("/api/tenants", response_model=TenantPage)
def list_tenants(
    conn: Conn,
    mall: Mall | None = None,
    category: Category | None = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Lease units, sorted by tenant code, with their all-time totals.
    A page past the end returns an empty `items` list, not an error."""
    clause, params = where(mall=mall, category=category)
    total = conn.execute(
        f"SELECT COUNT(DISTINCT tenant_code) FROM sales{clause}", params
    ).fetchone()[0]
    rows = conn.execute(
        f"""SELECT {UNIT_COLUMNS} FROM sales{clause}
            GROUP BY tenant_code ORDER BY tenant_code
            LIMIT ? OFFSET ?""",
        [*params, page_size, (page - 1) * page_size],
    ).fetchall()
    return TenantPage(
        items=[TenantSummary(**dict(r)) for r in rows],
        page=page,
        page_size=page_size,
        total_items=total,
        total_pages=max(1, -(-total // page_size)),
    )


@app.get("/api/tenants/{tenant_code}", response_model=TenantDetail)
def get_tenant(tenant_code: str, conn: Conn):
    """One lease unit and its month-by-month sales. Accepts the same code
    spellings the raw feed uses (T-1052, t-1052, T1052, 1052).

    Months with no usable sales figure in the source are absent from
    `history` rather than reported as zero."""
    code = parse_tenant_code(tenant_code)
    if code is None:
        raise HTTPException(422, f"'{tenant_code}' is not a tenant code (expected e.g. T-1052).")
    unit = conn.execute(
        f"SELECT {UNIT_COLUMNS}, MIN(report_month) AS first_month,"
        f" MAX(report_month) AS last_month FROM sales WHERE tenant_code = ?"
        f" GROUP BY tenant_code",
        [code],
    ).fetchone()
    if unit is None:
        raise HTTPException(404, f"Tenant {code} not found.")
    history = conn.execute(
        "SELECT report_month AS month, gross_sales FROM sales"
        " WHERE tenant_code = ? ORDER BY report_month",
        [code],
    ).fetchall()
    return TenantDetail(**dict(unit), history=[MonthlySales(**dict(h)) for h in history])


@app.get("/api/sales/summary", response_model=SalesSummary)
def sales_summary(
    conn: Conn,
    start: Month,
    end: Month,
    group_by: Literal["mall", "category"] = "mall",
):
    """Total gross sales per mall or per category for months start..end.
    A valid range with no data (e.g. 2030-01..2030-12) returns empty groups."""
    check_range(start, end)
    # group_by is restricted to two literals above, so it is safe to inline.
    rows = conn.execute(
        f"""SELECT {group_by} AS key,
                   ROUND(SUM(gross_sales), 2) AS total_sales,
                   COUNT(DISTINCT tenant_code) AS unit_count,
                   COUNT(*) AS unit_months
              FROM sales
             WHERE report_month BETWEEN ? AND ?
          GROUP BY {group_by}
          ORDER BY total_sales DESC""",
        [start, end],
    ).fetchall()
    groups = [SummaryGroup(**dict(r)) for r in rows]
    return SalesSummary(
        group_by=group_by,
        start=start,
        end=end,
        total_sales=round(sum(g.total_sales for g in groups), 2),
        groups=groups,
    )


@app.get("/api/sales/monthly", response_model=MonthlySeries)
def sales_monthly(
    conn: Conn,
    mall: Mall | None = None,
    category: Category | None = None,
):
    """Total gross sales per month, optionally filtered. Not one of the three
    required endpoints; it exists to feed the front end's chart."""
    clause, params = where(mall=mall, category=category)
    rows = conn.execute(
        f"""SELECT report_month AS month, ROUND(SUM(gross_sales), 2) AS gross_sales
              FROM sales{clause}
          GROUP BY report_month ORDER BY report_month""",
        params,
    ).fetchall()
    return MonthlySeries(
        mall=mall.value if mall else None,
        category=category.value if category else None,
        points=[MonthlySales(**dict(r)) for r in rows],
    )
