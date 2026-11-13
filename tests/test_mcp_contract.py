"""Check the actual MCP exports in a process with its own database."""
import json
import os
from pathlib import Path
import subprocess
import sys


def test_agent_tools_have_compact_methods_explicit_estimates_and_missing_result_notice(tmp_path):
    script = '''
import asyncio,json
from gep_core.mcp_server import mcp,get_subject_method,get_graph,what_if,calculate,compute_subject
names={t.name for t in asyncio.run(mcp.list_tools())}
assert len(names)==17 and {"calculate","read_snapshot","get_xuannv_parameters","analyze_xuannv"} <= names
brief=get_subject_method("RS-3","海淀")
assert all("params" not in m for m in brief["methods"])
rate=next(m for m in brief["methods"] if m["id"]=="db11_m2")
assert {p["parameter"] for p in rate["reference_inputs"]}=={"ECSR","SCSR"}
detail=get_subject_method("RS-3","海淀","db11_m2")
assert len(detail["methods"])==1 and "ECSR" in detail["methods"][0]["params"]
graph=get_graph("海淀",2024)
assert len(graph["subjects"])==23 and "value_yuan" not in str(graph)
assert len(json.dumps(graph,ensure_ascii=False)) < 5000
trial=what_if("RS-6","海淀",2024,{"RS-6.Cwe":0,"RS-6.Dr":0})
assert trial["result"]["kind"]=="none" and "0也不是有效价值" in trial["notice"]
assert trial["steps"] and trial["trace_text"]
forest=what_if("RS-3","北京市海淀区",2024,
               {"RS-3.S[森林]":80,"RS-3.ECSR[森林]":.758,"RS-3.SCSR[森林]":.448,"RS-3.CCO2":111},"db11_m2")
assert forest["result"]["kind"]=="partial" and forest["result"]["covers"]==["森林"]
assert forest["steps"][-1]["partial"]["substituted"]=="353.76 × 111"
assert forest["steps"][-1]["value"] is None and forest["missing"]
assert forest["method"]=="db11_m2" and forest["region"]=="海淀" and forest["year"]==2024
assert "353.76 × 111 = 39,267.36" in forest["trace_text"]
unfilled=compute_subject("RS-3","海淀",2024,"db11_m2")
assert unfilled["headline"]["kind"]=="none" and unfilled["steps"] and unfilled["trace_text"]
assert "parts" not in unfilled
for code,method in [("RS-3","not-a-method"),("not-a-subject","")]:
    assert compute_subject(code,"海淀",2024,method)["error"]=="ENOT_SUPPORTED"
    assert what_if(code,"海淀",2024,{},method)["error"]=="ENOT_SUPPORTED"
out=calculate({"a":{"value":1200,"unit":"亩","origin":"user","basis":"用户提供"}},
              [{"name":"ha","expression":"a/15","unit":"hm²"}],"面积换算","海淀2024项目")
assert out["result"]["value"]==80 and out["formal"] is False
assert out["steps"][0]["substituted"]=="1200 / 15"
print(json.dumps({"tools":len(names),"result":out["result"]}))
'''
    result = subprocess.run([sys.executable, "-c", script],
                            cwd=Path(__file__).resolve().parents[1],
                            env={**os.environ, "GEP_DATA": str(tmp_path)},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["tools"] == 17
