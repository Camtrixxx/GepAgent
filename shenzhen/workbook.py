"""Excel entry for the same validated rows as the CSV import."""

import csv
import io
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from .forecast import HEADERS, SCOPE, UNITS, parse_observations


def template():
    book = Workbook()
    data = book.active
    data.title = "2026年填报"
    data.append(HEADERS)
    for name, unit in UNITS.items():
        data.append([SCOPE, 2026, name, "全年", None, None, unit, None])
    data.freeze_panes = "D2"
    for i, width in enumerate([36, 10, 21, 18, 16, 16, 16, 36], 1):
        data.column_dimensions[get_column_letter(i)].width = width
    for cell in data[1]:
        cell.fill = PatternFill("solid", fgColor="126B59")
        cell.font = Font(color="FFFFFF", bold=True)
    for row in data.iter_rows(min_row=2, max_row=61):
        for cell in row:
            if cell.column == 4:
                cell.number_format = "@"
            if cell.column in (4, 5, 6, 8):
                cell.fill = PatternFill("solid", fgColor="EAF6EF")
    help_sheet = book.create_sheet("填写说明")
    help_sheet.column_dimensions["A"].width = 108
    for text in [
        "仅填写第一张表。每个指标可复制多行，未掌握的指标保留空白。请填数值，不要使用公式。",
        "月份填 1 至 12 的整数，累计区间填 1-6 等，年度汇总填“全年”。同一指标的月份不能重复。",
        "两列数值应对应相同时间段和单位。全年同期值应与 2025 年参考报告一致。",
        "水资源填本地供水量，调节气候填节能量，涵养水源填水源涵养量，不能用供水量代替。",
        "来源请填写数据提供单位及表名。提交后请检查截止月份。",
    ]:
        help_sheet.append([text])
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def parse(raw):
    if len(raw) > 1024 * 1024:
        raise ValueError("Excel 文件过大，请使用模板并控制在 1 MB 以内")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if (
                len(z.infolist()) > 100
                or sum(i.file_size for i in z.infolist()) > 8000000
            ):
                raise ValueError("请仅保留填报模板中的工作表")
        book = load_workbook(io.BytesIO(raw), read_only=True, keep_links=False)
        try:
            sheet = book.worksheets[0]
            sheet.reset_dimensions()
            out = io.StringIO()
            writer = csv.writer(out)
            for index, row in enumerate(sheet.iter_rows(), 1):
                if index > 250 or len(row) > 32:
                    raise ValueError("请仅填写模板中的数据区域")
                if any(c.data_type in {"f", "e"} for c in row):
                    raise ValueError(f"第 {index} 行含公式或错误值，请粘贴为数值")
                cells = [c.value for c in row]
                if any(v is not None for v in cells[8:]):
                    raise ValueError(f"第 {index} 行有模板之外的内容")
                if any(v is not None for v in cells):
                    writer.writerow((cells + [None] * 8)[:8])
        finally:
            book.close()
    except Exception as exc:
        if isinstance(exc, ValueError) and any(
            "\u4e00" <= c <= "\u9fff" for c in str(exc)
        ):
            raise
        raise ValueError("无法读取 Excel 文件，请使用下载的 .xlsx 模板") from exc
    return parse_observations(out.getvalue().encode())
