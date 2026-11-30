"""Build/check the attributed 2025 Haidian agriculture statistics supplement.

No network or model access is performed. Download the linked official XLSX first.
Default mode checks the committed manifest against the original workbook. Use
--write only to regenerate it after reviewing this source and its pinned hash.
The monetary conversion below is normalization, not independent GEP accounting.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DATASET = "haidian-2025-supply-statistics-v1"
SOURCE = "haidian-agriculture-statistics-2025-q4"
METHOD_SOURCE = "beijing-suburban-statistics-2025-2026"
SHEET = "季度数据1农林牧渔总产值"
PAGE_URL = "https://zyk.bjhd.gov.cn/sjkf/jdsj/202601/t20260126_4803285.shtml"
XLSX_URL = "https://zyk.bjhd.gov.cn/sjkf/jdsj/202601/P020260126582799066559.xlsx"
IMAGE_URL = "https://zyk.bjhd.gov.cn/sjkf/jdsj/202601/W020260126582798077527.png"
METHOD_URL = "https://tjj.beijing.gov.cn/zwgkai/tjzd_31386/cgdczd/2025nb2026db/jctjbbzd_2025/qt_2025/202603/P020260316604144846752.pdf"
XLSX_SHA = "0369c0ca8700866d35a246011f67576eeeba3a58c140c64b814afa4a2eab7116"
IMAGE_SHA = "94bd6d7d8e2b1a48bb88206f893c9845a04703d18714f6d03766794974547d05"
METHOD_SHA = "3b01f69fa06cc981028310fc1c0dbe71a02d7fbcb0d7e5a0070b078dc547e1e4"
EXPECTED = {"E5": "45270.3", "E6": "27536.0", "E7": "17734.3", "E8": "0",
            "E9": "0", "E10": "0", "E12": "26651"}
SCOPE = "海淀区农林牧渔业生产统计范围，包括生产单位、二三产业法人单位中的农业生产活动、农业服务单位和农户"
BASE_LIMITATIONS = [
    "这是2025年全年官方统计产值，非独立核算的GEP产品价值；未扣除人工、资本等投入贡献。",
    "统计行业分类与来稿GEP报告科目不完全一致；本补充资料不替换报告14.20亿元，不与报告值相加，不自动纳入GEP合计。",
    "按属地农业生产活动口径使用；不得替换为驻区企业全国销售收入、农业科技收入或种业销售额。",
]


def read_cells(path: Path) -> dict[str, str]:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != XLSX_SHA:
        raise ValueError("原始XLSX的SHA256不匹配；请核对来源版本，不能静默更新数值")
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        sheets = workbook.findall("m:sheets/m:sheet", ns)
        if len(sheets) != 1 or sheets[0].get("name") != SHEET:
            raise ValueError("原始工作表名称或数量不匹配")
        strings = ["".join(si.itertext()) for si in
                   ET.fromstring(archive.read("xl/sharedStrings.xml")).findall("m:si", ns)]
        cells = {}
        for cell in ET.fromstring(archive.read("xl/worksheets/sheet1.xml")).findall(".//m:c", ns):
            value = cell.find("m:v", ns)
            if value is not None:
                cells[cell.get("r")] = strings[int(value.text)] if cell.get("t") == "s" else value.text
    for cell, expected in {"C2": "农林牧渔业生产情况", "E3": "2025年", "E4": "1-4季度",
                           "D5": "万元", "D6": "万元", "D7": "万元", "D8": "万元",
                           "D9": "万元", "D10": "万元", "D12": "吨", **EXPECTED}.items():
        if cells.get(cell) != expected:
            raise ValueError(f"原表单元格{cell}不匹配：{cells.get(cell)!r}")
    if sum(Decimal(cells[f"E{i}"]) for i in range(6, 11)) != Decimal(cells["E5"]):
        raise ValueError("本来源中的行业统计值之和与原表总计不一致")
    if "第二、三产业法人单位中的农林牧渔业生产活动" not in cells.get("C13", ""):
        raise ValueError("缺少已核对的统计范围原文")
    return cells


def statistical_ref(cells, row):
    name = "".join(cells[f"C{row}"].split()).removeprefix("其中：")
    unit = cells[f"D{row}"]
    return {
        "source_id": SOURCE, "title": "农林牧渔业总产值（2025年1—4季度）",
        "location": f"XLSX工作表“{SHEET}”，{name}，E{row}；表头E3:E4=2025年1—4季度，D{row}={unit}",
        "locator": {"sheet": SHEET, "cells": ["C3", "D3", "E3", "E4", f"C{row}", f"D{row}", f"E{row}"]},
        "quote": f"2025年 | 1-4季度 | {name} | {unit} | {cells[f'E{row}']}",
        "url": XLSX_URL, "sha256": XLSX_SHA, "hash_scope": "full_file",
    }


def method_ref(quote, printed_page=52, pdf_page=54):
    return {"source_id": METHOD_SOURCE, "title": "北京市郊区统计报表制度（2025年统计年报和2026年定期统计报表）",
            "location": f"主要统计指标解释，第{printed_page}页（PDF第{pdf_page}页）",
            "locator": {"printed_page": printed_page, "pdf_page": pdf_page},
            "quote": quote, "url": METHOD_URL + f"#page={pdf_page}",
            "sha256": METHOD_SHA, "hash_scope": "full_file"}


def build_manifest(cells):
    scope_quote = "\n".join(line.strip() for line in cells["C13"].splitlines() if line.strip())
    scope_ref = {"source_id": SOURCE, "title": "农林牧渔业总产值（2025年1—4季度）",
                 "location": f"XLSX工作表“{SHEET}”，C13统计范围、采集渠道及主要指标解释",
                 "locator": {"sheet": SHEET, "cells": ["C13"]}, "quote": scope_quote,
                 "url": XLSX_URL, "sha256": XLSX_SHA, "hash_scope": "full_file"}
    horticulture_ref = method_ref("计算商品性的鲜切花和盆栽花、盆栽观叶植物、观赏苗木、草坪草皮及其他花卉、其他园艺作物的价值。")
    forestry_ref = method_ref("目前采用以费用代替生长量计算产值，即按从事人造林木各项生产活动的成本计算。")
    kinds = [
        ("MP-1", 6, "农业产值", ["农业统计", "种植业产值"],
         ["农业统计包含花卉及盆景园艺等产品，不能全部等同于来稿报告仅列粮食、蔬菜、水果的农业科目；蔬菜及食用菌产量只是农业产品的一部分。"]),
        ("MP-2", 7, "林业产值", ["林业统计"],
         ["林业统计包含林木培育、造林和森林抚育等按成本计价的活动，不是纯苗木、花卉等物质产品价值；本表未给可分离的产品量价明细。",
          "花卉、盆景、观赏苗木及草坪草皮属于农业园艺统计，不能直接按来稿GEP的“苗木、花卉”分类套用全部林业产值。"]),
        ("MP-3", 8, "畜牧业产值", ["牧业产值", "畜牧业统计"],
         ["原表2025年牧业产值明确填0，属于该年度统计产值零值；不表示整个生态系统没有价值，也不能据此替换报告未提供的畜牧业GEP分项。"]),
        ("MP-4", 9, "渔业产值", ["渔业统计"],
         ["原表2025年渔业产值明确填0，属于该年度统计产值零值；不能推断水域没有鱼、没有生态价值，不能将统计产值0改写成未经观测的水产品产量0。"]),
        ("SUPPLY", 5, "农林牧渔业总产值", ["农林牧渔总产值", "农业生产总产值"],
         ["原表农林牧渔服务业产值为0，故该表四个行业统计值之和与总计一致；这里只能核对统计汇总，不是重新核算全部供给产品GEP。",
          "林业统计含造林、抚育等成本计价活动，未经产品范围重分类及投入贡献处理，不能把4.52703亿元直接替换14.20亿元。"]),
    ]
    results = []
    for indicator, row, name, aliases, limitations in kinds:
        value = Decimal(cells[f"E{row}"])
        record = {
            "id": DATASET + ":" + indicator, "dataset_id": DATASET, "indicator_id": indicator,
            "name": name, "metric_label": name + "（统计参考）", "group": "供给产品",
            "region": "海淀", "year": 2025, "kind": "statistical_reference", "role": "supplement",
            "is_supplement": True, "supplements_result_id": "haidian-2025-report-v1:" + indicator,
            "value": int(value * 10000), "unit": "元/年", "display_value": float(value), "display_unit": "万元/年",
            "value_status": "explicit_statistical_zero" if value == 0 else "published_statistics",
            "physical": [], "source_refs": [statistical_ref(cells, row), deepcopy(scope_ref)],
            "method": {"id": "official_agriculture_output_statistics", "name": "官方统计产值；仅登记与单位规范化，未独立核算GEP", "version": "2025全年 / 2026-01-26发布"},
            "verification": {"source": "official_table_checked", "arithmetic": "available" if indicator == "SUPPLY" else "not_recomputed",
                             "business": "not_applicable_to_gep", "label": "官方统计 · 不等同于GEP核算"},
            "coverage": {"scope": SCOPE, "complete": True, "scope_type": "statistical_gross_output",
                         "notice": "完整性仅指所列统计行业与年度，不代表完整GEP供给产品核算。"},
            "price_basis": "2025年现价统计产值", "price_base_year": 2025,
            "boundary_version": "haidian-agricultural-production-statistics-2025",
            "dataset_version": "2026-01-26发布 / XLSX SHA256 " + XLSX_SHA[:12],
            "published_at": "2026-01-26", "can_recalculate": indicator == "SUPPLY",
            "limitations": BASE_LIMITATIONS + limitations, "aliases": aliases,
        }
        if indicator == "MP-1":
            record["physical"] = [{"name": "蔬菜及食用菌产量", "value": int(cells["E12"]), "unit": "吨/年",
                                   "kind": "statistical_quantity", "coverage": "农业产品的部分产量，不代表全部农业产量",
                                   "source_refs": [statistical_ref(cells, 12)]}]
            record["source_refs"].append(horticulture_ref)
        if indicator in {"MP-2", "SUPPLY"}:
            record["source_refs"].extend([forestry_ref, horticulture_ref])
        if indicator == "SUPPLY":
            record["source_refs"].append(statistical_ref(cells, 10))
            record["component_ids"] = [DATASET + ":MP-" + str(i) for i in range(1, 5)]
            record["calculation_method"] = "statistical_industry_sum"
        results.append(record)
    return {
        "schema_version": 1, "id": DATASET, "title": "海淀区2025年农业生产统计补充资料",
        "region": "海淀", "region_label": "北京市海淀区", "year": 2025,
        "version": "2026-01-26发布 / XLSX SHA256 " + XLSX_SHA[:12],
        "kind": "statistical_reference", "is_supplement": True, "published_at": "2026-01-26",
        "price_basis": "2025年现价统计产值", "price_base_year": 2025,
        "boundary_version": "haidian-agricultural-production-statistics-2025",
        "verification": {"source": "official_table_checked", "arithmetic": "aggregate_check_available",
                         "business": "not_applicable_to_gep", "label": "官方统计 · 不等同于GEP核算"},
        "coverage": {"scope": SCOPE, "complete": True, "indicator_count": 4,
                     "scope_type": "statistical_gross_output", "notice": "仅供统计对照，不替换原GEP成果。"},
        "limitations": BASE_LIMITATIONS,
        "sources": [
            {"id": SOURCE, "title": "农林牧渔业总产值（2025年1—4季度）", "publisher": "海淀统计局队",
             "kind": "official_statistics", "published_at": "2026-01-26", "data_year": 2025,
             "url": PAGE_URL, "attachment_url": XLSX_URL, "filename": "P020260126582799066559.xlsx",
             "sha256": XLSX_SHA, "hash_scope": "full_file", "image_url": IMAGE_URL,
             "image_sha256": IMAGE_SHA, "original_required": False,
             "corroborating_url": "https://zyk.bjhd.gov.cn/sjkf/tjgb/202604/t20260410_4811526.shtml",
             "price_basis_location": "2025年国民经济和社会发展统计公报，四、农业",
             "price_basis_quote": "全区实现农林牧渔业总产值4.5亿元，按现价计算，比上年增长9.6%。",
             "notice": "已核对官方网页表格图片与原始XLSX。表头为2025年1—4季度，产值万元、产量吨；0来自实际单元格，非缺失值填补。"},
            {"id": METHOD_SOURCE, "title": "北京市郊区统计报表制度（2025年统计年报和2026年定期统计报表）",
             "publisher": "国家统计局制定，北京市统计局补充、印制", "kind": "official_statistical_method",
             "published_at": "2026-01", "url": METHOD_URL, "sha256": METHOD_SHA,
             "hash_scope": "full_file", "original_required": False,
             "notice": "用于解释统计行业分类与产值计算边界；不是海淀产品量价数据。"},
        ],
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--xlsx", type=Path, default=ROOT / "logs/supply-20261130/research/haidian2025-q4.xlsx")
    parser.add_argument("--output", type=Path, default=ROOT / "gep_core/catalog/haidian_2025_supply_statistics.json")
    parser.add_argument("--write", action="store_true", help="write the reviewed deterministic manifest; otherwise check it")
    args = parser.parse_args()
    manifest = build_manifest(read_cells(args.xlsx))
    if args.write:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
    elif json.loads(args.output.read_text()) != manifest:
        raise ValueError("目录与原始XLSX和已审阅的构建规则不一致")
    print(json.dumps({"status": "written" if args.write else "verified", "dataset_id": DATASET,
                      "xlsx_sha256": XLSX_SHA, "result_count": len(manifest["results"]),
                      "published_total_yuan": manifest["results"][-1]["value"],
                      "notice": "单位规范化和来源核对；未独立核算GEP。"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
