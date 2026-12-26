"""Open a workbook in Excel, recalculate it, and report errors. Optional: save it and make a PDF. Windows only.

python tools/recalculate.py <workbook.xlsx> [--save copy.xlsx] [--pdf copy.pdf]
"""
import argparse
from pathlib import Path

import win32com.client


def recalculate(source, save=None, pdf=None):
    excel = win32com.client.DispatchEx("Excel.Application")   # a separate Excel, not the one you may have open
    try:
        excel.DisplayAlerts = False
        book = excel.Workbooks.Open(str(Path(source).resolve()), ReadOnly=True)
        excel.CalculateFull()
        errors, formulas = [], 0
        for sheet in book.Worksheets:
            for row in sheet.UsedRange.Formula:
                formulas += sum(isinstance(v, str) and v.startswith("=") for v in row)
            for i, row in enumerate(sheet.UsedRange.Value, start=1):
                for j, value in enumerate(row, start=1):
                    if isinstance(value, int) and value < -2146826200:   # Excel error codes
                        errors.append(f"{sheet.Name} row {i} column {j}")
        check = book.Worksheets("Reconciliation")
        results = [r[0] for r in check.Range(f"F6:F{check.UsedRange.Rows.Count}").Value]
        summary = {"formulas": formulas, "errors": errors, "reconciled": results.count("OK"),
                   "differences": len(results) - results.count("OK")}
        if save:
            book.SaveCopyAs(str(Path(save).resolve()))
        if pdf:
            book.ExportAsFixedFormat(0, str(Path(pdf).resolve()))
        book.Close(False)
        return summary
    finally:
        excel.Quit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("workbook")
    parser.add_argument("--save")
    parser.add_argument("--pdf")
    a = parser.parse_args()
    print(recalculate(a.workbook, a.save, a.pdf))
