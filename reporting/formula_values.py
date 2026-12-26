"""Save the result of every formula in the workbook file.

openpyxl writes a formula without its result. Excel fills it in when it calculates, but a preview, a phone or
Excel's Protected View shows an empty cell. This module works out the formulas that workbook.py uses and stores
the results beside them. The formulas stay live: Excel calculates them again when the file is opened.
An unknown function or a formula that cannot be worked out is an error, never an empty cell.
"""
import math
import numbers
import os
import re
import statistics
import zipfile
from xml.sax.saxutils import escape

from openpyxl.formula import Tokenizer
from openpyxl.utils import range_boundaries


def _number(value):
    return isinstance(value, numbers.Real) and not isinstance(value, bool)


def _numbers(arguments):
    """Like Excel, text and empty cells inside a range are left out."""
    for argument in arguments:
        value = argument()
        yield from (v for v in (value if isinstance(value, list) else [value]) if _number(v))


def _isnumber(argument):
    value = argument()
    return Flags(_number(v) for v in value) if isinstance(value, list) else _number(value)


def _sumproduct(*arguments):
    return sum(math.prod(v if _number(v) else 0 for v in row) for row in zip(*(a() for a in arguments), strict=True))


def _round(value, digits):
    """Excel rounds a half away from zero, Python to the even number."""
    scale = 10 ** digits()
    return math.copysign(math.floor(abs(value()) * scale + 0.5), value()) / scale


class Flags(list):
    """Result of ISNUMBER on a range. Excel writes --ISNUMBER(...) to turn true and false into 1 and 0."""
    def __neg__(self):
        return Flags(-int(v) for v in self)


# Every argument arrives as a function, so IF only works out the branch it needs
FUNCTIONS = {
    "IF": lambda test, yes, no: yes() if test() else no(),
    "OR": lambda *a: any(x() for x in a),
    "AND": lambda *a: all(x() for x in a),
    "ISNUMBER": _isnumber,
    "ABS": lambda a: abs(a()),
    "ROUND": _round,
    "MIN": lambda *a: min(_numbers(a)),
    "MAX": lambda *a: max(_numbers(a)),
    "AVERAGE": lambda *a: statistics.fmean(_numbers(a)),
    "MEDIAN": lambda *a: statistics.median(_numbers(a)),
    "SUMPRODUCT": _sumproduct,
    "COUNTIF": lambda cells, wanted: sum(v == wanted() for v in cells()),
}
OPERATORS = {"=": "==", "<>": "!=", "<": "<", ">": ">", "<=": "<=", ">=": ">=", "+": "+", "-": "-", "*": "*", "/": "/"}


def _python(formula):
    """The formula as a Python expression."""
    parts = []
    for token in Tokenizer(formula).items:
        if token.type == "WHITE-SPACE":
            continue
        if token.type == "FUNC" and token.subtype == "OPEN":
            name = token.value[:-1].upper()
            if name not in FUNCTIONS:
                raise ValueError(f"Function {name} is not known in {formula}")
            parts.append(f"{name}(lambda: ")
        elif token.type == "SEP" and token.value == ",":
            parts.append(", lambda: ")
        elif token.type in ("FUNC", "PAREN"):
            parts.append(token.value)
        elif token.type == "OPERAND" and token.subtype == "RANGE":
            parts.append(f"cell({token.value!r})")
        elif token.type == "OPERAND" and token.subtype == "NUMBER":
            parts.append(token.value)
        elif token.type == "OPERAND" and token.subtype == "TEXT":
            parts.append(repr(token.value[1:-1].replace('""', '"')))
        elif token.type.startswith("OPERATOR") and token.value in OPERATORS:
            parts.append(OPERATORS[token.value])
        else:
            raise ValueError(f"{token.value} is not known in {formula}")
    return "".join(parts)


def calculate(wb):
    """{(sheet, cell): result} for every formula in the workbook."""
    results, open_cells = {}, set()

    def value_of(sheet, row, column):
        cell = wb[sheet].cell(row, column)
        if cell.data_type != "f":
            return "" if cell.value is None else cell.value
        key = (sheet, cell.coordinate)
        if key not in results:
            if key in open_cells:
                raise ValueError(f"{sheet}!{cell.coordinate} refers to itself")
            open_cells.add(key)

            def lookup(reference):
                other, _, area = reference.rpartition("!")
                other = other.strip("'") or sheet
                left, top, right, bottom = range_boundaries(area)
                found = [value_of(other, r, c) for r in range(top, bottom + 1) for c in range(left, right + 1)]
                return found if ":" in area else found[0]
            try:
                results[key] = eval(_python(cell.value), {"__builtins__": {}, "cell": lookup, **FUNCTIONS})   # only our own formulas
            except (TypeError, ZeroDivisionError, statistics.StatisticsError) as error:
                raise ValueError(f"{sheet}!{key[1]} {cell.value}: {error}") from error
        return results[key]

    for ws in wb:
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    value_of(ws.title, cell.row, cell.column)
    return results


FORMULA_CELL = re.compile(r'<c r="([A-Z]+\d+)"([^>]*)><f>(.*?)</f><v\s*(?:/>|></v>)</c>', re.S)


def save_with_values(wb, path):
    """Save the workbook with a result beside every formula. The file only gets its final name when it is complete."""
    results, written = calculate(wb), 0
    draft, final = path.with_suffix(".draft"), path.with_suffix(".part")
    try:
        wb.save(draft)
        with zipfile.ZipFile(draft) as old, zipfile.ZipFile(final, "w", zipfile.ZIP_DEFLATED) as new:
            sheets = {f"xl/worksheets/sheet{i}.xml": ws.title for i, ws in enumerate(wb.worksheets, start=1)}
            for item in old.infolist():
                content = old.read(item)
                if item.filename in sheets:
                    def fill(match, sheet=sheets[item.filename]):
                        nonlocal written
                        written += 1
                        value = results[(sheet, match[1])]
                        style = re.sub(r'\s+t="[^"]*"', "", match[2])
                        kind, text = (' t="str"', escape(value)) if isinstance(value, str) else ("", repr(float(value)))
                        return f'<c r="{match[1]}"{style}{kind}><f>{match[3]}</f><v>{text}</v></c>'
                    content = FORMULA_CELL.sub(fill, content.decode("utf-8")).encode("utf-8")
                new.writestr(item, content)
        if written != len(results):
            raise ValueError(f"{written} of {len(results)} formula results were saved")
        os.replace(final, path)
    finally:
        draft.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
    return path
