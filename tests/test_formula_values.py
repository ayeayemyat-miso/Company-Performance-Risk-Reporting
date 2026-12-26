"""The results saved beside the Excel formulas. They must be the values Excel itself would show."""
import openpyxl
import pytest

from reporting.formula_values import calculate, save_with_values


def workbook(**formulas):
    wb = openpyxl.Workbook()
    wb.active.title = "Data"
    for cell, value in {"A1": 8, "A2": 2, "A4": "text", "B1": 50, "B2": 30, "B4": 20}.items():   # A3 stays empty
        wb.active[cell] = value
    ws = wb.create_sheet("Two words")
    for cell, formula in formulas.items():
        ws[cell] = formula
    return wb


@pytest.mark.parametrize("formula, expected", [
    ("=Data!A1/Data!A2-1", 3),
    ('=IF(Data!A3="","",Data!A1/Data!A3)', ""),                      # the branch that would divide by nothing is not used
    ('=IF(OR(Data!A1<>8,AND(Data!A2>=2,Data!A1<9)),"yes","no")', "yes"),
    ("=MEDIAN(Data!A1:A4)", 5),                                       # text and empty cells are left out
    ("=100*MIN(1,MAX(0,(Data!A1-10)/(0-10)))", 20),
    ("=SUMPRODUCT(Data!$B$1:$B$4,Data!A1:A4)", 460),
    ("=SUMPRODUCT(Data!$B$1:$B$4,--ISNUMBER(Data!A1:A4))", 80),
    ("=ROUND(Data!A2+0.5,0)", 3), ("=ROUND(0-Data!A2-0.5,0)", -3),    # Excel rounds a half away from zero
    ('=COUNTIF(Data!A1:A4,"text")', 1)])
def test_same_result_as_excel(formula, expected):
    assert calculate(workbook(A1=formula))[("Two words", "A1")] == expected


def test_results_are_in_the_file_and_formulas_stay_live(tmp_path):
    wb = workbook(A1="=Data!A1/Data!A2", A2='=IF(A1>3,"R&D <ok>","")', A3="='Two words'!A1*2")
    path = save_with_values(wb, tmp_path / "report.xlsx")
    shown = openpyxl.load_workbook(path, data_only=True)["Two words"]
    live = openpyxl.load_workbook(path)["Two words"]
    assert [shown[c].value for c in ("A1", "A2", "A3")] == [4, "R&D <ok>", 8]
    assert live["A3"].value == "='Two words'!A1*2"
    assert [f.name for f in tmp_path.iterdir()] == ["report.xlsx"]    # no half-finished file is left


@pytest.mark.parametrize("formula", ["=VLOOKUP(1,Data!A1:B2,2)", "=Data!A1/(Data!A2-2)", "=A1"])
def test_formula_without_a_result_stops_the_report(tmp_path, formula):
    with pytest.raises(ValueError):
        save_with_values(workbook(A1=formula), tmp_path / "report.xlsx")
    assert not list(tmp_path.iterdir())
