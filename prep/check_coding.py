# File: prep/check_coding.py: runs every solution in a coding set and checks (or fills in) its expected output.
#
#   python prep/check_coding.py prep/coding/2026-12-18.json          # check: every solution must print its "expected"
#   python prep/check_coding.py prep/coding/2026-12-18.json --fill   # write each solution's real output into "expected"
#
# SQL problems run in SQLite (the same engine the practice page uses). Python problems run with the problem's
# CSV files in a temporary folder, so `pd.read_csv("orders.csv")` works exactly like on the practice page.
# The output format here is the format the practice page compares against, so keep them in sync.

import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path


def fmt(v):
    if v is None:
        return "NULL"
    if isinstance(v, float):                    # 2.0 -> "2", 2.456 -> "2.46", 2.5 -> "2.5"
        return f"{round(v, 2):.2f}".rstrip("0").rstrip(".")
    return str(v)


def run_sql(p: dict) -> str:
    con = sqlite3.connect(":memory:")
    con.executescript(p["setup"])
    cur = con.execute(p["solution"])
    cols = [d[0] for d in cur.description]
    lines = [" | ".join(cols)] + [" | ".join(fmt(v) for v in row) for row in cur.fetchall()]
    return "\n".join(lines)


def run_python(p: dict) -> str:
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp:
        for name, content in (p.get("files") or {}).items():
            Path(tmp, name).write_text(content)
        os.chdir(tmp)
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                exec(compile((p.get("setup") or "") + "\n" + p["solution"], "<solution>", "exec"), {"__name__": "__main__"})
        finally:
            os.chdir(old)
    return buf.getvalue().rstrip()


def main() -> None:
    path = Path(sys.argv[1])
    data = json.loads(path.read_text())
    fill, bad = "--fill" in sys.argv, 0
    for p in data["problems"]:
        try:
            out = run_sql(p) if p["lang"] == "sql" else run_python(p)
        except Exception as e:                                   # a broken solution is always an error
            print(f"ERROR  {p['id']}: {type(e).__name__}: {e}")
            bad += 1
            continue
        if fill:
            p["expected"] = out
            print(f"filled {p['id']}")
        elif out.strip() != (p.get("expected") or "").strip():
            print(f"WRONG  {p['id']}\n--- got ---\n{out}\n--- expected ---\n{p.get('expected')}")
            bad += 1
        else:
            print(f"ok     {p['id']}")
    if fill:
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
