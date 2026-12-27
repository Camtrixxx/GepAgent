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
    expect(page.locator(".hero")).to_contain_text("1,445.30")
    page.screenshot(path=output / "overview.png")
    page.locator('[data-group="调节服务"]').click()
    expect(page.locator(".indicators tbody")).to_contain_text("总氮")
    expect(page.locator(".indicators tbody")).not_to_contain_text("水资源")
    page.locator("nav [data-page=compare]").click()
    expect(page.locator("#screen")).to_contain_text("1,447.08")
    page.fill("[name=price]", "1.2")
    page.click("#params .solid")
    expect(page.locator("#screen")).not_to_contain_text("1,447.08")
    page.click("#reset")
    expect(page.locator("#screen")).to_contain_text("1,447.08")
    page.screenshot(path=output / "compare.png")
    page.click("#assistant")
    page.fill("#question input[required]", "原水单价改为1.2元，推算结果？")
    page.click("#question button")
    expect(page.locator("#conversation")).to_contain_text("本次原水单价 1.2")
    page.click("#chat [data-close]")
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
        assert "1447.0792" in data and "深汕" in data
    page.click("#add")
    page.fill("input[name=region]", "测试市")
    page.fill("input[name=year]", "2024")
    text = "GEP为100亿元。物质产品10亿元，农林牧渔产品8亿元，水资源2亿元。调节服务40亿元，文化服务50亿元。"
    page.set_input_files(
        "#upload input[type=file]",
        {"name": "测试.txt", "mimeType": "text/plain", "buffer": text.encode()},
    )
    page.click("#upload .wide")
    expect(page.locator("h1")).to_contain_text("测试市")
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
    expect(page.locator("h1")).to_contain_text("测试市")
    page.on("dialog", lambda dialog: dialog.accept())
    page.click("#remove")
    expect(page.locator(".hero")).to_contain_text("1,445.30")
    page.set_viewport_size({"width": 390, "height": 844})
    for name in ["overview", "map", "compare"]:
        page.locator(f"nav [data-page={name}]").click()
        page.wait_for_timeout(150)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(path=output / (name + "-phone.png"))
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
