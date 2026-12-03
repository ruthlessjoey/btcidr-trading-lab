"""SQLite PAPER account ledger. Every fill requires a matching M6 ELIGIBLE decision."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import os
import sqlite3
from typing import Any

from markets.risk.model import RiskDecision


class LedgerError(RuntimeError):
    """Invalid PAPER ledger state or operation."""


@dataclass(frozen=True)
class LedgerPosition:
    canonical_symbol: str
    pool_address: str
    quantity: float
    avg_entry_price: float


def _d(value, field: str, positive: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise LedgerError(f"{field} must be a finite decimal")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise LedgerError(f"{field} must be a finite decimal") from exc
    if not result.is_finite() or (result <= 0 if positive else result < 0):
        raise LedgerError(f"{field} is outside its permitted range")
    return result


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    # Decimal and dataclass-like values must not crash audit persistence.
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


class SqlitePaperLedger:
    """USD-valued long-only ledger; exact decimal strings are persisted in SQLite TEXT fields."""

    def __init__(self, db_path: str = "data/tmm_paper.db", initial_cash_usd: object = "1000"):
        self.db_path = db_path
        initial = _d(initial_cash_usd, "initial_cash_usd", positive=True)
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self.conn = sqlite3.connect(db_path, timeout=20, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=FULL")
        self._init_schema(initial)

    def _init_schema(self, initial: Decimal) -> None:
        self.conn.executescript("""
        CREATE TABLE IF NOT EXISTS account_state (
            id INTEGER PRIMARY KEY CHECK(id=1),
            initial_cash_usd TEXT NOT NULL,
            cash_usd TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS positions (
            canonical_symbol TEXT PRIMARY KEY,
            pool_address TEXT NOT NULL,
            quantity TEXT NOT NULL,
            avg_entry_price TEXT NOT NULL,
            updated_at_utc TEXT NOT NULL,
            entry_proposal_id TEXT
        );
        CREATE TABLE IF NOT EXISTS seen_proposals (
            proposal_id TEXT PRIMARY KEY, status TEXT NOT NULL, recorded_at_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS trades (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            proposal_id TEXT UNIQUE NOT NULL, canonical_symbol TEXT NOT NULL, side TEXT NOT NULL,
            requested_qty TEXT NOT NULL, approved_qty TEXT NOT NULL, fill_price_usd TEXT NOT NULL,
            gross_usd TEXT NOT NULL, fee_usd TEXT NOT NULL, slippage_usd TEXT NOT NULL,
            net_cash_delta_usd TEXT NOT NULL, executed_at_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT, timestamp_utc TEXT NOT NULL,
            canonical_symbol TEXT NOT NULL, proposal_id TEXT, stage TEXT NOT NULL,
            status TEXT NOT NULL, detail_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS learning_state (
            id INTEGER PRIMARY KEY CHECK(id=1), alpha REAL NOT NULL DEFAULT 1.0,
            beta REAL NOT NULL DEFAULT 1.0, wins INTEGER NOT NULL DEFAULT 0,
            losses INTEGER NOT NULL DEFAULT 0, weights_json TEXT NOT NULL DEFAULT '{}',
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS learning_proposals (
            proposal_id TEXT PRIMARY KEY, canonical_symbol TEXT NOT NULL,
            context_json TEXT NOT NULL, outcome TEXT, realized_pnl_usd TEXT,
            created_at_utc TEXT NOT NULL, closed_at_utc TEXT
        );
        """)
        if self.conn.execute("SELECT 1 FROM account_state WHERE id=1").fetchone() is None:
            self.conn.execute(
                "INSERT INTO account_state VALUES (1, ?, ?, ?)",
                (str(initial), str(initial), _now()),
            )
        position_columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(positions)")}
        if "entry_proposal_id" not in position_columns:
            self.conn.execute("ALTER TABLE positions ADD COLUMN entry_proposal_id TEXT")
        self.conn.execute(
            "INSERT OR IGNORE INTO learning_state(id,alpha,beta,wins,losses,weights_json,updated_at_utc) VALUES(1,1,1,0,0,'{}',?)",
            (_now(),),
        )

    def get_cash_usd(self) -> float:
        row = self.conn.execute("SELECT cash_usd FROM account_state WHERE id=1").fetchone()
        if row is None:
            raise LedgerError("Account state is missing")
        return float(row["cash_usd"])

    def get_positions(self) -> dict[str, LedgerPosition]:
        rows = self.conn.execute("SELECT * FROM positions").fetchall()
        return {r["canonical_symbol"]: LedgerPosition(
            r["canonical_symbol"], r["pool_address"], float(r["quantity"]), float(r["avg_entry_price"])
        ) for r in rows if Decimal(r["quantity"]) > 0}

    def get_seen_proposal_ids(self) -> set[str]:
        return {str(r["proposal_id"]) for r in self.conn.execute("SELECT proposal_id FROM seen_proposals")}

    def get_trades(self) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM trades ORDER BY id")]

    def compute_total_equity_usd(self, mark_prices: dict[str, object]) -> float:
        total = _d(self.get_cash_usd(), "cash")
        for symbol, position in self.get_positions().items():
            if symbol not in mark_prices:
                raise LedgerError(f"Missing fresh mark for open position {symbol}")
            total += _d(position.quantity, "quantity", True) * _d(mark_prices[symbol], "mark", True)
        return float(total)

    def log_audit(self, canonical_symbol: str, stage: str, status: str,
                  detail: object, proposal_id: str | None = None) -> None:
        if not all(isinstance(v, str) and v for v in (canonical_symbol, stage, status)):
            raise LedgerError("Audit identity, stage and status must be non-empty")
        self.conn.execute(
            "INSERT INTO audit_log(timestamp_utc,canonical_symbol,proposal_id,stage,status,detail_json) VALUES(?,?,?,?,?,?)",
            (_now(), canonical_symbol, proposal_id, stage, status, _json(detail)),
        )


    def get_initial_cash_usd(self) -> float:
        row = self.conn.execute("SELECT initial_cash_usd FROM account_state WHERE id=1").fetchone()
        if row is None:
            raise LedgerError("Account state is missing")
        return float(row["initial_cash_usd"])

    def log_learning_proposal(self, proposal_id: str, canonical_symbol: str, context: dict) -> None:
        if not proposal_id or not canonical_symbol or not isinstance(context, dict):
            raise LedgerError("Learning proposal identity and context are required")
        self.conn.execute(
            "INSERT OR IGNORE INTO learning_proposals(proposal_id,canonical_symbol,context_json,created_at_utc) VALUES(?,?,?,?)",
            (proposal_id, canonical_symbol, _json(context), _now()),
        )

    def get_learning_state(self) -> dict:
        row = self.conn.execute("SELECT * FROM learning_state WHERE id=1").fetchone()
        if row is None:
            raise LedgerError("Learning state is missing")
        alpha, beta = float(row["alpha"]), float(row["beta"])
        return {"alpha":alpha,"beta":beta,"wins":int(row["wins"]),"losses":int(row["losses"]),
                "weights":json.loads(row["weights_json"]),"win_probability":alpha/(alpha+beta)}

    def _learn_closed_trade(self, proposal_id: str, realized_pnl: Decimal) -> None:
        row = self.conn.execute("SELECT context_json,outcome FROM learning_proposals WHERE proposal_id=?",
                                (proposal_id,)).fetchone()
        if row is None or row["outcome"] is not None:
            return
        context = json.loads(row["context_json"])
        state = self.conn.execute("SELECT * FROM learning_state WHERE id=1").fetchone()
        won = realized_pnl > 0
        alpha = float(state["alpha"]) + (1.0 if won else 0.0)
        beta = float(state["beta"]) + (0.0 if won else 1.0)
        wins = int(state["wins"]) + int(won)
        losses = int(state["losses"]) + int(not won)
        weights = json.loads(state["weights_json"])
        for feature in ("volume_bucket","atr_regime","divergence_bucket","utc_hour_bucket"):
            bucket = str(context.get(feature,"unknown"))
            item = weights.setdefault(feature,{}).setdefault(bucket,{"alpha":1.0,"beta":1.0})
            item["alpha"] += 1.0 if won else 0.0
            item["beta"] += 0.0 if won else 1.0
        self.conn.execute("UPDATE learning_state SET alpha=?,beta=?,wins=?,losses=?,weights_json=?,updated_at_utc=? WHERE id=1",
                          (alpha,beta,wins,losses,_json(weights),_now()))
        self.conn.execute("UPDATE learning_proposals SET outcome=?,realized_pnl_usd=?,closed_at_utc=? WHERE proposal_id=?",
                          ("WIN" if won else "LOSS",str(realized_pnl),_now(),proposal_id))

    def record_fill(
        self, *, proposal_id: str, canonical_symbol: str, pool_address: str, side: str,
        requested_qty: object, approved_qty: object, fill_price_usd: object,
        fee_usd: object, slippage_usd: object, m6_decision: RiskDecision | None = None,
    ) -> None:
        if not isinstance(m6_decision, RiskDecision) or m6_decision.status != "ELIGIBLE":
            raise LedgerError("A real M6 ELIGIBLE RiskDecision is required to record a fill")
        if m6_decision.listing != canonical_symbol or m6_decision.side != side:
            raise LedgerError("M6 approval listing or side does not match fill")
        approved = _d(approved_qty, "approved_qty", True)
        if approved != _d(m6_decision.approved_quantity, "M6 approved_quantity", True):
            raise LedgerError("Fill quantity differs from M6 approved_quantity")
        requested = _d(requested_qty, "requested_qty", True)
        if approved > requested or side not in {"BUY", "SELL"}:
            raise LedgerError("Invalid requested/approved quantity or side")
        if not all(isinstance(v, str) and v for v in (proposal_id, canonical_symbol, pool_address)):
            raise LedgerError("Proposal, listing and pool address are required")
        fill = _d(fill_price_usd, "fill price", True)
        fee = _d(fee_usd, "fee")
        slippage = _d(slippage_usd, "slippage")
        gross = approved * fill
        if fee > gross:
            raise LedgerError("Fee cannot exceed gross notional")
        now = _now()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                "INSERT INTO seen_proposals VALUES (?, 'EXECUTED', ?)", (proposal_id, now)
            )
            row = self.conn.execute("SELECT cash_usd FROM account_state WHERE id=1").fetchone()
            if row is None:
                raise LedgerError("Account state is missing")
            cash = _d(row["cash_usd"], "cash")
            existing = self.conn.execute(
                "SELECT * FROM positions WHERE canonical_symbol=?", (canonical_symbol,)
            ).fetchone()
            if side == "BUY":
                cost = gross + fee
                if cost > cash:
                    raise LedgerError(f"Insufficient PAPER cash: need {cost}, have {cash}")
                old_qty = _d(existing["quantity"], "quantity") if existing else Decimal("0")
                old_avg = _d(existing["avg_entry_price"], "average entry") if existing else Decimal("0")
                new_qty = old_qty + approved
                new_avg = (old_qty * old_avg + gross + fee) / new_qty
                self.conn.execute(
                    """INSERT INTO positions(canonical_symbol,pool_address,quantity,avg_entry_price,updated_at_utc,entry_proposal_id)
                    VALUES(?,?,?,?,?,?)
                    ON CONFLICT(canonical_symbol) DO UPDATE SET pool_address=excluded.pool_address,
                    quantity=excluded.quantity,avg_entry_price=excluded.avg_entry_price,
                    updated_at_utc=excluded.updated_at_utc,entry_proposal_id=excluded.entry_proposal_id""",
                    (canonical_symbol, pool_address, str(new_qty), str(new_avg), now, proposal_id),
                )
                new_cash, net_delta = cash - cost, -cost
            else:
                if existing is None:
                    raise LedgerError("Cannot SELL a position that does not exist")
                held = _d(existing["quantity"], "held quantity", True)
                average_entry = _d(existing["avg_entry_price"], "average entry", True)
                entry_proposal_id = existing["entry_proposal_id"] or proposal_id
                if approved > held:
                    raise LedgerError("SELL quantity exceeds held long position")
                proceeds = gross - fee
                remaining = held - approved
                if remaining == 0:
                    self.conn.execute("DELETE FROM positions WHERE canonical_symbol=?", (canonical_symbol,))
                else:
                    self.conn.execute(
                        "UPDATE positions SET quantity=?,updated_at_utc=? WHERE canonical_symbol=?",
                        (str(remaining), now, canonical_symbol),
                    )
                new_cash, net_delta = cash + proceeds, proceeds
                realized_pnl = (fill - average_entry) * approved - fee
                if remaining == 0:
                    self._learn_closed_trade(entry_proposal_id, realized_pnl)
            self.conn.execute("UPDATE account_state SET cash_usd=?,updated_at_utc=? WHERE id=1", (str(new_cash), now))
            self.conn.execute(
                """INSERT INTO trades(proposal_id,canonical_symbol,side,requested_qty,approved_qty,
                fill_price_usd,gross_usd,fee_usd,slippage_usd,net_cash_delta_usd,executed_at_utc)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (proposal_id, canonical_symbol, side, str(requested), str(approved), str(fill),
                 str(gross), str(fee), str(slippage), str(net_delta), now),
            )
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.conn.close()
