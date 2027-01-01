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


def check_question(question, basis):
    # An author can change the premise, but the question must end on the plotted metric.
    tail = re.split(r"[，,；。？！：]", question.rstrip("？?"))[-1]
    metric = basis["metric"]
    after = tail.rpartition(metric)[2]
    wrong_direction = ((basis["direction"] <= 0 and re.search("增[加长]|上升|走高", after))
                       or (basis["direction"] >= 0 and re.search("下降|减少|回落|下滑", after)))
    if (metric not in tail or wrong_direction or after.startswith(("率", "占比", "占收入"))
            or any(other in after for other in (*NAMES.values(), "营收", "毛利", "营业支出"))
            or re.search(
            r"母行|母公司|本行|单体|环比|单季|半年|全年|季度|年末|上月|同期末|\d+年", question)):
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
