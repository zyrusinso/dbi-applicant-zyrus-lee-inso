"""Tenant sales pipeline.

Reads data/tenant_sales_raw.csv, cleans it, and loads it into SQLite.

    python pipeline.py

Known data issues deliberately left as they are:

* 38 unit-months have no gross_sales (N/A, NULL, blank, ...). They are
  rejected, not loaded as zero, so a total never silently counts a missing
  report as a P0 month. Those unit-months are simply absent from the table.
* 16 months are negative after parsing "(1,234.50)" as accounting notation.
  They look like reversals/credit notes and are kept so totals net them off.
* lease_start / lease_end / monthly_base_rent are not loaded. They are also
  inconsistent with the sales (e.g. T-1223's lease ends Jan 2024 but it reports
  sales to Dec 2025), so they should not be trusted without checking upstream.
"""
import csv
import re
import sqlite3
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from db import get_conn

RAW_CSV = Path(__file__).parent.parent / "data" / "tenant_sales_raw.csv"

# The export covers Jan 2024 - Dec 2025. Five rows (record ids ending in "F")
# are dated March 2027, a month that had not happened when this was exported.
PERIOD_START = date(2024, 1, 1)
PERIOD_END = date(2025, 12, 1)

# Sanity ceiling for one unit's monthly sales. The largest plausible month in
# the feed is ~P7.6M; R00139 (T-1021, Jul 2025) says P2.6B, ~770x that unit's
# median, which on its own made Mang Inasal the "top tenant". It looks like a
# misplaced decimal, but we don't know which, so it is rejected, not rescaled.
MAX_MONTHLY_SALES = 100_000_000

# Keys are lower-cased, whitespace-collapsed spellings (see _key). The raw feed
# has every mall in several casings ("SM MALL OF ASIA", "SM North Edsa ", ...),
# which an exact-match lookup let straight through as extra malls.
MALLS = {
    "sm north edsa": "SM North EDSA",
    "sm nort edsa": "SM North EDSA",
    "sm megamall": "SM Megamall",
    "sm mega mall": "SM Megamall",
    "sm mall of asia": "SM Mall of Asia",
    "mall of asia": "SM Mall of Asia",
    "sm southmall": "SM Southmall",
    "sm south mall": "SM Southmall",
}

CATEGORIES = {
    "f&b": "Food & Beverage",
    "food & beverage": "Food & Beverage",
    "food and beverage": "Food & Beverage",
    "food and bev": "Food & Beverage",
    "f and b": "Food & Beverage",
    "apparel": "Apparel",
    "fashion/apparel": "Apparel",
    "services": "Services",
    "service": "Services",
    "electronics": "Electronics",
    "gadgets/electronics": "Electronics",
    "home": "Home",
    "home & living": "Home",
}

NULLS = {"", "N/A", "n/a", "NULL", "-", "#N/A", "none"}

# The table is rebuilt on every run. With CREATE IF NOT EXISTS + INSERT, a
# second run appended a full second copy of the data and doubled every total.
SCHEMA = """
DROP TABLE IF EXISTS sales;
CREATE TABLE sales (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id       TEXT,
    tenant_code     TEXT,
    tenant_name     TEXT,
    unit_no         TEXT,
    mall            TEXT,
    category        TEXT,
    report_month    TEXT,
    gross_sales     REAL,
    floor_area_sqm  REAL,
    UNIQUE (tenant_code, report_month)
);
"""


def _key(value):
    return " ".join(value.split()).lower()


def normalise(value, mapping, field):
    """Map a raw label onto its canonical value. Unknown labels raise rather
    than pass through, so a new spelling cannot silently become a new mall."""
    if is_null(value):
        return None
    try:
        return mapping[_key(value)]
    except KeyError:
        raise ValueError(f"unknown {field}: {value!r} - add it to the mapping")


def is_null(value):
    return value.strip() in NULLS


def fix_mojibake(text):
    """'PiÃ±a' is UTF-8 'Piña' that was decoded as Latin-1 somewhere upstream.
    Reverse that when it round-trips cleanly; leave anything else alone."""
    try:
        return text.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return text


def parse_tenant_code(value):
    """'T-1052', 't-1052', 'T1052' and '1052' are the same lease unit."""
    match = re.fullmatch(r"[Tt]?-?(\d+)", value.strip())
    return f"T-{match.group(1)}" if match else None


def parse_money(value):
    """Turn '1,234.50', '₱1,234.50' or '(1,234.50)' into a float."""
    if is_null(value):
        return None
    text = value.strip().replace("₱", "").replace(",", "").strip()
    # Accounting notation: (1,234.50) is a negative amount. These rows are
    # small reversals (about 5% of the unit's usual month), so they are kept
    # as negatives and net off against the totals rather than being dropped.
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1]
    try:
        amount = float(text)
    except ValueError:
        return None
    return -amount if negative else amount


def parse_date(value):
    """Handle the date formats we have seen in this feed."""
    if is_null(value):
        return None
    text = value.strip()
    match = re.fullmatch(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text)
    if match:
        year, month, day = (int(g) for g in match.groups())
        return date(year, month, day)
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if match:
        # This feed mixes DD/MM/YYYY ("01/05/2024" = 1 May) and MM/DD/YYYY
        # ("06/01/2024" = 1 June). Reading everything as DD/MM put June and
        # December into January. A report month is always dated the 1st, so
        # the part that is 1 is the day. If neither is 1 the value is
        # genuinely ambiguous and is rejected rather than guessed.
        first, second, year = (int(g) for g in match.groups())
        if first == 1:
            return date(year, second, 1)
        if second == 1:
            return date(year, first, 1)
        return None
    try:
        return datetime.strptime(text, "%b %Y").date()  # "Jan 2024"
    except ValueError:
        return None


def parse_floor_area(value):
    """A floor area must be positive. T-1121 reports -45.0 sqm and T-1221
    0.0 sqm in every month; both are impossible, so they become NULL rather
    than a guess (-45 might be a sign slip, but nothing confirms it)."""
    area = parse_money(value)
    return area if area is not None and area > 0 else None


def fill_floor_areas(rows):
    """A unit's floor area is the same in every month of this feed. Fill the
    odd month exported as N/A / blank from that unit's other months."""
    areas = {}
    for row in rows:
        if row["floor_area_sqm"] is not None:
            areas.setdefault(row["tenant_code"], row["floor_area_sqm"])
    for row in rows:
        if row["floor_area_sqm"] is None:
            row["floor_area_sqm"] = areas.get(row["tenant_code"])
    return rows


def canonical_names(rows):
    """Give every row of a lease unit the same tenant name: the spelling that
    unit uses most often ("Starbucks" over "STARBUCKS" / "Starbucks Coffee")."""
    counts = {}
    for row in rows:
        counts.setdefault(row["tenant_code"], Counter())[row["tenant_name"]] += 1
    for row in rows:
        row["tenant_name"] = counts[row["tenant_code"]].most_common(1)[0][0]
    return rows


def unit_key(row):
    return normalise(row["mall"], MALLS, "mall"), row["unit_no"].strip().upper()


def build_unit_codes(raw_rows):
    """(mall, unit_no) -> tenant code, from the rows that do carry a code.
    Each unit maps to exactly one code in this feed; a conflict would mean
    that assumption no longer holds, so fail loudly."""
    codes = {}
    for row in raw_rows:
        code = parse_tenant_code(row["tenant_code"])
        if code is None:
            continue
        key = unit_key(row)
        if codes.setdefault(key, code) != code:
            raise ValueError(f"unit {key} has two codes: {codes[key]}, {code}")
    return codes


def clean_rows(raw_rows):
    cleaned = {}
    rejected = {"duplicate": 0, "no_sales": 0, "bad_date": 0,
                "out_of_period": 0, "no_tenant_code": 0,
                "implausible_sales": 0}
    unit_codes = build_unit_codes(raw_rows)

    for row in raw_rows:
        # 20 rows have a blank tenant code but a mall + unit_no that every
        # other month ties to one code. They were loaded with a NULL code,
        # dropping out of per-tenant numbers; recover the code from the unit.
        code = (parse_tenant_code(row["tenant_code"])
                or unit_codes.get(unit_key(row)))
        if code is None:
            rejected["no_tenant_code"] += 1
            continue
        sales = parse_money(row["gross_sales"])
        # `if not sales` also threw away genuine 0.00 months (T-1211 reports
        # zero for Feb and Mar 2025). Only a missing value is "no sales".
        if sales is None:
            rejected["no_sales"] += 1
            continue
        if sales > MAX_MONTHLY_SALES:
            rejected["implausible_sales"] += 1
            continue

        month = parse_date(row["report_month"])
        if month is None:
            rejected["bad_date"] += 1
            continue
        if not PERIOD_START <= month <= PERIOD_END:
            rejected["out_of_period"] += 1
            continue

        # One row per lease unit per month. The old key was the raw
        # report_month text, so "2024-03-01" and "2024/03/01" never matched.
        # Two kinds of duplicate are in the feed:
        #   * exact re-exports with the same record_id - drop the copy;
        #   * an amended record (record_id with a "B" suffix, sales ~3% higher)
        #     for the same unit-month. Judgment call: treat the suffixed record
        #     as the later restatement and keep it over the original.
        record_id = row["record_id"].strip()
        key = (code, month)
        if key in cleaned:
            rejected["duplicate"] += 1
            if record_id <= cleaned[key]["record_id"]:
                continue

        cleaned[key] = {
            "record_id": record_id,
            "tenant_code": code,
            "tenant_name": fix_mojibake(row["tenant_name"].strip()),
            "unit_no": row["unit_no"].strip().upper(),
            "mall": normalise(row["mall"], MALLS, "mall"),
            "category": normalise(row["category"], CATEGORIES, "category"),
            "report_month": month.isoformat()[:7],
            "gross_sales": sales,
            "floor_area_sqm": parse_floor_area(row["floor_area_sqm"]),
        }

    rows = canonical_names(fill_floor_areas(list(cleaned.values())))
    return rows, rejected


def load(rows):
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.executemany(
        """INSERT INTO sales
           (record_id, tenant_code, tenant_name, unit_no, mall, category, report_month,
            gross_sales, floor_area_sqm)
           VALUES (:record_id, :tenant_code, :tenant_name, :unit_no, :mall, :category,
                   :report_month, :gross_sales, :floor_area_sqm)""",
        rows,
    )
    conn.commit()
    return conn


def summarise(conn):
    # Grouped by tenant_code, the lease-unit key. Grouping by the raw name
    # split one unit across "STARBUCKS" / "Starbucks Coffee" and merged
    # different units (e.g. Cellshop's three) into one line.
    print("\nTop 5 tenants (lease units) by total sales")
    for code, name, mall, total in conn.execute(
        """SELECT tenant_code, tenant_name, mall, SUM(gross_sales) AS total
             FROM sales
         GROUP BY tenant_code
         ORDER BY total DESC
            LIMIT 5"""
    ):
        print(f"  {code:<7} {name:<20} {mall:<16} {total:>18,.2f}")

    print("\nTotal sales by mall")
    for mall, total in conn.execute(
        """SELECT mall, SUM(gross_sales) AS total
             FROM sales
         GROUP BY mall
         ORDER BY total DESC"""
    ):
        print(f"  {str(mall):<28} {total:>18,.2f}")


def main():
    with open(RAW_CSV, newline="", encoding="utf-8") as handle:
        raw_rows = list(csv.DictReader(handle))

    rows, rejected = clean_rows(raw_rows)
    conn = load(rows)

    print(f"rows read:     {len(raw_rows)}")
    print(f"rows loaded:   {len(rows)}")
    print(f"rows rejected: {sum(rejected.values())}  {rejected}")
    summarise(conn)
    conn.close()


if __name__ == "__main__":
    main()
