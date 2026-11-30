"""Bounded arithmetic for derived inputs and explicitly labelled estimates.

No Python execution, imports, filesystem or network access. Units and provenance
are declarations, not automatic evidence approval or dimensional analysis.
"""
from __future__ import annotations

import ast
from decimal import Decimal
import math
import operator
import re


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.Mod: operator.mod}
FUNCTIONS = {"sqrt": math.sqrt, "log": math.log, "exp": math.exp,
             "abs": abs, "min": min, "max": max, "sum": sum}


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e100:
        raise ValueError("只接受有限数值，绝对值不得超过 1e100")
    return float(value)


def evaluate(expression: str, values: dict[str, float]) -> float:
    if not isinstance(expression, str) or not 0 < len(expression) <= 1000:
        raise ValueError("表达式长度须为 1～1000")
    tree = ast.parse(expression, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 256:
        raise ValueError("表达式过于复杂，请拆成步骤")

    def visit(node):
        if isinstance(node, ast.Constant):
            return number(node.value)
        if isinstance(node, ast.Name) and node.id in values:
            return values[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return number(visit(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1))
        if isinstance(node, ast.BinOp):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow):
                if abs(right) > 12:
                    raise ValueError("幂指数绝对值不得超过12")
                return number(math.pow(left, right))
            if type(node.op) in OPS:
                return number(OPS[type(node.op)](left, right))
        if isinstance(node, (ast.List, ast.Tuple)) and len(node.elts) <= 100:
            return [number(visit(n)) for n in node.elts]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in FUNCTIONS and not node.keywords and len(node.args) <= 100:
                return number(FUNCTIONS[node.func.id](*(visit(a) for a in node.args)))
        raise ValueError("仅支持数值、已声明变量、四则运算、幂及 sqrt/log/exp/abs/min/max/sum")

    return number(visit(tree.body))


def substitute(expression: str, values: dict[str, float], *, exact=False) -> str:
    """Render an already validated expression with numbers, preserving precedence."""
    class Substitute(ast.NodeTransformer):
        def visit_Name(self, node):
            if node.id not in values:
                return node
            # Parsing a negative literal produces UnaryOp, so unparse retains the
            # parentheses needed for e.g. (-2) ** 2 and 4 - (-2).
            literal = repr(values[node.id]) if exact else f"{values[node.id]:.14g}"
            return ast.copy_location(ast.parse(literal, mode="eval").body, node)

    return ast.unparse(Substitute().visit(ast.parse(expression, mode="eval")))


def _label(item: dict) -> dict:
    if "label" not in item:
        return {}
    label = item["label"]
    if not isinstance(label, str) or not 0 < len(label.strip()) <= 120:
        raise ValueError("中文说明 label 须为 1～120 个字符")
    return {"label": label.strip()}


def _number_text(value: float, *, exact=False) -> str:
    text = repr(value) if exact else f"{value:.14g}"
    # Ordinary areas and annual values should read as numbers, not e+06.
    if value == 0 or 1e-8 <= abs(value) < 1e16:
        text = format(Decimal(text), "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return text


def _unit_text(unit: str) -> str:
    """Translate common notation for display only; units are still declarations."""
    unit = re.sub(r"\s+", "", unit)
    unit = re.sub(r"(?<![A-Za-z])tCO[2₂](?![A-Za-z0-9])", "吨二氧化碳", unit)
    unit = re.sub(r"(?<![A-Za-z])tC(?![A-Za-z])", "吨碳", unit)
    for notation, readable in (("hm²", "公顷"), ("hm2", "公顷"), ("hm^2", "公顷"),
                               ("km²", "平方公里"), ("km2", "平方公里"),
                               ("m²", "平方米"), ("m³", "立方米")):
        unit = unit.replace(notation, readable)
    for notation, readable in (("a", "年"), ("t", "吨"), ("kg", "千克"), ("ha", "公顷")):
        unit = re.sub(rf"(?<![A-Za-z]){notation}(?![A-Za-z])", readable, unit)
    return "" if unit == "1" else unit.replace("(", "（").replace(")", "）")


def _expression_numbers(expression: str, *, exact=False) -> str:
    return re.sub(r"(?<![\w.])(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?![\w.])",
                  lambda m: _number_text(float(m.group()), exact=exact), expression)


def _expression_text(expression: str, *, exact=False) -> str:
    # This is the validated, numerically substituted expression. Internal names
    # are already gone; retain the original code expression in structured steps.
    expression = _expression_numbers(expression, exact=exact)
    for name, label in (("sqrt", "平方根"), ("log", "对数"), ("exp", "自然指数"),
                        ("abs", "绝对值"), ("min", "最小值"), ("max", "最大值"), ("sum", "合计")):
        expression = re.sub(rf"\b{name}\b", label, expression)
    return expression.replace("**", "^").replace("*", "×").replace("/", "÷")


def calculate(inputs: dict, steps: list[dict], purpose: str, scope: str) -> dict:
    """Preserve every input, its basis, and each intermediate result."""
    try:
        if not isinstance(inputs, dict) or not 1 <= len(inputs) <= 64:
            raise ValueError("需要1～64个输入")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 32:
            raise ValueError("需要1～32个计算步骤")
        if not purpose.strip() or not scope.strip() or len(purpose) + len(scope) > 2000:
            raise ValueError("必须说明计算目的和地区、年份、对象范围")
        values, declared, trace, precise_steps = {}, {}, [], set()

        def name_ok(name):
            return isinstance(name, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}", name) and name not in FUNCTIONS

        for name, item in inputs.items():
            if not name_ok(name) or not isinstance(item, dict):
                raise ValueError("输入名称须为英文字母开头的变量名")
            if item.get("origin") not in {"source", "user", "assumption"}:
                raise ValueError("origin 必须为 source、user 或 assumption")
            if not all(isinstance(item.get(k), str) and 0 < len(item[k].strip()) <= 2000 for k in ("unit", "basis")):
                raise ValueError("每个输入必须说明单位及出处/假设依据")
            values[name] = number(item.get("value"))
            declared[name] = {"value": values[name], **{k: item[k] for k in ("unit", "origin", "basis")},
                              **_label(item)}
        for step in steps:
            name = step.get("name")
            if not name_ok(name) or name in values:
                raise ValueError("步骤名须有效且不与输入或先前步骤重复")
            if not isinstance(step.get("unit"), str) or not 0 < len(step["unit"].strip()) <= 80:
                raise ValueError("步骤必须声明结果单位")
            expression = step.get("expression")
            value = evaluate(expression, values)
            substituted = substitute(expression, values)
            # Rounding large, nearly equal inputs can erase a real difference,
            # or turn a small denominator into zero. Keep the concise display
            # unless replaying it changes the result; then retain float precision.
            try:
                replay_matches = math.isclose(evaluate(_expression_numbers(substituted), {}), value, rel_tol=1e-12, abs_tol=0)
            except (ValueError, TypeError, OverflowError, ZeroDivisionError):
                replay_matches = False
            if not replay_matches:
                substituted = substitute(expression, values, exact=True)
                precise_steps.add(name)
            used = {n.id: values[n.id] for n in ast.walk(ast.parse(expression, mode="eval"))
                    if isinstance(n, ast.Name) and n.id in values}
            trace.append({"name": name, "expression": expression, "substituted": substituted,
                          "inputs": used, "value": value, "value_text": _number_text(value),
                          "unit": step["unit"], **_label(step)})
            values[name] = value
        origins = {"source": "来源资料/记录", "user": "用户提供", "assumption": "估算假设"}
        lines = [f"{v.get('label', f'输入{i}')}：{_number_text(v['value'], exact=bool(precise_steps))} {_unit_text(v['unit'])}；"
                 f"{origins[v['origin']]}：{v['basis']}" for i, v in enumerate(declared.values(), 1)]
        lines += [f"{s.get('label', f'步骤{i}')}：{_expression_text(s['substituted'], exact=s['name'] in precise_steps)} = "
                  f"{s['value_text']} {_unit_text(s['unit'])}".rstrip() for i, s in enumerate(trace, 1)]
        last = trace[-1]
        return {"kind": "auxiliary_estimate", "formal": False, "purpose": purpose, "scope": scope,
                "inputs": declared, "steps": trace,
                "result": {**{k: last[k] for k in ("name", "value", "unit")},
                           "label": last.get("label", f"步骤{len(trace)}的结果")},
                "assumptions": [k for k, v in declared.items() if v["origin"] == "assumption"],
                "notice": "辅助计算/估算，未审核，不写入正式参数。单位与来源由调用方声明，未自动验证；不得冒充正式科目总值。",
                "trace_text": "\n".join(lines)}
    except (ValueError, TypeError, SyntaxError, KeyError, AttributeError, OverflowError, ZeroDivisionError) as exc:
        return {"error": "E_CALCULATE", "message": str(exc)[:400], "formal": False}
