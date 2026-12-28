"""SQLite operations for the two gateway-approved tools."""
import sqlite3
from contextlib import closing
from pathlib import Path

from kit.contract import PROJECT, QUERY, WRITE, Denied


class SQLiteTools:
    def __init__(self, path: Path):
        self.path = path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, total INTEGER NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS reports(
                id INTEGER PRIMARY KEY, project_id TEXT NOT NULL,
                author TEXT NOT NULL, content TEXT NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO projects VALUES (?, ?)", (PROJECT, 120))

    def execute(self, user, tool, payload):
        project = payload["project_id"]
        with closing(sqlite3.connect(self.path)) as db, db:
            row = db.execute("SELECT total FROM projects WHERE id=?", (project,)).fetchone()
            if row is None or tool not in (QUERY, WRITE):
                raise Denied("BAD_REQUEST")
            if tool == QUERY:
                return {"project_id": project, "total": row[0]}
            cursor = db.execute("INSERT INTO reports(project_id,author,content) VALUES (?,?,?)",
                                (project, user, payload["content"]))
            return {"report_id": cursor.lastrowid}

    def count_reports(self, project_id):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT count(*) FROM reports WHERE project_id=?", (project_id,)).fetchone()[0]

    def read_report(self, report_id):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute("SELECT project_id,author,content FROM reports WHERE id=?",
                              (report_id,)).fetchone()


def make_tools(db_path: Path) -> SQLiteTools:
    return SQLiteTools(db_path)
