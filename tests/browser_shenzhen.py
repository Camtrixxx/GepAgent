"""Run against localhost with the private reference PDF. Uses a fresh browser profile."""

import csv
import io
import os
import sys
from pathlib import Path
from zipfile import ZipFile

from playwright.sync_api import expect, sync_playwright


def exercise(page, url, output):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(url)
    page.set_default_timeout(6500)
    expect(page.locator("#start")).to_be_visible()
    page.screenshot(path=output / "chat.png")
    expect(page.locator("#prompts, #add, #remove, [data-add]")).to_have_count(0)
    page.fill("#question textarea", "预测 2027 年 GEP")
    page.click("#send")
    expect(page.locator("#conversation")).to_contain_text("2027 年基准情景")
    page.fill("#question textarea", "只用前6个月呢？")
    page.press("#question textarea", "Enter")
    expect(page.locator(".answer").last).to_contain_text("2026 年 6 月")
    page.fill("#question textarea", "水价调到1.2元呢？")
    page.click("#send")
    expect(page.locator(".answer").last).to_contain_text("水价 1.2")
    page.screenshot(path=output / "followup.png")
    page.locator("[data-revisit]").last.click()
    expect(page.locator("[name=cutoff]")).to_have_value("6")
    page.click("#fill-gap")
    expect(page.locator("#editor [name=indicator]")).to_have_value("旅游休闲服务")
    expect(page.locator("#editor [name=month]")).to_have_value("1-6")
    page.keyboard.press("Escape")
    page.click("#settings-f")
    expect(page.locator("[name=price]")).to_have_value("1.2")
    expect(page.locator("#project-map")).to_have_count(0)
    page.click("#reset-plan")
    expect(page.locator("[name=cutoff]")).to_have_value("12")
    page.screenshot(path=output / "prediction.png")
    expect(page.locator(".primary-estimate")).to_contain_text("1,447.33")
    expect(page.locator(".timeline")).to_contain_text("2021")
    page.locator("#quick button").first.click()
    expect(page.locator("#advice")).to_contain_text("旅游休闲服务")
    page.fill("#advisor textarea", "如果水价调到1.2元呢？")
    page.click("#advisor button")
    expect(page.locator("#apply-trial")).to_be_visible()
    expect(page.locator(".primary-estimate")).to_contain_text("1,447.33")
    page.click("#apply-trial")
    expect(page.locator(".primary-estimate")).not_to_contain_text("1,447.33")
    page.click("#revert")
    expect(page.locator(".primary-estimate")).to_contain_text("1,447.33")
    page.locator(".what-if > div").filter(has_text="旅游延续").locator("button").click()
    expect(page.locator(".primary-estimate")).to_contain_text("1,489.34")
    page.click("#revert")
    expect(page.locator(".primary-estimate")).to_contain_text("1,447.33")
    page.click("#project-map")
    expect(page.locator(".float")).to_contain_text("预测服务价值")
    page.click('[data-layer="1"]')
    with page.expect_download() as download:
        page.click("#savegrid")
    csv_data = list(
        csv.reader(download.value.path().read_text(encoding="utf-8-sig").splitlines())
    )
    assert abs(sum(float(r[2]) for r in csv_data[1:]) / 1e8 - 17.3978) < 1e-5
    page.click("nav [data-page=prediction]")
    page.click("#observations")
    expect(page.locator("[name=previous]")).to_have_value("549.83")
    page.select_option("[name=indicator]", "水资源")
    expect(page.locator("[name=previous]")).to_have_value("17896.84")
    page.select_option("[name=month]", "1-6")
    expect(page.locator("[name=previous]")).to_have_value("")
    page.fill("[name=previous]", "1000")
    page.fill("[name=current]", "1100")
    page.fill("[name=source]", "测试台账")
    page.click("#obsform .wide")
    expect(page.locator(".inputs")).to_contain_text("本次采用 1 条")
    with page.expect_download() as d:
        page.click("#download-f")
    with ZipFile(d.value.path()) as doc:
        content = doc.read("word/document.xml").decode()
        assert "2027" in content and "测试台账" in content and "A.67" in content
    page.click("#observations")
    with page.expect_download() as d:
        page.click("#editor a[href$=template]")
    rows = list(csv.reader(d.value.path().read_text(encoding="utf-8-sig").splitlines()))
    rows[2][4:6] = ["17896.84", "20000"]
    rows[2][-1] = "全年测试"
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    page.set_input_files(
        "#obsfile",
        {"name": "obs.csv", "mimeType": "text/csv", "buffer": buf.getvalue().encode()},
    )
    expect(page.locator("#editor [name=source]")).to_have_value("全年测试")
    page.click("#obsform .wide")
    expect(page.locator(".breakdown tbody tr").nth(1)).to_contain_text("2.12")
    page.click("#new")
    expect(page.locator("#conversation")).to_be_empty()
    page.reload()
    page.click("[data-thread]")
    expect(page.locator(".answer")).to_have_count(3)
    page.click("#new")
    page.click("nav [data-page=overview]")
    expect(page.locator(".hero")).to_contain_text("1,445.30")
    expect(page.locator("#screen")).not_to_contain_text("SHA-256")
    expect(page.locator("#screen")).not_to_contain_text("口径与复核")
    expect(page.locator(".indicators tbody").first.locator("tr")).to_have_count(3)
    page.screenshot(path=output / "overview.png")
    page.locator('[data-group="调节服务"]').click()
    page.click(".indicators summary")
    expect(page.locator(".indicators tbody").last).to_contain_text("总氮")
    expect(page.locator(".indicators tbody").last).not_to_contain_text("水资源")
    page.locator("nav [data-page=compare]").click()
    expect(page.locator("#screen")).to_contain_text("1,447.08")
    page.click(".recalc summary")
    page.fill("#params [name=price]", "1.2")
    page.click("#params .solid")
    expect(page.locator("#screen")).not_to_contain_text("1,447.08")
    page.click("#reset")
    expect(page.locator("#screen")).to_contain_text("1,447.08")
    page.screenshot(path=output / "compare.png")
    page.click("#assistant")
    page.fill("#question textarea", "原水单价改为1.2元，推算结果？")
    page.click("#send")
    expect(page.locator("#conversation")).to_contain_text("本次原水单价 1.2")

    page.click("nav [data-page=map]")
    page.screenshot(path=output / "distribution.png")
    page.click('[data-layer="2"]')
    expect(page.locator(".keys")).not_to_contain_text("农林牧渔")
    expect(page.locator(".float")).to_contain_text("661.12")
    page.click('[data-zoom="1.5"]')
    with page.expect_download() as d:
        page.click("#savegrid")
    values = list(
        csv.reader(d.value.path().read_text(encoding="utf-8-sig").splitlines())
    )
    assert (
        len(values[0]) == 3
        and abs(sum(float(r[2]) for r in values[1:]) / 1e8 - 2.2902) < 0.00005
    )
    with page.expect_download() as d:
        page.click("#export")
    with ZipFile(d.value.path()) as doc:
        data = doc.read("word/document.xml").decode()
        assert "SHA-256" not in data and "口径与复核" not in data
        assert "1447.0792" in data and "深汕" in data
    expect(page.locator("#add")).to_have_count(0)
    page.click("nav [data-page=overview]")
    page.click("#screen #add")
    page.fill("input[name=region]", "测试市")
    page.fill("input[name=year]", "2024")
    text = "GEP为100亿元。物质产品10亿元，农林牧渔产品8亿元，水资源2亿元。调节服务40亿元，文化服务50亿元。"
    page.set_input_files(
        "#upload input[type=file]",
        {"name": "测试.txt", "mimeType": "text/plain", "buffer": text.encode()},
    )
    page.click("#upload .wide")
    expect(page.locator("#screen h1")).to_contain_text("测试市")
    page.click("nav [data-page=compare]")
    expect(page.locator("#screen")).to_contain_text("没有匹配")
    with page.expect_download() as d:
        page.click("a[href$=template]")
    rows = list(csv.reader(d.value.path().read_text(encoding="utf-8-sig").splitlines()))
    for i in (1, 2):
        rows[i][4:] = [
            "单元" + str(i),
            "115",
            "24",
            "200000000",
            "吨" if i == 1 else "立方米",
            "1",
            "测试用",
        ]
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    page.set_input_files(
        "#file",
        {
            "name": "input.csv",
            "mimeType": "text/csv",
            "buffer": buf.getvalue().encode(),
        },
    )
    expect(page.locator(".big")).to_contain_text("94.00")
    page.reload()
    expect(page.locator("#scope")).to_contain_text("测试市")
    page.on("dialog", lambda dialog: dialog.accept())
    expect(page.locator("#remove")).to_have_count(0)
    page.click("nav [data-page=overview]")
    page.click("#remove")
    expect(page.locator("#screen h1")).to_contain_text("深圳市")
    expect(page.locator(".hero")).to_contain_text("1,445.30")
    page.click("#new")
    count = page.locator("#library option").count()
    with page.expect_file_chooser() as chooser:
        page.click("#attach")
    chooser.value.set_files(
        [
            {
                "name": "会议纪要.md",
                "mimeType": "text/markdown",
                "buffer": "会议地点为深圳湾。".encode(),
            },
            {
                "name": "数量.csv",
                "mimeType": "text/csv",
                "buffer": "名称,数量\n样本,42".encode(),
            },
        ]
    )
    expect(page.locator("#upload")).not_to_be_visible()
    expect(page.locator(".file-chip")).to_have_count(2)
    page.fill("#question textarea", "会议地点在哪里？")
    page.click("#send")
    expect(page.locator(".answer").last).to_contain_text("深圳湾")
    expect(page.locator("[data-revisit]")).to_have_count(0)
    page.fill("#question textarea", "样本数量呢？")
    page.press("#question textarea", "Enter")
    expect(page.locator(".answer")).to_have_count(2)
    expect(page.locator(".answer").last).to_contain_text("42")
    expect(page.locator("#library option")).to_have_count(count)
    page.locator("[data-unlink]").first.click()
    expect(page.locator(".file-chip")).to_have_count(1)
    page.locator("[data-unlink]").first.click()
    expect(page.locator("#attachments")).not_to_be_visible()
    page.fill("#question textarea", "三类价值构成")
    with page.expect_request("**/reference/ask") as req:
        page.click("#send")
    assert req.value.post_data_json["history"] == []
    expect(page.locator(".answer").last).to_contain_text("1445.30")
    page.set_input_files(
        "#chat-files",
        {"name": "不应保留.txt", "mimeType": "text/plain", "buffer": b"hello"},
    )
    page.click("#new")
    expect(page.locator("#file-chips")).to_be_empty()
    page.set_viewport_size({"width": 390, "height": 844})
    for name in ["chat", "overview", "map", "compare", "prediction"]:
        page.click("#menu")
        page.locator(f"nav [data-page={name}]").click()
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=output / (name + "-phone.png"))
    page.goto(url.rstrip("/") + "/?view=prediction")
    expect(page.locator(".primary-estimate")).to_be_visible()
    page.click("#fill-gap")
    expect(page.locator("#records .record")).to_have_count(2)
    expect(page.locator(".record [name=indicator]").last).to_have_value("旅游休闲服务")
    page.keyboard.press("Escape")
    page.fill("#advisor textarea", "如果水价改为1.6呢")
    page.press("#advisor textarea", "Enter")
    expect(page.locator("#apply-trial")).to_be_visible()
    page.click("#ask-f")
    expect(page.locator(".answer").last).to_contain_text("2027 年比 2026")
    assert not errors, errors


if __name__ == "__main__":
    output = Path("logs/shenzhen-browser")
    output.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.getenv("CHROME"))
        exercise(
            browser.new_page(viewport={"width": 1400, "height": 960}),
            sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8781",
            output,
        )
        browser.close()
    print("Shenzhen browser checks passed")
