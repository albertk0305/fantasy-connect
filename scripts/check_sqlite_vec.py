"""M0 확인: 이 Python에서 SQLite 확장(sqlite-vec)을 불러올 수 있는가.

실행:  uv run python scripts/check_sqlite_vec.py
"""

import sqlite3
import sys

import sqlite_vec


def main() -> int:
    print(f"Python {sys.version.split()[0]}, SQLite {sqlite3.sqlite_version}")
    db = sqlite3.connect(":memory:")
    if not hasattr(db, "enable_load_extension"):
        print("실패: 이 Python의 sqlite3는 확장 로딩을 지원하지 않습니다.")
        return 1
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)
    (version,) = db.execute("select vec_version()").fetchone()
    db.execute("create virtual table v using vec0(embedding float[3])")
    db.execute("insert into v(rowid, embedding) values (1, ?)", [sqlite_vec.serialize_float32([0.1, 0.2, 0.3])])
    (rowid, dist) = db.execute(
        "select rowid, distance from v where embedding match ? order by distance limit 1",
        [sqlite_vec.serialize_float32([0.1, 0.2, 0.3])],
    ).fetchone()
    print(f"성공: sqlite-vec {version}, 검색 결과 rowid={rowid} distance={dist:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
