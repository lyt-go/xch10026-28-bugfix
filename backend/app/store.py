"""Durable module records; a write transaction holds its snapshot through validation.

Transactions are re-entrant: a service that starts ``store.edit("a")`` may open
``store.edit("b")`` while validating/propagating and both modules are committed
together.  Reads of yet-unloaded modules are served from the same SQLite
transaction so every module sees one consistent snapshot.
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS


class _Transaction:
    def __init__(self, db, module):
        self.db = db
        self.current = module
        self.records: dict[str, list] = {}
        self.dirty: set[str] = set()
        self.aux: dict[str, object] = {}
        self.aux_dirty: set[str] = set()
        self.load(module)

    def load(self, module):
        if module not in self.records:
            self.records[module] = Store.read(self.db, module)
        return self.records[module]

    def load_aux(self, name, default):
        if name not in self.aux:
            self.aux[name] = Store.read_aux(self.db, name, default)
        return self.aux[name]


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active: ContextVar[_Transaction | None] = ContextVar(
            "workbench_transaction", default=None
        )
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS aux (name TEXT PRIMARY KEY, payload TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        tx = self.active.get()
        if tx is not None:
            tx.load(module)
            tx.dirty.add(module)
            previous = tx.current
            tx.current = module
            try:
                yield
            finally:
                tx.current = previous
            return

        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            tx = _Transaction(db, module)
            tx.dirty.add(module)
            token = self.active.set(tx)
            try:
                yield
                for name in tx.dirty:
                    db.execute(
                        "UPDATE modules SET records=? WHERE name=?",
                        (json.dumps(tx.records[name], ensure_ascii=False), name),
                    )
                for name in tx.aux_dirty:
                    db.execute(
                        "INSERT INTO aux VALUES (?,?) "
                        "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload",
                        (name, json.dumps(tx.aux[name], ensure_ascii=False)),
                    )
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    @staticmethod
    def read_aux(db, name, default):
        row = db.execute("SELECT payload FROM aux WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else default

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        tx = self.active.get()
        if tx is not None:
            return tx.load(module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def aux_get(self, name, default=None):
        tx = self.active.get()
        if tx is not None:
            return tx.load_aux(name, default)
        with closing(self.connect()) as db:
            return self.read_aux(db, name, default)

    def aux_set(self, name, value):
        tx = self.active.get()
        if tx is not None:
            tx.aux[name] = value
            tx.aux_dirty.add(name)
            return
        with closing(self.connect()) as db, db:
            db.execute(
                "INSERT INTO aux VALUES (?,?) "
                "ON CONFLICT(name) DO UPDATE SET payload=excluded.payload",
                (name, json.dumps(value, ensure_ascii=False)),
            )

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
