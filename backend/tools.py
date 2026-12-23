"""Built-in tools exposed to models in OpenAI tool-calling format."""

from __future__ import annotations

import ast
import operator
import re
from datetime import datetime, timedelta, timezone
from typing import Any

BEIJING = timezone(timedelta(hours=8))

TOOL_LABELS = {
    "get_current_time": "当前时间",
    "calculate": "计算器",
    "text_stats": "文本统计",
}

_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_EXPRESSION_RE = re.compile(r"^[0-9+\-*/().%\s]+$")


def openai_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": "get_current_time",
                "description": "返回当前北京时间（UTC+8）和 UTC 时间。用户询问现在几点、今天日期或当前时间时使用。",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "calculate",
                "description": "计算一个只包含数字和 + - * / % ( ) 的算术表达式，例如 12 * 8 或 (3+5)/2。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "expression": {
                            "type": "string",
                            "description": "要计算的算术表达式",
                        }
                    },
                    "required": ["expression"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "text_stats",
                "description": "统计一段文本的字符数、去空白后的字符数和行数。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "要统计的文本"}
                    },
                    "required": ["text"],
                    "additionalProperties": False,
                },
            },
        },
    ]


def tool_label(name: str) -> str:
    return TOOL_LABELS.get(name, name)


def _eval_ast(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_ast(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_eval_ast(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        left = _eval_ast(node.left)
        right = _eval_ast(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 12:
            raise ValueError("指数过大")
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise ValueError("不能除以 0")
        result = _BINOPS[type(node.op)](left, right)
        if abs(result) > 1e12:
            raise ValueError("结果过大")
        return result
    raise ValueError("表达式含有不允许的内容")


def calculate_expression(expression: str) -> str:
    trimmed = (expression or "").strip()
    if not trimmed:
        raise ValueError("表达式不能为空")
    if len(trimmed) > 120:
        raise ValueError("表达式过长")
    if not _EXPRESSION_RE.match(trimmed):
        raise ValueError("只支持数字和 + - * / % ( )")
    tree = ast.parse(trimmed, mode="eval")
    value = _eval_ast(tree)
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def run_tool(name: str, arguments: dict[str, Any] | None) -> str:
    args = arguments if isinstance(arguments, dict) else {}
    if name == "get_current_time":
        now_utc = datetime.now(timezone.utc)
        now_bj = now_utc.astimezone(BEIJING)
        return (
            f"北京时间 {now_bj.strftime('%Y-%m-%d %H:%M:%S')}（UTC+8），"
            f"UTC {now_utc.strftime('%Y-%m-%d %H:%M:%S')}"
        )
    if name == "calculate":
        expression = str(args.get("expression") or "")
        result = calculate_expression(expression)
        return f"{expression.strip()} = {result}"
    if name == "text_stats":
        text = str(args.get("text") or "")
        compact = "".join(text.split())
        lines = text.splitlines() or ([text] if text else [])
        return f"字符数 {len(text)}，去空白后 {len(compact)}，行数 {len(lines)}"
    raise ValueError(f"未知工具：{name}")
