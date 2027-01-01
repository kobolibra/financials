"""Bind authored year-on-year questions to source operands, including export-only views."""
from decimal import Decimal
import re


NAMES = {"rev": "营业收入", "operating_profit": "营业利润", "parent_net": "归母净利润",
         "nii": "净利息收入", "cfo": "经营现金净额", "net_profit": "合并净利润"}
PERIODS = {"Q1": "一季度", "H1": "上半年", "9M": "前三季度", "FY": "全年"}


def terms(expr):
    return [[expr, 1]] if isinstance(expr, str) else expr


def basis_for(ledger, rows):
    start, end = terms(rows[0][1]), terms(rows[-1][1])
    if start != [[k + "_prior", s] for k, s in end]:
        return None  # A level bridge, e.g. beginning to ending cash.
    if end == [["rev", 1], ["cogs", -1]]:
        name = "毛利"
    elif len(end) == 1 and end[0][1] == 1:
        key = end[0][0]
        name = NAMES.get(key) or ledger["facts"][key]["label"]
    else:
        raise ValueError("BRIDGE_UNNAMED_TARGET")
    issuer = ledger["issuer"]
    now, old = issuer["fiscal_period"], issuer["comparative_period"]
    if old != str(int(now[:4]) - 1) + now[4:]:
        raise ValueError("BRIDGE_COMPARISON")
    period = now[:4] + "年" + PERIODS[now[4:]] if now[4:] in PERIODS else now
    for _, expr, role in rows:
        for k, _ in terms(expr):
            f = ledger["facts"][k]
            expected = old if k.endswith("_prior") else now
            if (f["period"], f["scope"], f["type"], f["currency"], f["unit"]) != (
                    expected, "consolidated", "flow", "CNY", "元"):
                raise ValueError("BRIDGE_FACT_BASIS " + k)
        if role == "step":
            current = [(k + "_prior", -s) for k, s in terms(expr) if not k.endswith("_prior")]
            prior = [(k, s) for k, s in terms(expr) if k.endswith("_prior")]
            if not current or sorted(current) != sorted(prior):
                raise ValueError("BRIDGE_UNPAIRED_STEP")
    delta = sum((Decimal(ledger["facts"][k]["yuan"]) -
                 Decimal(ledger["facts"][k + "_prior"]["yuan"])) * sign for k, sign in end)
    basis = dict(direction=(delta > 0) - (delta < 0), metric=name, endpoint=end, scope="consolidated", period=now,
                 comparison=old, caption="集团 · " + period + "同比")
    if end == [["operating_profit", 1]] and any(
            k == "opex_total" for _, expr, _ in rows for k, _ in terms(expr)):
        # The expense line may have been ranked ahead of some revenue components.
        # Preserve the ranking within revenue, then cross the accounting boundary.
        expense = [i for i, (_, expr, _) in enumerate(rows)
                   if any(k == "opex_total" for k, _ in terms(expr))]
        if len(expense) != 1 or sorted(rows[expense[0]][1]) != [
                ["opex_total", -1], ["opex_total_prior", 1]]:
            raise ValueError("BRIDGE_EXPENSE_PARTITION")
        for suffix in ("", "_prior"):
            def value(key):
                f = ledger["facts"][key + suffix]
                if (f["scope"], f["period"], f["type"], f["currency"], f["unit"]) != (
                        "consolidated", old if suffix else now, "flow", "CNY", "元"):
                    raise ValueError("BRIDGE_SUBTOTAL_BASIS")
                return Decimal(f["yuan"])
            income = sum(value(k) * s for i, (_, expr, _) in enumerate(rows[1:-1], 1)
                         if i != expense[0] for k, s in terms(expr) if not k.endswith("_prior"))
            if income != value("rev") or income - value("opex_total") != value("operating_profit"):
                raise ValueError("BRIDGE_REVENUE_PARTITION")
        basis.update(expense_index=expense[0], subtotal="rev")
    return basis


# Closed amount grammar: the whole clause must be supported. A rate, share,
# invented number or unsupported premise cannot hide before or after a metric.
_DIRECTION = {
    1: ("增加", "增长", "微增", "上升", "走高", "增多"),
    -1: ("减少", "下降", "下滑", "微降", "回落", "走低"),
    0: ("不变", "持平"),
}
# A premise uses the reported amount's direction, not its signed contribution.
_INPUTS = {
    "nii": {"利息收入": "fin_interest_income", "利息支出": "fin_interest_expense"},
    "parent_net": {"营业利润": "operating_profit"},
}


def _reported_direction(ledger, basis, key):
    values = []
    for suffix, period in (("", basis["period"]), ("_prior", basis["comparison"])):
        f = ledger["facts"].get(key + suffix, {})
        if (f.get("period"), f.get("scope"), f.get("type"), f.get("currency"), f.get("unit")) != (
                period, basis["scope"], "flow", "CNY", "元"):
            return None
        if f.get("yuan") is None:
            return None
        values.append(Decimal(f["yuan"]))
    return (values[0] > values[1]) - (values[0] < values[1])


def _premise_matches(clause, basis, ledger):
    if ledger is None:
        return False
    end = basis["endpoint"]
    inputs = _INPUTS.get(end[0][0], {}) if len(end) == 1 else {}
    if basis.get("subtotal") == "rev":
        inputs = {"营业收入": "rev", "营收": "rev", "营业支出": "opex_total"}
    for label, key in inputs.items():
        if clause.startswith(label):
            direction = _reported_direction(ledger, basis, key)
            return clause[len(label):].removeprefix("同比") in _DIRECTION.get(direction, ())
    return False


def _amount_questions(basis):
    """Generate only questions supported by the typed endpoint and exact delta."""
    target = basis["metric"]
    sign = basis["direction"]
    for prompt in ("如何变化", "怎样变化", "同比如何变化", "同比变动多少", "变动多少"):
        yield target + prompt
    for noun in ("项目", "因素"):
        yield f"哪些{noun}影响了{target}的同比变动"
        yield f"哪些{noun}改变了{target}的方向"
        yield f"哪些{noun}影响{target}"
        if sign > 0:
            yield f"哪些{noun}拉动{target}"
    for verb in ("为何", "为何仍", "为什么", "同比为何", "为何同比"):
        for word in _DIRECTION[sign]:
            yield target + verb + word
    if basis["endpoint"] == [["cfo", 1]]:
        yield f"营运资金如何影响{target}"
    if basis["endpoint"] == [["rev", 1], ["cogs", -1]]:
        yield f"收入与成本增量对{target}影响有多大"


def check_question(question, basis, ledger=None):
    parts = re.split("[，,；;]", question.strip().rstrip("？?"))
    if (parts[-1].strip() not in _amount_questions(basis)
            or not all(_premise_matches(c.strip(), basis, ledger) for c in parts[:-1])):
        raise ValueError("BRIDGE_QUESTION_BASIS " + basis["metric"])


def change_rows(rows, basis):
    prior = terms(rows[0][1])
    reverse = [[k, -s] for k, s in prior]
    steps = list(rows[1:-1])
    if basis.get("subtotal"):
        expense = steps.pop(basis["expense_index"] - 1)
        steps.extend([["营业收入变动小计", [["rev", 1], ["rev_prior", -1]], "total"], expense])
    return [["同比起点", prior + reverse, "start"], *steps,
            [basis["metric"] + "变动", terms(rows[-1][1]) + reverse, "total"]]
