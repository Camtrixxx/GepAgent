"""GEP MCP server exposed to nanobot.

Tools only propose evidence; grading, validation, state and audit are decided by
gep_core.service. There is deliberately no tool to set state, grade or unlock.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mcp.server.fastmcp import FastMCP  # noqa: E402

from gep_core import engine  # noqa: E402
from gep_core.service import GepService  # noqa: E402
from gep_core.store import Evidence  # noqa: E402

mcp = FastMCP("gep")
svc = GepService()


@mcp.tool()
def list_subjects() -> list[dict]:
    """列出全部 GEP 科目：科目码、名称、大类、需求说明书科目码、在两部标准中的章节、已录入的方法。"""
    return svc.list_subjects()


@mcp.tool()
def get_subject_method(code: str, region: str = "") -> dict:
    """“是什么/怎么算”：返回科目定义、适用生态系统、口径说明，以及每种方法的公式（含公式编号）、
    参数清单（符号、单位、类别、分列下标、允许通道、参考值、数据来源）。给 region 时标出该地区默认方法。"""
    return svc.method(code, region or None)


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
    return svc.set_index_members(code, region, year, index, members, method_id or None)


@mcp.tool()
def mark_missing(code: str, region: str, year: int, param_key: str, reason: str) -> dict:
    """三条通道均失败时把参数标记为 S8（缺失），写入缺口清单，reason 写明失败原因与补齐建议。"""
    return svc.mark_missing(code, region, year, param_key, reason)


@mcp.tool()
def compute_subject(code: str, region: str, year: int, method_id: str = "") -> dict:
    """按已通过校验（S2/S5 且 V1）的参数计算科目实物量和价值量；有参数未就绪时返回符号表达式和缺失清单，
    绝不以 0 代入。返回的 trace_text 是逐步计算过程（公式编号、代入的数值及等级来源、每步结果），
    回答用户时应原样展示；partial 是已知部分小计，只能说明进展，不得当作科目结果。"""
    res = svc.compute(code, region, year, method_id or None)
    if "steps" in res:
        res["trace_text"] = engine.trace_text(res.pop("steps"))
        res.pop("parts", None)  # long symbolic strings; the trace already shows each step
    return res


@mcp.tool()
def what_if(code: str, region: str, year: int, overrides: dict[str, float], method_id: str = "") -> dict:
    """试算：用假设值替换参数，看科目结果如何变化。只读，不写入任何数据，结果标注“试算”，不得当作正式结果。
    overrides 的键用 plan_subject 返回的 param_key，例如 {"RS-3.S[森林]": 16000}。"""
    res = svc.what_if(code, region, year, overrides, method_id or None)
    res["trace_text"] = engine.trace_text(res.pop("steps") or [])
    return res


@mcp.tool()
def get_graph(region: str, year: int) -> dict:
    """返回任务图：科目与参数节点（状态、校验结论、等级、值）、依赖/复用边与状态汇总。"""
    return svc.graph(region, year)


@mcp.tool()
def get_audit(region: str, year: int, param_key: str = "", limit: int = 30) -> list[dict]:
    """查询审计日志（只读）。"""
    return svc.audit_log(region, year, param_key or None, limit)


if __name__ == "__main__":
    mcp.run()
