"""GEP MCP server exposed to nanobot.

Tools only propose evidence; grading, validation, state and audit are decided by
gep_core.service. There is deliberately no tool to set state, grade or unlock.
"""

from __future__ import annotations

import sys
import os
import re
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from gep_core import engine  # noqa: E402
from gep_core.service import GepService  # noqa: E402
from gep_core.store import Evidence  # noqa: E402

mcp = FastMCP("gep")
svc = GepService()


def _catalog():
    # Kept in the deterministic layer; no separate retrieval service or agent.
    from gep_core.results import ResultCatalog
    return ResultCatalog(svc.root)


def _catalog_error(exc: Exception) -> dict:
    if isinstance(exc, KeyError):
        return {"error": "E_RESULT_NOT_FOUND", "message": "未找到这条成果，请先查询当前地区和年份的成果编号。"}
    return {"error": "E_RESULT_INPUT", "message": str(exc)}


def _read_only_error() -> dict | None:
    if os.environ.get("GEP_AGENT_READ_ONLY") == "1":
        return {"error": "E_READ_ONLY", "message": "公开问答不能修改共享核算资料；可继续查询、复算或进行有依据的情景估算。"}
    return None


@mcp.tool()
def query_results(region: str, year: int, query: str = "") -> dict:
    """定位地区/年度的现有数据、指标编号、计算可用性与来源。query可填固碳、GEP等指标名，留空看年度全貌。
    默认估值/价值多少问题：can_recalculate=true且范围匹配时，接着调用recalculate_result执行计算，以其结果回答。
    明确查原报告数值、查来源/单位/概念或价格观测时可直接回答；会话已有适用成功计算则沿用，不重复计算。
    严格匹配地区与年份；没有结果不代表网上没有资料，可继续自主检索。
    value=null表示没有分项值，不能用0或所属合计代替；报告引用不等于本系统复算或业务审定。
    供给产品的supplementary_results为同年官方行业产值参考，保留真实零值；不是GEP净贡献，不替换或加到原报告总值。
    指标详情及原文用get_result。北京市碳价应显式查询region=北京，不能把价格变化称为海淀GEP变化。"""
    try:
        result = _catalog().query(region, year, query)
    except (KeyError, ValueError) as exc:
        return _catalog_error(exc)
    # Keep the first query short enough to answer ordinary questions quickly.
    fields = {"id", "dataset_id", "indicator_id", "name", "group", "kind", "value", "unit", "display_value",
              "display_unit", "physical", "limitations", "included_in", "coverage", "can_recalculate",
              "region", "year", "role", "metric_label", "supplements_result_id"}
    rows = []
    for row in result.get("results", []):
        brief = {k: v for k, v in row.items() if k in fields}
        brief["verification"] = {k: v for k, v in row.get("verification", {}).items() if k in {"business", "label"}}
        brief["source_refs"] = [{k: v for k, v in ref.items() if k in {"source_id", "location", "quote", "url"}}
                                for ref in row.get("source_refs", [])]
        if row.get("supplementary_results"):
            brief["supplementary_results"] = [{k: v for k, v in item.items() if k in {
                "id", "dataset_id", "indicator_id", "name", "metric_label", "kind", "value", "unit",
                "region", "year", "can_recalculate", "supplements_result_id", "coverage"}}
                for item in row["supplementary_results"]]
        rows.append(brief)
    return {**result, "results": rows,
            "detail_notice": "此处为成果目录；完整来源指纹、方法及参数用get_result读取。"}


@mcp.tool()
def get_result(result_id: str) -> dict:
    """读取query_results返回的成果编号，查看原值、实物量、原文定位、来源指纹、方法、数据版本与限制。
    这是结果引用；报告原值与系统复算必须分开。供给科目若仅有合计，不得为每个子科目重复赋合计。
    原文中的算式可能存在单位、类别顺序或符号歧义，复算请调用recalculate_result保留解释记录。"""
    try:
        return _catalog().get_result(result_id)
    except (KeyError, ValueError) as exc:
        return _catalog_error(exc)


@mcp.tool()
def recalculate_result(result_id: str, overrides: dict[str, float] | None = None) -> dict:
    """用已登记参数实际计算生态价值，返回本次结果、输入、公式、数字代入与来源，不覆盖已有资料值。
    默认业务数值问题应在定位编号后调用本工具，不必等用户另说复算；明确只查原值/来源时不强行调用。
    先query_results/get_result获得编号。overrides可给carbon_price（元/吨二氧化碳）做固碳价格情景。
    整份GEP复核只需调用一次GEP编号，内部已实际复算全部10项调节服务并汇总；REGULATION编号也包含这10项。
    不要同时重复调用GEP、REGULATION和十个分项。汇总返回分项结果和详情入口，用户追问具体过程时再读取相应分项。
    未改参数可称本次计算（按已有参数复算）；改价称情景计算。calculation_summary给出本次实际计算与沿用项目。
    先展示结果和关键算式，再说明数据依据；计算不等于业务审定、原始来源质量或方法合规的自动证明。
    合计中保留直接引用部分；全GEP含未独立复算的供给/文化时不得称作完整独立复算。
    统计补充版本的SUPPLY仅将四项已公布行业产值求和，返回statistical_aggregation；这是统计核对，不是四项GEP独立核算。统计原值不接受参数覆盖。
    若需只算森林，不能用五类合计冒充，应读出森林参数并调用calculate单独计算。"""
    try:
        return _catalog().recalculate(result_id, overrides)
    except (KeyError, ValueError) as exc:
        return _catalog_error(exc)


@mcp.tool()
def compare_results(left_id: str, right_id: str) -> dict:
    """比较两条已存在成果，先检查指标、地区、边界、单位、方法及价格口径，再返回差值和增幅。
    left_id是基期，right_id是比较期；差值=right-left，变化率以left为分母。问2025比2024时，left填2024、right填2025。
    缺历史成果不得编造；不可比时明确reasons并解释，不能只看两个数字就说生态改善。
    两个碳价年度观测只支持价格对比；两种方法或不同版本差异不等于年度变化。
    相同id或零基数按工具返回处理，不额外心算比例。"""
    try:
        return _catalog().compare(left_id, right_id)
    except (KeyError, ValueError) as exc:
        return _catalog_error(exc)


@mcp.tool()
def prepare_report(result_ids: list[str] | None = None, title: str = "生态价值简报", format: str = "docx") -> dict:
    """用户明确要求生成或导出报告时，准备真实成果和当前会话分析，交由工作台生成可下载文档。
    估值简报先沿用会话已完成计算；没有计算且指标可算时先recalculate_result。明确只要原资料摘录则不重算。
    result_ids填写query_results/get_result给出的成果编号；仅整理当前会话分析时可留空。
    用户要简洁的全区GEP简报时，默认只选择GEP及三大类合计四项，不把全部分项重复附上；用户指定指标或要求详细过程时按实际要求展开。
    最多40个编号，title最多120字，format只能docx或html。不读取其他用户的分析，不改动共享成果。
    本工具只确认导出请求；下载文件和真实URL由工作台在回答完成后提供，不能编造链接或提前声称文件已生成。
    用户仅询问报告内容、来源或可信度时，不调用此工具。"""
    try:
        ids = result_ids or []
        if not isinstance(ids, list) or len(ids) > 40 or any(not isinstance(rid, str) or not rid for rid in ids):
            raise ValueError("成果编号须为列表，最多选择40项，并使用查询返回的真实编号。")
        if format not in {"docx", "html"}:
            raise ValueError("报告格式仅支持docx或html。")
        title = title.strip()
        if not title or len(title) > 120:
            raise ValueError("报告标题须为1至120个字符。")
        ids = list(dict.fromkeys(ids))
        catalog = _catalog()
        for rid in ids:
            catalog.get_result(rid)
    except (KeyError, ValueError) as exc:
        return _catalog_error(exc)
    return {"kind": "report_request", "result_ids": ids, "title": title, "format": format,
            "include_conversation": True,
            "notice": "资料已准备，回答完成后由工作台生成可下载文档；此时尚无下载URL。"}


@mcp.tool()
def list_subjects() -> list[dict]:
    """列出全部 GEP 科目：科目码、名称、大类、需求说明书科目码、在两部标准中的章节、已录入的方法。"""
    return svc.list_subjects()


@mcp.tool()
def get_subject_method(code: str, region: str = "", method_id: str = "") -> dict:
    """“是什么/怎么算”：返回科目定义、适用生态系统、口径说明，以及每种方法的公式（含公式编号）、
    默认返回简明方法目录；给 method_id 只展开该方法的公式及参数，避免一次读取全部长文。
    选可取得数据的方法，不等于必须使用默认方法。具体参数键用 plan_subject 获取。"""
    result = svc.method(code, region or None)
    if "error" in result:
        return result
    if method_id:
        methods = [m for m in result["methods"] if m["id"] == method_id]
        if not methods:
            return {"error": "E_METHOD", "message": "方法不存在，请从方法目录选择"}
        return {**result, "methods": methods}
    methods = []
    for m in result["methods"]:
        summary = {k: v for k, v in m.items() if k in {
            "id", "name", "standard", "default_here", "priority_note", "formulas", "index_sets"}}
        required = {item[0] for item in svc.kb.methods[code][m["id"]].keys().values()}
        summary["reference_inputs"] = [
            {"parameter": name, "name": p["name"], "unit": p["unit"], "refs": p["refs"]}
            for name, p in m["params"].items() if name in required and p.get("refs")]
        summary["measurement_inputs"] = [
            p["name"] for name, p in m["params"].items() if name in required
            and p.get("category") in {"vegetation", "hydromet", "soil"} and not p.get("refs")]
        methods.append(summary)
    return {**result, "methods": methods}


@mcp.tool()
def get_reference_table(table_id: str, filter_text: str = "") -> dict:
    """读取标准附录参考值表（如 GB_C22 水面蒸发折算系数）。filter_text 可按省份、生态类型等过滤行。
    表中数值只是数据缺乏时的参考，用作查证证据时 snippet 仍须从 search_standard 的原文中摘取。"""
    return svc.table(table_id, filter_text)


@mcp.tool()
def plan_subject(code: str, region: str, year: int, method_id: str = "") -> dict:
    """生成取数计划：列出该科目在 region/year 下（默认方法或指定 method_id）需要的全部参数键 param_key、
    当前状态、允许通道、参考值和推算说明。提交证据时必须使用这里返回的 param_key。"""
    return svc.plan(code, region, year, method_id or None)


@mcp.tool()
def search_standard(query: str) -> list[dict]:
    """在本地标准原文（GB/T 46869-2025、DB11/T 2059-2022）中检索关键词，返回上下文与快照路径。
    命中的原文可直接作为查证证据的 snippet，snapshot 填返回的路径。"""
    return svc.search_standard(query)


@mcp.tool()
def snapshot_url(url: str) -> dict:
    """抓取网页或 PDF 并保存为本地快照，返回快照路径与正文预览。
    用于把公报、年鉴、价格文件等来源固化下来；提交查证证据时 snapshot 必须是此工具或 search_standard 返回的路径。"""
    try:
        return svc.snapshot_url(url)
    except Exception as e:  # network errors are data for the agent
        return {"error": "E_FETCH", "message": f"{type(e).__name__}: {e}"}


@mcp.tool()
def read_snapshot(snapshot: str, query: str = "", offset: int = 0, limit: int = 6000) -> dict:
    """精确读取 snapshot_url/search_standard 返回的本地快照或标准原文，可按 query 定位或 offset 分页。
    查表头、指标、地区列和长网页时使用；返回 text 可逐字用于证据 snippet。
    不要把本地路径传给 web_fetch，也无需反复下载同一网页。"""
    return svc.read_snapshot(snapshot, query, offset, limit)


@mcp.tool()
def calculate(inputs: dict, steps: list[dict], purpose: str, scope: str,
              supersedes_calculation_id: str = "", correction_reason: str = "") -> dict:
    """辅助数值计算：单位换算、按面积汇总、加权、情景比较，以及依据公开资料的探索性估算。
    必填参数是四个同级字段：inputs对象、steps数组、purpose字符串、scope字符串。inputs只放具名数值输入，
    不要把inputs或steps序列化成JSON字符串，也不要把purpose/scope/steps混入inputs。
    inputs 例 {"area":{"label":"林地面积","value":12,"unit":"平方公里","origin":"user","basis":"用户提供12平方公里"}}。
    origin: source(须写真实来源及年份)、user、assumption(须说明理由与不确定性)。
    steps 例 [{"name":"hectares","label":"换算面积","expression":"area*100","unit":"公顷"}]；可引用前面步骤。
    每个输入和步骤都应填写简短中文 label，单位尽量用普通中文；旧调用缺 label 仍可计算。
    输出 steps 保留内部名称、原表达式、数字代入 substituted 和每步结果；trace_text 用中文说明。
    默认正文只给结果、范围与一条从原始输入代入的式子；逐步记录已由界面展示。展示数值取近似时用≈，不要把舍入中间数写进精确等式。
    用户明确要求逐步解释时再展开中文过程，不抄内部变量名或整段trace_text。result是最后一步，须按其label说明，未必是总额。
    支持+-*/、**、sqrt/log/exp/abs/min/max/sum。非执行Python。必须给 purpose 和地区/年份/对象 scope。
    保存可追溯记录，永不写入正式证据。输出是未审核的辅助估算，不代表完整GEP。
    已有标准方法优先 compute_subject/what_if；不得用此工具绕开口径错误或把未知数据补0。
    成功返回calculation_id。仅纠正本轮自己刚才的计算错误时，将前次返回ID填入supersedes_calculation_id，
    同时填写correction_reason（1至500字）；ID须为32位小写十六进制。两字段必须成对提供。
    用户改变假设、价格或比较情景属于独立计算，不作废旧结果。更正声明须经会话关联验证，工具不确认原记录已作废。"""
    if (not isinstance(supersedes_calculation_id, str) or not isinstance(correction_reason, str)
            or len(correction_reason) > 500
            or any(ord(char) < 32 or ord(char) == 127 for char in correction_reason)):
        return {"error": "E_CALCULATE_CORRECTION", "message": "更正编号和原因须为字符串，原因限1至500字且不含控制字符。", "formal": False}
    reason = correction_reason.strip()
    if bool(supersedes_calculation_id) != bool(reason) or (supersedes_calculation_id and
            re.fullmatch(r"[0-9a-f]{32}", supersedes_calculation_id) is None) or (correction_reason and not reason):
        return {"error": "E_CALCULATE_CORRECTION", "message": "更正须同时提供前次返回的32位小写十六进制calculation_id和非空原因。", "formal": False}
    result = svc.calculate(inputs, steps, purpose, scope)
    if "error" in result:
        return result
    result = {**result, "calculation_id": uuid4().hex}
    if supersedes_calculation_id:
        result.update(supersedes_calculation_id=supersedes_calculation_id, correction_reason=reason,
                      review_status="unresolved_correction")
    return result


@mcp.tool()
def get_xuannv_parameters(region: str, year: int, class_code: str = "") -> dict:
    """读取玄女海淀已发布遥感分类成果，逐文件校验并用分类栅格复算水平面积；只供试算，不写正式参数。
    class_code 可选F森林/U城市绿地/O园地草地/C耕地/W湿地水域/B建设裸地，留空查看全部。
    返回真实观测时段、水平与坡度改正面积、分类质量、原始文件指纹和读取记录。
    影像跨2025-12至2026-05，不是用户指定年份的实测值；用于任何年度均须明确时段近似假设。
    使用 horizontal_area_hm2；F可作森林面积，U只作城市绿地，其他混合类别需拆分，不补灌丛为0。
    calculation_input可原样传给calculate，保留来源和记录号；还需查找参考速率、价格等其余输入。
    C/LS均值和占位土壤保持量不能充作标准核算输入。本工具读取已有反演成果，不重跑模型，不支持指定地块。"""
    return svc.xuannv_parameters(region, year, class_code)


@mcp.tool()
def analyze_xuannv(region: str, year: int, operation: str = "area", geometry: dict | list[float] | None = None,
                   class_code: str = "", points: list[list[float]] | None = None,
                   months: list[str] | None = None, soil_inputs: dict | None = None,
                   class_codes: list[str] | None = None, top_k: int = 10, post_processed: bool = False) -> dict:
    """玄女完整资产分析，返回地图、真实时段、参数来源和可追溯记录；始终是未审核候选。
    operation=area：按区域统计六类水平面积与FVC/C/LS；geometry留空为海淀，或WGS84
    [西经度,南纬度,东经度,北纬度]、GeoJSON Polygon/MultiPolygon。不得自行编造地名边界。
    predict：真正运行588维随机森林；指定范围最多262144像元。全区或post_processed=true
    读取已实际重跑的全区模型及后处理成果，明确它不是新影像采集。影像时段2025-12至2026-05。
    similarity：points为1至16个WGS84[经度,纬度]参考点；months可选202512至202605；
    找相似地块，余弦相似度不是分类准确率或正式证据准入指标。
    soil：逐像元计算，不使用类别均值。soil_inputs必须有erosivity和erodibility两个对象，
    各含value、unit、origin(source/user/assumption)、basis；单位分别是MJ·mm/(hm²·h·a)、
    t·hm²·h/(hm²·MJ·mm)。没有默认R/K，不额外乘P。class_codes仅选U/F/O/C。
    未知或不适用数据返回明确错误，不用其他地区/年份、混合类别或占位参数补齐。
    计算金额时把areas[].calculation_input原样交给calculate，保留范围、时段和读取记录。"""
    return svc.analyze_xuannv(region, year, operation, geometry=geometry, class_code=class_code,
                              points=points, months=months, soil_inputs=soil_inputs,
                              class_codes=class_codes, top_k=top_k, post_processed=post_processed)


@mcp.tool()
def submit_evidence(code: str, region: str, year: int, param_key: str, value: float | None, unit: str,
                    channel: str, source: str, data_year: int, scope: str, snippet: str = "",
                    snapshot: str = "", value_low: float | None = None, value_high: float | None = None,
                    method: str = "", second_value: float | None = None,
                    refs: list[str] | None = None, analog_region: str = "") -> dict:
    """提交一条候选证据，由系统自动定级并执行 V-01～V-06 校验，返回状态、等级与逐条校验结论。

    channel: lookup（查证）| estimation（评估）。反演请用 invert_parameter（尚未开放）。
    lookup 须给原文 snippet（逐字摘自快照）、snapshot 路径；双源时把第二来源的值填 second_value。
    estimation 须给 value_low/value_high，以及 ≥3 条文献 refs 或 analog_region。
    scope 为来源的适用空间范围，如“海淀”“北京”“华北”“全国”。不要编造来源或片段：校验会在快照中逐字定位。"""
    if denied := _read_only_error():
        return denied
    ev = Evidence(region=region, year=year, param_key=param_key, unit=unit, channel=channel, value=value,
                  value_low=value_low, value_high=value_high, source=source, snippet=snippet,
                  snapshot=snapshot or None, data_year=data_year, scope=scope, method=method,
                  extra={k: v for k, v in {"second_value": second_value, "refs": refs,
                                           "analog_region": analog_region}.items() if v})
    return svc.submit(ev, code, actor="agent")


@mcp.tool()
def set_index_members(code: str, region: str, year: int, index: str, members: list[str],
                      method_id: str = "") -> dict:
    """登记开放下标的明细清单，例如 RS-10 的作物种类、CS-1 的景区、RS-9 的道路类型。
    plan_subject 返回 open_index 时使用。登记后返回新的取数计划，每个明细的参数单独取数。
    明细须来自查证到的统计或名录，不得编造。"""
    if denied := _read_only_error():
        return denied
    return svc.set_index_members(code, region, year, index, members, method_id or None)


@mcp.tool()
def mark_missing(code: str, region: str, year: int, param_key: str, reason: str) -> dict:
    """三条通道均失败时把参数标记为 S8（缺失），写入缺口清单，reason 写明失败原因与补齐建议。"""
    if denied := _read_only_error():
        return denied
    return svc.mark_missing(code, region, year, param_key, reason)


@mcp.tool()
def compute_subject(code: str, region: str, year: int, method_id: str = "") -> dict:
    """按已通过校验（S2/S5 且 V1）的参数计算科目实物量和价值量；有参数未就绪时返回符号表达式和缺失清单，
    绝不以 0 代入。返回 steps 和 trace_text 逐步计算过程（公式编号、代入的数值及等级来源、每步结果），
    回答金额时同时给出关键数字代入；headline 是可用金额及范围。部分结果可先交付，但不得当作完整科目结果。"""
    res = svc.compute(code, region, year, method_id or None)
    if res.get("error"):
        return res
    from gep_core.service import _headline
    res["headline"] = _headline(res)
    if "steps" in res:
        res["trace_text"] = engine.trace_text(res["steps"] or [])
        res.pop("parts", None)  # long symbolic strings; the trace already shows each step
    return res


@mcp.tool()
def what_if(code: str, region: str, year: int, overrides: dict[str, float], method_id: str = "") -> dict:
    """试算：用假设值替换参数，看科目结果如何变化。只读，不写入任何数据，结果标注“试算”，不得当作正式结果。
    overrides 的键用 plan_subject 返回的 param_key，例如 {"RS-3.S[森林]": 16000}。"""
    return svc.what_if(code, region, year, overrides, method_id or None)


@mcp.tool()
def get_graph(region: str, year: int, detailed: bool = False) -> dict:
    """查看已有核算进度。默认只返回科目与状态概况；确需参数关系时 detailed=true。
    数据库为空不表示网上没有资料，应继续主动取数。"""
    graph = svc.graph(region, year)
    if detailed:
        return graph
    return {"region": region, "year": year, "summary": graph.get("summary"),
            "subjects": [{k: n[k] for k in ("id", "name", "method", "done", "result") if k in n}
                         for n in graph.get("nodes", []) if n.get("type") == "subject"]}


@mcp.tool()
def get_audit(region: str, year: int, param_key: str = "", limit: int = 30) -> list[dict]:
    """查询审计日志（只读）。"""
    return svc.audit_log(region, year, param_key or None, limit)


if __name__ == "__main__":
    mcp.run()
