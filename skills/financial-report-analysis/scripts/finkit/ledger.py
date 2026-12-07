"""Source ledger: the single store of every number used in a report.

Schema ``finkit.ledger.v1`` (see references/08-data-ledger-spec.md)::

    {
      "schema": "finkit.ledger.v1",
      "entity":   {"name", "short_name", "ticker", "exchange", "sector",
                   "language": "zh|en", "standard": "CAS|IFRS|US_GAAP|HKFRS|OTHER",
                   "currency": "CNY"},
      "document": {"type": "annual|interim|quarterly|prospectus", "period_label",
                   "file", "sha256", "pages", "audit", "url", "rounding": "0.01"},
      "periods":  {"2026H1": {"kind": "duration", "start", "end", "months": 6},
                   "2026-06-30": {"kind": "instant", "date": "2026-06-30"}, ...},
      "roles":    {"cur": "2026H1", "prior": "2025H1",
                   "bs_cur": "2026-06-30", "bs_prior": "2025-12-31",
                   "prior_fy": "2025FY"  (optional, enables TTM)},
      "facts":    {"revenue": {"2026H1": {"v": "46822537847.07", "page": 40,
                                          "label": "营业收入", "printed": "46,822,537,847.07",
                                          "basis": "DISCLOSED"}}},
      "breakdowns": [...], "cfo_reconciliation": {...}, "series": {...},
      "market": {...}, "notes": [...]
    }

Values are stored in *currency units* (not thousands) as decimal strings.
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import taxonomy

SCHEMA = "finkit.ledger.v1"
BASES = {"DISCLOSED", "DERIVED", "MANAGEMENT", "EXTERNAL", "ESTIMATE"}


class LedgerError(ValueError):
    pass


def D(x) -> Decimal | None:
    if x is None or x == "":
        return None
    if isinstance(x, Decimal):
        return x
    try:
        return Decimal(str(x).replace(",", ""))
    except InvalidOperation as exc:  # fail loud: a bad number is never 0
        raise LedgerError(f"not a number: {x!r}") from exc


class Ledger:
    def __init__(self, data: dict, path: str | Path | None = None):
        self.data = data
        self.path = Path(path) if path else None
        self._validate()

    # ------------------------------------------------------------ loading
    @classmethod
    def load(cls, path) -> "Ledger":
        p = Path(path)
        return cls(json.loads(p.read_text(encoding="utf-8")), p)

    def save(self, path=None):
        p = Path(path or self.path)
        p.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")

    def _validate(self):
        d = self.data
        if d.get("schema") != SCHEMA:
            raise LedgerError(f"schema must be {SCHEMA}, got {d.get('schema')!r}")
        for sect in ("entity", "document", "periods", "roles", "facts"):
            if sect not in d:
                raise LedgerError(f"missing section: {sect}")
        for r in ("cur", "bs_cur"):
            if r not in d["roles"]:
                raise LedgerError(f"roles.{r} is required")
        for role, lab in d["roles"].items():
            if lab not in d["periods"]:
                raise LedgerError(f"roles.{role}={lab!r} is not declared in periods")
        for key, per in d["facts"].items():
            if not isinstance(per, dict):
                raise LedgerError(f"facts.{key} must map period -> fact")
            for lab, f in per.items():
                if lab not in d["periods"]:
                    raise LedgerError(f"facts.{key}.{lab}: undeclared period")
                if "v" not in f:
                    raise LedgerError(f"facts.{key}.{lab}: missing v")
                D(f["v"])
                if f.get("basis", "DISCLOSED") not in BASES:
                    raise LedgerError(f"facts.{key}.{lab}: bad basis {f.get('basis')}")
                pk = d["periods"][lab]["kind"]
                tk = taxonomy.kind(key) if key in taxonomy.T else None
                if tk and tk != pk:
                    raise LedgerError(f"facts.{key}.{lab}: {tk} key stored on {pk} period")

    # ------------------------------------------------------------ access
    @property
    def lang(self) -> str:
        return self.data["entity"].get("language", "zh")

    @property
    def currency(self) -> str:
        return self.data["entity"].get("currency", "CNY")

    @property
    def roles(self) -> dict:
        return self.data["roles"]

    def period(self, role_or_label: str) -> str | None:
        return self.roles.get(role_or_label, role_or_label if role_or_label in self.data["periods"] else None)

    def months(self, role="cur") -> int:
        lab = self.period(role)
        return int(self.data["periods"][lab].get("months", 12)) if lab else 12

    def has(self, key, role="cur") -> bool:
        lab = self.period(role)
        return lab is not None and lab in self.data["facts"].get(key, {})

    def get(self, key, role="cur") -> Decimal | None:
        lab = self.period(role)
        if lab is None:
            return None
        f = self.data["facts"].get(key, {}).get(lab)
        return D(f["v"]) if f else None

    def fact(self, key, role="cur") -> dict | None:
        lab = self.period(role)
        return self.data["facts"].get(key, {}).get(lab) if lab else None

    def page(self, key, role="cur"):
        f = self.fact(key, role)
        return f.get("page") if f else None

    def label(self, key) -> str:
        lab = taxonomy.label(key, self.lang)
        if key not in taxonomy.T:
            for per in self.data["facts"].get(key, {}).values():
                return per.get("label", key)
        return lab

    def breakdowns(self, axis=None):
        out = self.data.get("breakdowns", [])
        return [b for b in out if axis is None or b.get("axis") == axis]

    def cfo_recon(self, role="cur") -> list[dict]:
        lab = self.period(role)
        return self.data.get("cfo_reconciliation", {}).get(lab, []) if lab else []

    def series(self) -> dict:
        return self.data.get("series", {})

    def market(self) -> dict:
        return self.data.get("market") or {}

    def rounding(self) -> Decimal:
        return D(self.data["document"].get("rounding", "0.01"))

    def name(self) -> str:
        e = self.data["entity"]
        return e.get("short_name") or e.get("name")


def merge(base: dict, add: dict) -> dict:
    """Merge an additions file (periods/roles/facts/breakdowns/components/series/market/notes)
    into a ledger dict.  Existing facts are never silently overwritten: a conflicting value
    raises, so a correction must be made explicitly in the base ledger."""
    out = json.loads(json.dumps(base))
    for k in ("periods", "roles"):
        out.setdefault(k, {}).update(add.get(k, {}))
    for key, per in add.get("facts", {}).items():
        for lab, f in per.items():
            old = out["facts"].get(key, {}).get(lab)
            if old and D(old["v"]) != D(f["v"]):
                raise LedgerError(f"conflict on {key}@{lab}: {old['v']} vs {f['v']}")
            out["facts"].setdefault(key, {})[lab] = f
    for k in ("breakdowns", "components", "notes"):
        if k in add:
            ids = {x.get("id") for x in add[k]}
            out[k] = [x for x in out.get(k, []) if x.get("id") not in ids] + add[k]
    for k in ("series", "market", "check_overrides"):
        if k in add:
            out.setdefault(k, {}).update(add[k])
    if "document" in add:
        out["document"].update(add["document"])
    return out
