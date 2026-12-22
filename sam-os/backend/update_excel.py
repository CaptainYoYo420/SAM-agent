from pathlib import Path
import openpyxl

file_path = Path(__file__).resolve().parent.parent / "sam_architectural_matrix.xlsx"
try:
    wb = openpyxl.load_workbook(file_path)
    ws = wb.active
    ws['F4'] = "Create a nodebase workflow to automate large horizon tasks across SAM OS components."
    wb.save(file_path)
    print("Successfully updated F4 in", file_path)
except Exception as e:
    print("Error:", e)
