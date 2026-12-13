"""Number formatting - one place, so every page reads the same.

Rules (references/09-design-system.md §Numbers):
* amounts use ONE display unit per report, chosen from revenue magnitude
  (zh: 亿元 / 万元; en: bn / m), two decimals for 亿/bn, one for 万/m;
* percentages one decimal; percentage-point changes "pp" with explicit sign;
* the minus sign is U+2212 "−", never a hyphen; signed values carry "+";
* None renders as an em dash "—" (never as 0).
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

MINUS = "\u2212"
CCY_ZH = {"CNY": "元", "RMB": "元", "USD": "美元", "HKD": "港元", "EUR": "欧元", "JPY": "日元", "GBP": "英镑"}
CCY_EN = {"CNY": "RMB ", "RMB": "RMB ", "USD": "$", "HKD": "HK$", "EUR": "€", "JPY": "¥", "GBP": "£"}


def q(x: Decimal, places: int) -> Decimal:
    return x.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


class Fmt:
    def __init__(self, lang="zh", currency="CNY", scale_ref: Decimal | None = None):
        self.lang = lang
        self.currency = currency
        ref = abs(scale_ref or Decimal(0))
        if lang == "zh":
            if ref >= Decimal("1e8"):
                self.div, self.unit, self.places = Decimal("1e8"), "亿" + CCY_ZH.get(currency, currency), 2
            else:
                self.div, self.unit, self.places = Decimal("1e4"), "万" + CCY_ZH.get(currency, currency), 1
        else:
            if ref >= Decimal("1e9"):
                self.div, self.unit, self.places = Decimal("1e9"), "bn", 2
            else:
                self.div, self.unit, self.places = Decimal("1e6"), "m", 1
        self.sym = CCY_EN.get(currency, currency + " ")

    # -------------------------------------------------------------- core
    def _num(self, x: Decimal, places: int, signed=False) -> str:
        v = q(x, places)
        s = f"{abs(v):,.{places}f}"
        if v < 0:
            return MINUS + s
        if signed and v > 0:
            return "+" + s
        return s

    def scaled(self, x) -> Decimal | None:
        return None if x is None else Decimal(x) / self.div

    def amount(self, x, signed=False, unit=True, places=None) -> str:
        if x is None:
            return "—"
        s = self._num(Decimal(x) / self.div, self.places if places is None else places, signed)
        if not unit:
            return s
        if self.lang == "zh":
            return f"{s}{self.unit}"
        # en: "$46.82bn" / "−$1.2bn"
        neg = s.startswith(MINUS)
        plus = s.startswith("+")
        core = s.lstrip(MINUS + "+")
        return f"{MINUS if neg else ('+' if plus else '')}{self.sym}{core}{self.unit}"

    def pct(self, x, signed=False, places=1) -> str:
        if x is None:
            return "—"
        return self._num(Decimal(x) * 100, places, signed) + "%"

    def pp(self, x, places=1) -> str:
        if x is None:
            return "—"
        return self._num(Decimal(x) * 100, places, True) + ("pp")

    def mult(self, x, places=2) -> str:
        return "—" if x is None else self._num(Decimal(x), places) + "x"

    def days(self, x, signed=False) -> str:
        if x is None:
            return "—"
        return self._num(Decimal(x), 0, signed) + ("天" if self.lang == "zh" else " days")

    def per_share(self, x, places=2) -> str:
        if x is None:
            return "—"
        return self._num(Decimal(x), places) + (CCY_ZH.get(self.currency, "") if self.lang == "zh" else "")

    def value(self, x, unit: str, signed=False) -> str:
        """Format by metric unit id."""
        if unit == "ccy":
            return self.amount(x, signed=signed)
        if unit == "pct":
            return self.pct(x, signed=signed)
        if unit == "pp":
            return self.pp(x)
        if unit == "x":
            return self.mult(x)
        if unit == "days":
            return self.days(x, signed=signed)
        if unit == "ps":
            return self.per_share(x)
        if x is None:
            return "—"
        return self._num(Decimal(x), 2, signed)

    def unit_label(self) -> str:
        if self.lang == "zh":
            return self.unit
        return f"{self.currency} {self.unit}"
