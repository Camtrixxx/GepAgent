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
assert len(names)==22 and {"calculate","read_snapshot","get_xuannv_parameters","analyze_xuannv",
                          "query_results","get_result","recalculate_result","compare_results","prepare_report"} <= names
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
    assert json.loads(result.stdout)["tools"] == 22


def test_public_mcp_rejects_shared_writes_before_touching_database(tmp_path):
    script = '''
import json
from gep_core.mcp_server import svc, submit_evidence, set_index_members, mark_missing
def counts():
    import sqlite3
    with sqlite3.connect(svc.root / "gep.sqlite") as db:
        return {table: db.execute("select count(*) from " + table).fetchone()[0]
                for table in ("evidence", "param_state", "index_members", "audit")}
before=counts()
responses=[submit_evidence("RS-3","海淀",2025,"RS-3.CCO2",106,"元/tCO2","lookup","来源",2025,"北京"),
           set_index_members("RS-9","海淀",2025,"i",["路段"]),
           mark_missing("RS-3","海淀",2025,"RS-3.CCO2","测试")]
assert all(result["error"]=="E_READ_ONLY" for result in responses)
assert counts()==before
print(json.dumps(before))
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                            env={**os.environ, "GEP_DATA": str(tmp_path), "GEP_AGENT_READ_ONLY": "1"},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_catalog_tools_retrieve_recalculate_compare_and_report_errors(tmp_path):
    script = '''
import json,math
from gep_core.mcp_server import query_results,get_result,recalculate_result,compare_results,prepare_report
rows=query_results("北京市海淀区",2025,"固碳")
assert len(rows["results"])==1
rid=rows["results"][0]["id"]
assert rows["results"][0]["verification"]["business"]=="pending"
original=get_result(rid)
assert original["value"]==6000000 and original["source_refs"][0]["quote"]
assert original["source_refs"][0]["sha256"]
assert query_results("朝阳",2025)["results"]==[]
assert query_results("海淀",2024)["results"]==[]
assert get_result("missing")["error"]=="E_RESULT_NOT_FOUND"
calculated=recalculate_result(rid,{"carbon_price":120})
assert calculated["kind"]=="scenario" and calculated["formal"] is False
assert math.isclose(calculated["result"]["value"],6946567.32,abs_tol=.01)
assert math.isclose(calculated["comparison"]["absolute"],810432.854,abs_tol=.01)
assert get_result(rid)["value"]==6000000
assert recalculate_result(rid,{"carbon_price":-1})["error"]=="E_RESULT_INPUT"
assert recalculate_result(rid,{"new_value":1})["error"]=="E_RESULT_INPUT"
compared=compare_results("beijing-carbon-price-2024:carbon_price","beijing-carbon-price-2025:carbon_price")
assert compared["comparable"] and compared["delta"]["absolute"]==-5
assert math.isclose(compared["delta"]["relative_percent"],-5/111*100)
assert compare_results(rid,rid)["comparable"] is False
assert compare_results(rid,"missing")["error"]=="E_RESULT_NOT_FOUND"
prepared=prepare_report([rid,rid],"  海淀固碳简报  ","html")
assert prepared["kind"]=="report_request" and prepared["result_ids"]==[rid]
assert prepared["title"]=="海淀固碳简报" and prepared["format"]=="html"
assert prepared["include_conversation"] is True and "download_url" not in prepared
assert prepare_report()["result_ids"]==[]
assert prepare_report(["missing"])["error"]=="E_RESULT_NOT_FOUND"
assert prepare_report([rid]*51)["error"]=="E_RESULT_INPUT"
assert prepare_report([rid],format="pdf")["error"]=="E_RESULT_INPUT"
assert prepare_report([rid],title="  ")["error"]=="E_RESULT_INPUT"
assert prepare_report([rid],title="a"*121)["error"]=="E_RESULT_INPUT"
assert get_result(rid)["value"]==6000000
print(json.dumps({"value":calculated["result"]["value"],"difference":compared["delta"]["absolute"]}))
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                            env={**os.environ, "GEP_DATA": str(tmp_path)},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_auxiliary_calculation_ids_and_correction_claims_do_not_forge_validation(tmp_path):
    script = '''
import asyncio,json,re
from uuid import UUID
from gep_core.mcp_server import calculate,svc,mcp
inputs={"total":{"value":20594005966.819767,"unit":"元/年","origin":"user","basis":"用户金额"},
        "population":{"value":311.1,"unit":"万人","origin":"user","basis":"用户人数"}}
bad_steps=[{"name":"per_capita","expression":"total/100000000/(population/10000)","unit":"万元/(人·年)"}]
good_steps=[{"name":"per_capita","expression":"total/(population*10000)/10000","unit":"万元/(人·年)"}]
original=calculate(inputs,bad_steps,"人均核算","假设人口情景")
assert re.fullmatch("[0-9a-f]{32}",original["calculation_id"])
assert UUID(hex=original["calculation_id"]).version==4
assert "review_status" not in original and "supersedes_calculation_id" not in original
corrected=calculate(inputs,good_steps,"人均核算","假设人口情景",original["calculation_id"],"  将万人先换算成人，纠正万元单位错误  ")
assert corrected["calculation_id"]!=original["calculation_id"]
assert corrected["review_status"]=="unresolved_correction"
assert corrected["supersedes_calculation_id"]==original["calculation_id"]
assert corrected["correction_reason"]=="将万人先换算成人，纠正万元单位错误"
assert abs(corrected["result"]["value"]-.661973833713268)<1e-12
assert "superseded_by" not in original
# A formatted unknown ID is only a declaration; the MCP server cannot attest a
# same-session association or modify an old calculation on its own.
unknown=calculate(inputs,good_steps,"人均核算","假设人口情景","0"*32,"未知目标")
assert unknown["review_status"]=="unresolved_correction"
scenario=calculate(inputs,good_steps,"另一情景","独立假设")
assert "supersedes_calculation_id" not in scenario
assert len({original["calculation_id"],corrected["calculation_id"],scenario["calculation_id"]})==3
# The established four-argument service contract stays untouched.
calls=[]
def service(*args):
    calls.append(args)
    return {"result":{"value":1,"unit":"元"},"formal":False}
svc.calculate=service
calculate(inputs,good_steps,"测试","范围","a"*32,"边界"*250)
assert len(calls)==1 and len(calls[0])==4 and calls[0]==(inputs,good_steps,"测试","范围")
invalid=[("a"*32,""),("","原因"),("a"*31,"原因"),("A"*32,"原因"),("../"+"a"*29,"原因"),
         ("a"*32,"x"*501),("a"*32,"   "),("", "   "),("a"*32,"换行\\n原因"),
         (None,"原因"),("a"*32,True),("a"*32,"控制\\x7f字符")]
for old,reason in invalid:
    out=calculate(inputs,good_steps,"测试","范围",old,reason)
    assert out["error"]=="E_CALCULATE_CORRECTION" and "calculation_id" not in out
assert len(calls)==1
svc.calculate=lambda *args:{"error":"E_CALCULATE","message":"除零","formal":False}
failure=calculate(inputs,good_steps,"测试","范围","a"*32,"纠正前次")
assert failure=={"error":"E_CALCULATE","message":"除零","formal":False}
tool=next(t for t in asyncio.run(mcp.list_tools()) if t.name=="calculate")
assert {"supersedes_calculation_id","correction_reason"}<=set(tool.inputSchema["properties"])
assert set(tool.inputSchema["required"])=={"inputs","steps","purpose","scope"}
print(json.dumps({"corrected":corrected["result"]["value"],"invalid":len(invalid)}))
'''
    result = subprocess.run([sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
                            env={**os.environ, "GEP_DATA": str(tmp_path)},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
