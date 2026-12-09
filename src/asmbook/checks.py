"""`%assert`: a small, safe expression language over registers, flags and labels."""

from __future__ import annotations

import ast
import operator
from typing import TYPE_CHECKING

from asmbook import arch
from asmbook.views import ALL_NAMES, _register

if TYPE_CHECKING:
    from collections.abc import Callable

    from asmbook.machine import Machine


class CheckError(Exception):
    """The expression is not allowed or refers to something unknown."""


_BINARY: dict[type, Callable[[int, int], int]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.BitAnd: operator.and_,
    ast.BitOr: operator.or_,
    ast.BitXor: operator.xor,
    ast.LShift: operator.lshift,
    ast.RShift: operator.rshift,
}
_COMPARE: dict[type, Callable[[int, int], bool]] = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}


MAX_BITS = 256  # bounds every value, so an expression cannot exhaust time or memory


def _binary(op: ast.operator, left: int, right: int) -> int:
    if isinstance(op, (ast.LShift, ast.RShift)) and not 0 <= right <= MAX_BITS:
        msg = f"shift amount {right} is out of range (0 to {MAX_BITS})"
        raise CheckError(msg)
    if isinstance(op, (ast.FloorDiv, ast.Mod)) and right == 0:
        msg = "division by zero"
        raise CheckError(msg)
    result = _BINARY[type(op)](left, right)
    if result.bit_length() > MAX_BITS:
        msg = f"value too large (more than {MAX_BITS} bits)"
        raise CheckError(msg)
    return result


def _signed(value: int, bits: int = 64) -> int:
    value &= (1 << bits) - 1
    return value - (1 << bits) if value >> (bits - 1) else value


def evaluate(machine: Machine, expression: str) -> tuple[bool, dict[str, int]]:  # noqa: C901
    """Evaluate `expression`; return (truth, the names it read and their values)."""
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as error:
        msg = f"cannot parse '{expression}': {error.msg}"
        raise CheckError(msg) from None
    values = machine.registers()
    used: dict[str, int] = {}

    def name(identifier: str) -> int:
        lowered = identifier.lower()
        if lowered in ALL_NAMES:
            value = _register(values, lowered)[0]
        elif lowered in arch.FLAGS:
            value = values[lowered]
        elif identifier in machine.symbols:
            value = machine.symbols[identifier]
        else:
            msg = f"unknown name '{identifier}' (a register, flag n/z/c/v, or label)"
            raise CheckError(msg)
        used[identifier] = value
        return value

    def walk(node: ast.AST) -> int:  # noqa: C901, PLR0911, PLR0912 - one branch per node kind
        match node:
            case ast.Expression(body=body):
                return walk(body)
            case ast.Constant(value=bool() | int() as value):
                return int(value)
            case ast.Name(id=identifier):
                return name(identifier)
            case ast.UnaryOp(op=ast.USub(), operand=operand):
                return -walk(operand)
            case ast.UnaryOp(op=ast.Invert(), operand=operand):
                return ~walk(operand)
            case ast.UnaryOp(op=ast.Not(), operand=operand):
                return int(not walk(operand))
            case ast.BinOp(left=left, op=op, right=right) if type(op) in _BINARY:
                return _binary(op, walk(left), walk(right))
            case ast.BoolOp(op=ast.And(), values=items):
                return int(all(walk(item) for item in items))
            case ast.BoolOp(op=ast.Or(), values=items):
                return int(any(walk(item) for item in items))
            case ast.Compare(left=left, ops=ops, comparators=rights):
                current = walk(left)
                for op, right in zip(ops, rights, strict=True):
                    if type(op) not in _COMPARE:
                        break
                    value = walk(right)
                    if not _COMPARE[type(op)](current, value):
                        return 0
                    current = value
                else:
                    return 1
            case ast.Call(func=ast.Name(id="signed"), args=[argument], keywords=[]):
                inner = argument.id.lower() if isinstance(argument, ast.Name) else ""
                return _signed(walk(argument), 32 if inner.startswith("w") else 64)
        msg = f"'{ast.unparse(node)}' is not allowed in %assert"
        raise CheckError(msg)

    return bool(walk(tree)), used
