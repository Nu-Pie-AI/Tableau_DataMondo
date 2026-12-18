"""Calculated fields (docs/spec.md section 5.5): a small part of Tableau's formula language.

A formula is checked against the data source's columns, then written two ways from the same
parse: as DuckDB SQL for the preview and as a Tableau formula for the workbook. Only what means
the same in both is allowed, so the numbers on screen and in Tableau agree:

- numbers, 'text', TRUE, FALSE, NULL, #2025-01-31# and [Field] (a column of the data file)
- + - * / (``/`` always gives a decimal and gives NULL when dividing by zero, as in Tableau),
  + on two texts joins them
- = <> < <= > >=, AND, OR, NOT, IF ... THEN ... ELSEIF ... ELSE ... END
- CASE [Field] WHEN value THEN result ... ELSE result END
- ABS, ROUND(x[, digits]), FLOOR, CEILING, ZN, IFNULL, UPPER, LOWER, YEAR, MONTH, DAY,
  DATEDIFF('day' | 'month' | 'year', start, end)
- [Parameters].[Name]: a dashboard parameter's current value (docs/spec.md section 5.8)
- {FIXED [Field], ... : SUM(expr)} (also AVG, MIN, MAX, COUNT, COUNTD, MEDIAN): an
  aggregate per value of those fields, on every row (Tableau's level of detail expression;
  the preview computes it before filters, as Tableau's FIXED does)

Otherwise row-level: aggregations (SUM, AVG, ...) are chosen on the chart, not in the formula.
"""

from __future__ import annotations

import contextvars
import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from app.tableau_builder.ingest import quote

MAX_FORMULA = 1000
MAX_DEPTH = 40

NUMERIC = ("integer", "number")
DATES = ("date", "datetime")
AGGREGATES = ("SUM", "AVG", "COUNT", "COUNTD", "MIN", "MAX", "MEDIAN", "ATTR")
LOD_AGGREGATES = ("SUM", "AVG", "COUNT", "COUNTD", "MIN", "MAX", "MEDIAN")
LOD_SQL = {"SUM": "sum({})", "AVG": "avg({})", "COUNT": "count({})",
           "COUNTD": "count(DISTINCT {})", "MIN": "min({})", "MAX": "max({})",
           "MEDIAN": "median({})"}  # fmt: skip
# The dashboard's parameters while a formula is checked: name -> (type, value).
_PARAMETERS: contextvars.ContextVar[dict[str, tuple[str, Any]] | None] = contextvars.ContextVar(
    "parameters", default=None
)


class FormulaError(ValueError):
    """A formula that can't be used; the message is written for the person."""


# ---- Reading ---------------------------------------------------------------------------------

_TOKEN = re.compile(
    r"""\s*(?:
        (?P<field>\[(?:[^\]]|\]\])+\])
      | (?P<number>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?|\.\d+)
      | (?P<text>'(?:[^']|'')*'|"(?:[^"]|"")*")
      | (?P<date>\#\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?\#)
      | (?P<op><>|!=|<=|>=|==|[-+*/=<>(),.{}:])
      | (?P<word>[A-Za-z_][A-Za-z_0-9]*)
    )""",
    re.VERBOSE,
)


@dataclass
class Tok:
    kind: str
    text: str


def tokens(text: str) -> list[Tok]:
    out: list[Tok] = []
    pos = 0
    text = text.rstrip()
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        if match is None or match.end() == pos:
            bad = text[pos:].strip()[:12]
            raise FormulaError(f"I can't read the formula at {bad!r}.")
        kind = match.lastgroup or ""
        out.append(Tok(kind, match.group(kind)))
        pos = match.end()
    return out


@dataclass
class Node:
    kind: str  # num, text, bool, null, date, field, param, lod, neg, not, bin, cmp, and, or,
    # if, call
    value: Any = None
    args: list[Node] = field(default_factory=list)
    type: str = ""


class _Parser:
    def __init__(self, toks: list[Tok]) -> None:
        self.toks = toks
        self.i = 0
        self.depth = 0

    def peek(self) -> Tok | None:
        return self.toks[self.i] if self.i < len(self.toks) else None

    def word(self, *words: str) -> bool:
        t = self.peek()
        return t is not None and t.kind == "word" and t.text.upper() in words

    def op(self, *ops: str) -> bool:
        t = self.peek()
        return t is not None and t.kind == "op" and t.text in ops

    def take(self) -> Tok:
        t = self.peek()
        if t is None:
            raise FormulaError("The formula ends too soon.")
        self.i += 1
        return t

    def expect_word(self, word: str) -> None:
        if not self.word(word):
            raise FormulaError(f"Expected {word} {self._where()}.")
        self.i += 1

    def expect_op(self, op: str) -> None:
        if not self.op(op):
            raise FormulaError(f"Expected {op!r} {self._where()}.")
        self.i += 1

    def _where(self) -> str:
        t = self.peek()
        return f"before {t.text!r}" if t else "at the end"

    def parse(self) -> Node:
        node = self.expr()
        if self.peek() is not None:
            raise FormulaError(f"I don't understand {self.peek().text!r} here.")  # type: ignore[union-attr]
        return node

    def expr(self) -> Node:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise FormulaError("The formula is nested too deeply.")
        try:
            return self.or_()
        finally:
            self.depth -= 1

    def or_(self) -> Node:
        node = self.and_()
        while self.word("OR"):
            self.i += 1
            node = Node("or", args=[node, self.and_()])
        return node

    def and_(self) -> Node:
        node = self.not_()
        while self.word("AND"):
            self.i += 1
            node = Node("and", args=[node, self.not_()])
        return node

    def not_(self) -> Node:
        if self.word("NOT"):
            self.i += 1
            return Node("not", args=[self.not_()])
        return self.cmp()

    def cmp(self) -> Node:
        node = self.add()
        if self.op("=", "==", "<>", "!=", "<", "<=", ">", ">="):
            op = self.take().text
            op = {"==": "=", "!=": "<>"}.get(op, op)
            node = Node("cmp", op, [node, self.add()])
        return node

    def add(self) -> Node:
        node = self.mul()
        while self.op("+", "-"):
            node = Node("bin", self.take().text, [node, self.mul()])
        return node

    def mul(self) -> Node:
        node = self.unary()
        while self.op("*", "/"):
            node = Node("bin", self.take().text, [node, self.unary()])
        return node

    def unary(self) -> Node:
        if self.op("-"):
            self.i += 1
            return Node("neg", args=[self.unary()])
        if self.op("+"):
            self.i += 1
            return self.unary()
        return self.primary()

    def primary(self) -> Node:
        t = self.take()
        if t.kind == "number":
            return Node("num", float(t.text) if any(c in t.text for c in ".eE") else int(t.text))
        if t.kind == "text":
            quote_char = t.text[0]
            return Node("text", t.text[1:-1].replace(quote_char * 2, quote_char))
        if t.kind == "date":
            return Node("date", t.text[1:-1].replace("T", " "))
        if t.kind == "field":
            name = t.text[1:-1].replace("]]", "]")
            if name == "Parameters" and self.op("."):
                self.i += 1
                param = self.take()
                if param.kind != "field":
                    raise FormulaError("Write a parameter like [Parameters].[Growth].")
                return Node("param", param.text[1:-1].replace("]]", "]"))
            return Node("field", name)
        if t.kind == "op" and t.text == "{":
            return self.lod()
        if t.kind == "op" and t.text == "(":
            node = self.expr()
            self.expect_op(")")
            return node
        if t.kind == "word":
            upper = t.text.upper()
            if upper in ("TRUE", "FALSE"):
                return Node("bool", upper == "TRUE")
            if upper == "NULL":
                return Node("null")
            if upper == "IF":
                return self.if_()
            if upper == "CASE":
                return self.case()
            if self.op("("):
                return self.call(upper)
            raise FormulaError(
                f"{t.text!r} isn't a field or function. Put field names in brackets, like [Sales]."
            )
        raise FormulaError(f"I don't understand {t.text!r} here.")

    def if_(self) -> Node:
        args = [self.expr()]
        self.expect_word("THEN")
        args.append(self.expr())
        while self.word("ELSEIF"):
            self.i += 1
            args.append(self.expr())
            self.expect_word("THEN")
            args.append(self.expr())
        if self.word("ELSE"):
            self.i += 1
            args.append(self.expr())
        else:
            args.append(Node("null"))
        self.expect_word("END")
        return Node("if", args=args)

    def case(self) -> Node:
        """CASE x WHEN a THEN r ... ELSE e END, read as IF x = a THEN r ... END."""
        subject = self.expr()
        args: list[Node] = []
        while self.word("WHEN"):
            self.i += 1
            value = self.expr()
            self.expect_word("THEN")
            args += [Node("cmp", "=", [subject, value]), self.expr()]
        if not args:
            raise FormulaError("CASE needs at least one WHEN ... THEN ....")
        if self.word("ELSE"):
            self.i += 1
            args.append(self.expr())
        else:
            args.append(Node("null"))
        self.expect_word("END")
        return Node("if", args=args)

    def lod(self) -> Node:
        """{FIXED [a], [b] : AGG(expr)}"""
        if not self.word("FIXED"):
            raise FormulaError("A level of detail expression starts with FIXED, like "
                               "{FIXED [Customer] : SUM([Sales])}.")  # fmt: skip
        self.i += 1
        dims: list[str] = []
        while not self.op(":"):
            t = self.take()
            if t.kind != "field":
                raise FormulaError("List the fields after FIXED in brackets, then a colon.")
            dims.append(t.text[1:-1].replace("]]", "]"))
            if self.op(","):
                self.i += 1
        self.expect_op(":")
        t = self.take()
        upper = t.text.upper() if t.kind == "word" else ""
        if upper not in LOD_AGGREGATES or not self.op("("):
            raise FormulaError(f"After the colon comes one of {', '.join(LOD_AGGREGATES)}, like "
                               "SUM([Sales]).")  # fmt: skip
        self.expect_op("(")
        inner = self.expr()
        self.expect_op(")")
        self.expect_op("}")
        return Node("lod", dims, [Node("call", upper, [inner])])

    def call(self, name: str) -> Node:
        self.expect_op("(")
        args: list[Node] = []
        if not self.op(")"):
            args.append(self.expr())
            while self.op(","):
                self.i += 1
                args.append(self.expr())
        self.expect_op(")")
        return Node("call", name, args)


def parse(text: str) -> Node:
    text = (text or "").strip()
    if not text:
        raise FormulaError("Write a formula.")
    if len(text) > MAX_FORMULA:
        raise FormulaError(f"A formula has at most {MAX_FORMULA} characters.")
    return _Parser(tokens(text)).parse()


# ---- Checking --------------------------------------------------------------------------------

FUNCTIONS: dict[str, tuple[int, int]] = {
    "ABS": (1, 1), "ROUND": (1, 2), "ZN": (1, 1), "IFNULL": (2, 2), "UPPER": (1, 1),
    "LOWER": (1, 1), "YEAR": (1, 1), "MONTH": (1, 1), "DAY": (1, 1), "DATEDIFF": (3, 3),
    "FLOOR": (1, 1), "CEILING": (1, 1),
}  # fmt: skip
DATE_UNITS = ("day", "month", "year")


def _unify(a: str, b: str, what: str) -> str:
    """The type of two branches or arguments that must agree; ``null`` fits anything."""
    if a == "null":
        return b
    if b == "null" or a == b:
        return a
    if a in NUMERIC and b in NUMERIC:
        return "number"
    if a in DATES and b in DATES:
        return "datetime"
    raise FormulaError(f"{what} mix {_kind(a)} and {_kind(b)}.")


def _kind(t: str) -> str:
    return {"integer": "numbers", "number": "numbers", "text": "text", "boolean": "true/false",
            "date": "dates", "datetime": "dates", "null": "NULL"}.get(t, t)  # fmt: skip


def _need(node: Node, kinds: tuple[str, ...], what: str) -> None:
    if node.type != "null" and node.type not in kinds:
        raise FormulaError(f"{what} needs {_kind(kinds[0])}, not {_kind(node.type)}.")


def check(node: Node, cols: dict[str, dict[str, Any]]) -> str:
    """Sets every node's type and answers the formula's; raises FormulaError."""
    k = node.kind
    if k == "num":
        node.type = "integer" if isinstance(node.value, int) else "number"
    elif k == "text":
        node.type = "text"
    elif k == "bool":
        node.type = "boolean"
    elif k == "null":
        node.type = "null"
    elif k == "date":
        try:
            parsed = dt.datetime.fromisoformat(node.value)
        except ValueError:
            raise FormulaError(f"#{node.value}# isn't a date.") from None
        node.type = "date" if len(node.value) == 10 else "datetime"
        node.value = parsed.date().isoformat() if node.type == "date" else node.value
    elif k == "field":
        col = cols.get(node.value)
        if col is None or col.get("formula"):
            raise FormulaError(f"[{node.value}] isn't a column of this data file.")
        node.type = col["type"]
    elif k == "param":
        param = (_PARAMETERS.get() or {}).get(node.value)
        if param is None:
            raise FormulaError(f"There is no parameter [{node.value}].")
        node.type = "number" if param[0] == "number" else "text"
    elif k == "lod":
        for dim in node.value:
            col = cols.get(dim)
            if col is None or col.get("formula"):
                raise FormulaError(f"[{dim}] isn't a column of this data file.")
        agg = node.args[0]
        inner = check(agg.args[0], cols)
        if agg.value in ("SUM", "AVG", "MEDIAN"):
            _need(agg.args[0], NUMERIC, agg.value)
        if agg.value in ("COUNT", "COUNTD"):
            node.type = "integer"
        elif agg.value in ("MIN", "MAX"):
            node.type = inner
        else:
            node.type = "number"
        agg.type = node.type
    elif k == "neg":
        inner = check(node.args[0], cols)
        _need(node.args[0], NUMERIC, "Minus")
        node.type = inner if inner != "null" else "number"
    elif k == "not":
        check(node.args[0], cols)
        _need(node.args[0], ("boolean",), "NOT")
        node.type = "boolean"
    elif k in ("and", "or"):
        for arg in node.args:
            check(arg, cols)
            _need(arg, ("boolean",), k.upper())
        node.type = "boolean"
    elif k == "cmp":
        a, b = (check(arg, cols) for arg in node.args)
        _unify(a, b, "This comparison would")
        node.type = "boolean"
    elif k == "bin":
        a, b = (check(arg, cols) for arg in node.args)
        if node.value == "+" and "text" in (a, b):
            if {a, b} - {"text", "null"}:
                raise FormulaError("+ joins two texts or adds two numbers, not text and a number.")
            node.type = "text"
        else:
            for arg in node.args:
                _need(arg, NUMERIC, f"{node.value!r}")
            both_int = a in ("integer", "null") and b in ("integer", "null")
            node.type = "integer" if both_int and node.value != "/" else "number"
    elif k == "if":
        args = node.args
        result = "null"
        for index, arg in enumerate(args):
            check(arg, cols)
            is_condition = index % 2 == 0 and index < len(args) - 1
            if is_condition:
                _need(arg, ("boolean",), "IF")
            else:
                result = _unify(result, arg.type, "The IF branches")
        node.type = result
    elif k == "call":
        _check_call(node, cols)
    if node.type == "null" and k != "null":
        raise FormulaError("This part of the formula is always NULL.")  # pragma: no cover
    return node.type


def _check_call(node: Node, cols: dict[str, dict[str, Any]]) -> None:
    name, args = node.value, node.args
    if name in AGGREGATES:
        raise FormulaError(
            f"{name} adds rows up; a calculated field works row by row. Pick the aggregation "
            "on the chart instead."
        )
    if name not in FUNCTIONS:
        allowed = ", ".join(sorted(FUNCTIONS))
        raise FormulaError(f"{name} isn't available. You can use {allowed}.")
    low, high = FUNCTIONS[name]
    if not low <= len(args) <= high:
        count = str(low) if low == high else f"{low} or {high}"
        raise FormulaError(f"{name} takes {count} values.")
    types = [check(a, cols) for a in args]
    if name in ("FLOOR", "CEILING"):
        _need(args[0], NUMERIC, name)
        node.type = "integer"
    elif name in ("ABS", "ZN"):
        _need(args[0], NUMERIC, name)
        node.type = types[0] if types[0] != "null" else "number"
    elif name == "ROUND":
        _need(args[0], NUMERIC, name)
        if len(args) == 2 and (args[1].kind != "num" or not isinstance(args[1].value, int)):
            raise FormulaError("ROUND's second value is a whole number of digits, like 2.")
        node.type = "number" if types[0] == "number" else "integer"
    elif name == "IFNULL":
        node.type = _unify(types[0], types[1], "IFNULL's two values")
    elif name in ("UPPER", "LOWER"):
        _need(args[0], ("text",), name)
        node.type = "text"
    elif name in ("YEAR", "MONTH", "DAY"):
        _need(args[0], DATES, name)
        node.type = "integer"
    elif name == "DATEDIFF":
        unit = args[0]
        if unit.kind != "text" or unit.value.lower() not in DATE_UNITS:
            raise FormulaError("DATEDIFF starts with 'day', 'month' or 'year'.")
        unit.value = unit.value.lower()
        _need(args[1], DATES, name)
        _need(args[2], DATES, name)
        node.type = "integer"


# ---- Writing ---------------------------------------------------------------------------------


def _sql_text(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def to_sql(node: Node) -> str:
    """DuckDB SQL with Tableau's meanings."""
    k, a = node.kind, node.args
    if k == "num":
        return repr(node.value) if isinstance(node.value, float) else str(node.value)
    if k == "text":
        return _sql_text(node.value)
    if k == "bool":
        return "TRUE" if node.value else "FALSE"
    if k == "null":
        return "NULL"
    if k == "date":
        return f"{'DATE' if node.type == 'date' else 'TIMESTAMP'} {_sql_text(node.value)}"
    if k == "field":
        return quote(node.value)
    if k == "param":
        kind, value = (_PARAMETERS.get() or {})[node.value]
        return repr(float(value)) if kind == "number" else _sql_text(str(value))
    if k == "lod":
        agg = a[0]
        over = f"PARTITION BY {', '.join(quote(d) for d in node.value)}" if node.value else ""
        return f"({LOD_SQL[agg.value].format(to_sql(agg.args[0]))} OVER ({over}))"
    if k == "neg":
        return f"(-{to_sql(a[0])})"
    if k == "not":
        return f"(NOT {to_sql(a[0])})"
    if k in ("and", "or"):
        return f"({to_sql(a[0])} {k.upper()} {to_sql(a[1])})"
    if k == "cmp":
        return f"({to_sql(a[0])} {node.value} {to_sql(a[1])})"
    if k == "bin":
        left, right = to_sql(a[0]), to_sql(a[1])
        if node.type == "text":
            return f"({left} || {right})"
        if node.value == "/":
            return f"(CAST({left} AS DOUBLE) / NULLIF(CAST({right} AS DOUBLE), 0))"
        return f"({left} {node.value} {right})"
    if k == "if":
        parts = []
        for index in range(0, len(a) - 1, 2):
            parts.append(f"WHEN {to_sql(a[index])} THEN {to_sql(a[index + 1])}")
        return f"(CASE {' '.join(parts)} ELSE {to_sql(a[-1])} END)"
    if k == "call":
        name = node.value
        if name in ("FLOOR", "CEILING"):
            return f"CAST({name.lower()}({to_sql(a[0])}) AS BIGINT)"
        if name == "ABS":
            return f"abs({to_sql(a[0])})"
        if name == "ROUND":
            digits = a[1].value if len(a) == 2 else 0
            return f"round({to_sql(a[0])}, {digits})"
        if name == "ZN":
            return f"coalesce({to_sql(a[0])}, 0)"
        if name == "IFNULL":
            return f"coalesce({to_sql(a[0])}, {to_sql(a[1])})"
        if name in ("UPPER", "LOWER"):
            return f"{name.lower()}({to_sql(a[0])})"
        if name in ("YEAR", "MONTH", "DAY"):
            return f"CAST({name.lower()}({to_sql(a[0])}) AS BIGINT)"
        if name == "DATEDIFF":
            return f"date_diff('{a[0].value}', {to_sql(a[1])}, {to_sql(a[2])})"
    raise AssertionError(k)  # pragma: no cover


def _tableau_field(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def to_tableau(node: Node) -> str:
    """The same formula in Tableau's own syntax, written out evenly."""
    k, a = node.kind, node.args
    if k == "num":
        return repr(node.value) if isinstance(node.value, float) else str(node.value)
    if k == "text":
        return "'" + node.value.replace("'", "''") + "'"
    if k == "bool":
        return "TRUE" if node.value else "FALSE"
    if k == "null":
        return "NULL"
    if k == "date":
        return f"#{node.value}#"
    if k == "field":
        return _tableau_field(node.value)
    if k == "param":
        return "[Parameters]." + _tableau_field(node.value)
    if k == "lod":
        dims = "".join(" " + _tableau_field(d) + "," for d in node.value).rstrip(",")
        agg = a[0]
        return f"{{FIXED{dims} : {agg.value}({to_tableau(agg.args[0])})}}"
    if k == "neg":
        return f"(-{to_tableau(a[0])})"
    if k == "not":
        return f"(NOT {to_tableau(a[0])})"
    if k in ("and", "or"):
        return f"({to_tableau(a[0])} {k.upper()} {to_tableau(a[1])})"
    if k in ("cmp", "bin"):
        return f"({to_tableau(a[0])} {node.value} {to_tableau(a[1])})"
    if k == "if":
        out = f"IF {to_tableau(a[0])} THEN {to_tableau(a[1])}"
        for index in range(2, len(a) - 1, 2):
            out += f" ELSEIF {to_tableau(a[index])} THEN {to_tableau(a[index + 1])}"
        if a[-1].kind != "null":
            out += f" ELSE {to_tableau(a[-1])}"
        return out + " END"
    if k == "call":
        return f"{node.value}({', '.join(to_tableau(x) for x in a)})"
    raise AssertionError(k)  # pragma: no cover


@dataclass(frozen=True)
class Compiled:
    type: str
    sql: str
    tableau: str
    fields: tuple[str, ...]


def _fields(node: Node) -> list[str]:
    own = [node.value] if node.kind == "field" else list(node.value) if node.kind == "lod" else []
    return own + [f for arg in node.args for f in _fields(arg)]


def _params(node: Node) -> list[str]:
    own = [node.value] if node.kind == "param" else []
    return own + [p for arg in node.args for p in _params(arg)]


def parameters_used(text: str) -> list[str]:
    """The parameters a formula names (empty when it can't be read)."""
    try:
        return list(dict.fromkeys(_params(parse(text))))
    except FormulaError:
        return []


def compile_formula(
    text: str, cols: dict[str, dict[str, Any]], params: dict[str, tuple[str, Any]] | None = None
) -> Compiled:
    """Parses and checks ``text`` against the data file's columns (and the dashboard's
    parameters, name -> (type, value)); raises FormulaError."""
    token = _PARAMETERS.set(params or {})
    try:
        node = parse(text)
        kind = check(node, cols)
        if kind == "null":
            raise FormulaError("This formula is always NULL.")
        if not _fields(node):
            raise FormulaError(
                "A calculated field uses at least one field of the data, like [Sales]."
            )
        return Compiled(kind, to_sql(node), to_tableau(node), tuple(dict.fromkeys(_fields(node))))
    finally:
        _PARAMETERS.reset(token)
