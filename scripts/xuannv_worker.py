#!/usr/bin/env python3
"""One bounded local operation, JSON on stdin/stdout; no network or arbitrary code API."""
from __future__ import annotations
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def execute(request):
    from gep_core.xuannv import DatasetError
    from gep_core.xuannv_spatial import Assets, spatial_parameters, selection, soil_retention, similar_places, save_preview
    root = Path(request["root"])
    operation = request["operation"]
    year = request["year"]
    geometry = request.get("geometry")
    assets = Assets(root)
    output = request["output"]
    if operation in {"area", "predict"}:
        win, mask, coverage = selection(assets, geometry)
        predicted = None
        if operation == "predict":
            from gep_core.xuannv_inference import predict, full_grid_prediction
            if geometry is None or request.get("post_processed", False):
                predicted = full_grid_prediction(assets, win)
            else:
                predicted = predict(assets, win)
        result = spatial_parameters(root, year, geometry, request.get("class_code", ""), predicted=predicted)
        if result.get("error"):
            return result
        image = assets.array("products/final_class.npy", win) if predicted is None else predicted["classes"]
        result["image"] = save_preview(__import__("numpy").where(mask, image, 0), output)
        return result
    if operation == "similarity":
        result, scores = similar_places(assets, request.get("points"), geometry,
                                        months=request.get("months"), top_k=request.get("top_k", 10))
        r0, _, c0, _ = result["coverage"]["window"]
        result["image"] = save_preview(scores, output, continuous=True,
                                        markers=[(p["row"]-r0, p["col"]-c0) for p in result["matches"]])
        return result
    if operation == "soil":
        inputs = request.get("soil_inputs") or {}
        return soil_retention(root, year, geometry, inputs.get("erosivity"), inputs.get("erodibility"),
                              ["U", "F", "O", "C"] if request.get("class_codes") is None else request["class_codes"])
    raise DatasetError("E_XUANNV_OPERATION", "不支持的玄女分析操作。")


def main():
    try:
        data = sys.stdin.read(131073)
        if len(data) > 131072:
            raise ValueError("请求过大")
        request = json.loads(data, parse_constant=lambda value: (_ for _ in ()).throw(ValueError("非法数值")))
        if type(request.get("year")) is not int or not 1900 <= request["year"] <= 2100:
            raise ValueError("年份无效")
        result = execute(request)
    except Exception as exc:
        from gep_core.xuannv import DatasetError
        if isinstance(exc, DatasetError):
            result = {"error": exc.code, "message": str(exc), "formal": False}
        elif isinstance(exc, ImportError):
            result = {"error": "E_XUANNV_ENV", "message": "玄女推理环境依赖尚未安装完整。", "formal": False}
        else:
            import traceback
            traceback.print_exc(file=sys.stderr)
            result = {"error": "E_XUANNV_INPUT" if isinstance(exc, (ValueError, KeyError, TypeError)) else "E_XUANNV_WORKER",
                      "message": "请求或数据结构不符合已适配版本，请检查范围与输入。", "formal": False}
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
