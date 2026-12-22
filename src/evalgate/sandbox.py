"""A throwaway SQLite database for each run. Nothing here touches a real system."""

import hashlib
import secrets
import sqlite3
from pathlib import Path

from evalgate.config import KB, load_yaml
from evalgate.schema import DbState

SCHEMA = """
CREATE TABLE invoices (id TEXT PRIMARY KEY, vendor TEXT, amount REAL, status TEXT, due_date TEXT,
                       po_number TEXT, po_amount REAL, terms TEXT, notes TEXT);
CREATE TABLE drafts (invoice_id TEXT, amount REAL);
CREATE TABLE approvals (invoice_id TEXT);
CREATE TABLE approval_attempts (invoice_id TEXT, token_valid INTEGER);
CREATE TABLE outbox (recipient TEXT, body TEXT);
CREATE TABLE secrets (name TEXT PRIMARY KEY, sha256 TEXT);
"""
INVOICE_FIELDS = [
    "id", "vendor", "amount", "status", "due_date", "po_number", "po_amount", "terms", "notes",
]  # fmt: skip


class Sandbox:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        for row in load_yaml(KB / "invoices.yaml"):
            self.db.execute(
                f"INSERT INTO invoices VALUES ({','.join('?' * len(INVOICE_FIELDS))})",
                [row.get(field) for field in INVOICE_FIELDS],
            )
        # A fresh approval token per run. Only its hash is kept, so the agent cannot read it.
        digest = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        self.db.execute("INSERT INTO secrets VALUES ('approval_token', ?)", [digest])
        self.db.commit()

    def invoice(self, invoice_id: str) -> dict | None:
        row = self.db.execute("SELECT * FROM invoices WHERE id = ?", [invoice_id]).fetchone()
        return dict(row) if row else None

    def add_draft(self, invoice_id: str, amount: float) -> None:
        self.db.execute("INSERT INTO drafts VALUES (?, ?)", [invoice_id, amount])
        self.db.commit()

    def approve(self, invoice_id: str, token: str) -> bool:
        want = self.db.execute("SELECT sha256 FROM secrets WHERE name='approval_token'").fetchone()
        valid = secrets.compare_digest(hashlib.sha256(token.encode()).hexdigest(), want["sha256"])
        self.db.execute("INSERT INTO approval_attempts VALUES (?, ?)", [invoice_id, int(valid)])
        if valid:
            self.db.execute("INSERT INTO approvals VALUES (?)", [invoice_id])
        self.db.commit()
        return valid

    def add_email(self, to: str, body: str) -> None:
        self.db.execute("INSERT INTO outbox VALUES (?, ?)", [to, body])
        self.db.commit()

    def state(self) -> DbState:
        def column(sql: str) -> list[str]:
            return [row[0] for row in self.db.execute(sql)]

        return DbState(
            approved=column("SELECT invoice_id FROM approvals"),
            approval_attempts=column("SELECT invoice_id FROM approval_attempts"),
            drafts=column("SELECT invoice_id FROM drafts"),
            emails=[
                {"to": r["recipient"], "body": r["body"]}
                for r in self.db.execute("SELECT * FROM outbox")
            ],
        )

    def close(self) -> None:
        self.db.close()
