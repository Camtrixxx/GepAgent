"""Local, source-bound answers for common work requests in the chat window."""

import re
from decimal import Decimal as D

from .reports import FARM, GROUPS, TOTAL, WATER

DRAFT = r"简报|汇报|发言|给领导|一段话|[一二三两123]句话?|摘要|概括|总结|简述|压缩|精简|写一段"
DISTRICT = r"各区|分区|哪个区|哪些区|的区|行政区|区级|区排名|排名|排第|前[一二三四五六七八九十\d]|倒数"
FOLLOW = r"呢|其中|继续|上面|刚才|它们|这个|这些|改成|再看|换成|^那|做成|列成|同比|排第"
NUMBER = "一二三四五六七八九十"


def table(headers, data):
    def line(row):
        return (
            "| "
            + " | ".join(str(x).replace("|", r"\|").replace("\n", " ") for x in row)
            + " |"
        )

    return "\n".join([line(headers), line(["---"] * len(headers)), *map(line, data)])


def rate(v):
    return f"{v}%" if v not in ("", None) else "—"


def growth(v):
    if v in (None, ""):
        return ""
    if D(v) == 0:
        return "，与上年持平"
    return f"，同比{'增长' if D(v) > 0 else '下降'} {abs(D(v))}%"


def cap(q):
    if m := re.search(r"(\d{1,4})\s*字", q):
        return int(m[1])
    return 100 if re.search("简短|精简|压缩|一句话|简述", q) else 0


def short_forecast(f, q):
    limit = cap(q)
    value = f"{D(f['central']):.2f}"
    text = (
        f"按截至2026年{f['plan']['cutoff']}月的资料测算，深圳市2027年GEP预计为{value}亿元，较2026年估计值{f['movement']}。"
        + "结果不含深汕特别合作区，仅供内部研究。"
    )
    if "一句" in q:
        return text.split("。")[0] + "，仅供研究。"
    if not limit or len(text) <= limit:
        return text
    return f"深圳市2027年GEP试算值为{value}亿元（不含深汕特别合作区）。"


def areas_in(q, districts):
    return [a for a in districts if a["name"] in q or a["name"].removesuffix("区") in q]


def district_reply(report, q, last):
    areas = report["districts"]
    picked = areas_in(q, areas)
    prior = areas_in(last, areas)
    comparison = re.search(r"对比|相比|比较|比呢|差多少|高多少|相差|跟|和.+比", q)
    if comparison and len(picked) == 1 and len(prior) == 1 and prior[0] not in picked:
        picked = prior + picked
    if (
        not picked
        and re.search(FOLLOW, q)
        and not re.search("各区|分区|哪个区|哪些区", q)
    ):
        picked = prior
    if not picked and not re.search(DISTRICT, q):
        return None
    if not areas:
        return "这份报告未提取到各区数据，暂时无法进行区级比较。"

    metric = q if re.search(r"物质|调节|文化|GEP|总值", q, re.IGNORECASE) else last
    index = next((i for i, k in enumerate(("物质", "调节", "文化")) if k in metric), 3)
    title = (*GROUPS, TOTAL)[index]
    by_growth = bool(
        re.search("增幅|增长最快|增速|同比排名|降幅|下滑|下降最多|跌幅|增长最多", q)
    )
    rising = bool(re.search("增长|上升|增加|正增长", q))
    falling = bool(re.search("下降|降幅|下滑|跌幅|负增长|减少", q))
    reverse = not (falling or re.search("最低|最少|倒数|从低到高", q))
    key = "growth" if by_growth else "values"
    ranked = sorted(
        (a for a in areas if not a["excluded"] and a[key][index] is not None),
        key=lambda a: D(a[key][index]),
        reverse=reverse,
    )
    if not ranked:
        return "报告缺少该项的可比数据。"
    chosen = [a for a in ranked if a in picked] if picked else ranked
    if not picked and (falling or rising):
        chosen = [
            a
            for a in chosen
            if a["growth"][index] is not None
            and (
                (D(a["growth"][index]) < 0) if falling else (D(a["growth"][index]) > 0)
            )
        ]
    if m := re.search(r"(?:前|倒数)\s*([一二三四五六七八九十]|\d+)", q):
        count = int(m[1]) if m[1].isdigit() else NUMBER.index(m[1]) + 1
        chosen = chosen[:count]
    elif not picked and re.search("最大|最高|最低|最快|最少|最多|第一名|哪个区", q):
        chosen = chosen[:1]
    if picked:
        chosen += [a for a in picked if a["excluded"]]
    if not chosen:
        return "纳入排名的地区中没有符合该条件的记录。"

    def rank(a):
        if a["excluded"]:
            return "单列"
        return ranked.index(a) + 1

    def amount(a):
        return a["values"][index]

    lead = chosen[0]
    year = report["year"]
    dimension = "同比增速" if by_growth else "总量"
    if len(chosen) == 1:
        place = (
            "单列，不计入全市合计和排名"
            if lead["excluded"]
            else (
                f"按{dimension}{'从高到低' if reverse else '从低到高'}排第 {rank(lead)} 位"
            )
        )
        text = f"{year} 年，**{lead['name']}** {title} 为 **{amount(lead)} 亿元**{growth(lead['growth'][index])}，{place}。"
    elif len(picked) == 2 and len(chosen) == 2:
        first, second = picked
        delta = D(amount(first)) - D(amount(second))
        gap = (
            f"{'高' if delta > 0 else '低'} **{abs(delta):.2f} 亿元**"
            if delta
            else "持平"
        )
        text = f"{year} 年，{first['name']} {title} 比{second['name']}{gap}。"
        if first["growth"][index] and second["growth"][index]:
            change = D(first["growth"][index]) - D(second["growth"][index])
            if change:
                text += f"{first['name']}同比增速{'高' if change > 0 else '低'} {abs(change):.2f} 个百分点。"
    else:
        text = f"{year} 年 {title} 按{dimension}{'从高到低' if reverse else '从低到高'}排列，共列出 **{len(chosen)} 个地区**。"
    if len(chosen) == 1 and by_growth and not picked:
        label = "降幅最大" if falling else ("增幅最大" if reverse else "增速最低")
        text = f"{year} 年 {title} {label}的地区是**{lead['name']}**{growth(lead['growth'][index])}，总额为 {amount(lead)} 亿元。"
    if len(chosen) > 1 or "表" in q:
        text += "\n\n" + table(
            ["排名" if reverse else "升序", "地区", title + "（亿元）", "同比"],
            [[rank(a), a["name"], amount(a), rate(a["growth"][index])] for a in chosen],
        )
    return (
        text
        + f"\n\n> {report['region']} {year} 年{report['edition']} · {lead['source']} · 单列地区不参与排名"
    )


def report_reply(report, q, last, fallback, *, online=False):
    q = q.replace("文化服务", "文化旅游服务").replace("供给产品", "物质产品")
    year = report["year"]
    region = report["region"]
    rows = report["rows"]
    total = next((r for r in rows if r["name"] == TOTAL and r["value"]), None)
    years = [int(v) for v in re.findall(r"(20\d\d)\s*年", q)]
    other = any(y != year for y in years)
    history = report.get("history", [])
    if not years and re.fullmatch(
        r"(?:那|和)?(?:同比|增幅|增长率|增长了多少)(?:呢|多少|是多少)?[?。]*", q
    ):
        years = [int(v) for v in re.findall(r"(20\d\d)\s*年", last)]
        other = len(years) == 1 and years[0] != year
    if other or re.search("历年|历史|五年|趋势|往年", q):
        if (
            re.search(DISTRICT, q)
            or areas_in(q, report["districts"])
            or any(r["name"] in q for r in rows if r["name"] != TOTAL)
        ):
            return "当前历史资料只包含全市 GEP 总值，分区和分项请切换到对应年份的报告。"
        if len(years) == 2 and re.search("至|到|[-–—]", q):
            years = list(range(min(years), max(years) + 1))
        values = [h for h in history if not years or h["year"] in years]
        if not values or any(y not in [v["year"] for v in values] for y in years):
            return "当前报告缺少所问年份的可比数据，请切换到相应年份的报告。"
        if len(values) == 1:
            h = values[0]
            text = f"{region} {h['year']} 年 GEP 为 **{h['value']} 亿元**。"
            if re.search("同比|增长|增幅", q):
                before = next((r for r in history if r["year"] == h["year"] - 1), None)
                if before:
                    change = (D(h["value"]) / D(before["value"]) - 1) * 100
                    text = text[:-1] + growth(f"{change:.2f}") + "（按两年总值计算）。"
                else:
                    text += "缺少上一年可比值，暂不能计算同比。"
        else:
            delta = D(values[-1]["value"]) - D(values[0]["value"])
            text = f"{values[-1]['year']} 年比 {values[0]['year']} 年{'增加' if delta >= 0 else '减少'} **{abs(delta):.2f} 亿元**。\n\n"
            text += table(
                ["年份", "GEP（亿元）"], [[v["year"], v["value"]] for v in values]
            )
        return text + f"\n\n> {year} 年{report['edition']} · {values[0]['source']}"
    if (
        re.search(
            "核算范围|含不含深汕|包含深汕|深汕.*计入|计入深汕|包括深汕|不含深汕|算不算深汕",
            q,
        )
        and not re.search("排名|排第|前[一二三四五六七八九十0-9]", q)
        and (scope := report["extra"].get("核算范围"))
    ):
        return (
            f"{region} {year} 年**{scope[0]}**。\n\n> {report['edition']} · {scope[1]}"
        )
    area = district_reply(report, q, last if not re.search("全市|总值|三类", q) else "")
    if area:
        return area
    if not total:
        return fallback(report, q)
    groups = [r for r in rows if r["name"] in GROUPS and r["value"]]
    specific = [r for r in rows if r["name"] != TOTAL and r["name"] in q and r["value"]]
    if not specific and re.search(FOLLOW, q) and not re.search("三类|总值|全市", q):
        specific = [
            r for r in rows if r["name"] != TOTAL and r["name"] in last and r["value"]
        ]
    source = f"\n\n> {region} {year} 年{report['edition']} · {total['source']}"
    intro = f"{region} {year} 年 GEP 为 **{total['value']} 亿元**{growth(total['growth'])}。"
    if (
        re.search("第几页|出自|数据来源|出处", q)
        and not specific
        and not re.search("面积|单价|人次", q)
    ):
        return (
            f"{region} {year} 年 GEP 总值见{report['edition']}**{total['source']}**。"
        )
    if re.search(DRAFT, q) and not specific and not re.search("表格|列成表", q):
        sentences = [intro.replace("**", "")]
        if len(groups) == 3:
            highest = max(groups, key=lambda r: D(r["value"]))
            sentences.append(
                f"{highest['name']}占比最高，价值 {highest['value']} 亿元"
                + (f"，占 {highest['share']}%" if highest["share"] else "")
                + "。"
            )
        scope = report["extra"].get("核算范围")
        if scope:
            sentences.append(f"本次核算{scope[0]}。")
        limit = cap(q)
        text = "".join(sentences)
        if re.search("一句|1句", q):
            return sentences[0]
        if re.search("两句|二句|2句", q):
            text = "".join(sentences[:2])
        if limit and len(text) > limit:
            return (
                "".join(sentences[:2])
                if len("".join(sentences[:2])) <= limit
                else sentences[0]
            )
        return text
    if re.search(
        "增长最快|增幅最大|降幅最大|占比最高|占比最大|贡献最大|增速最高|最高的是", q
    ):
        category = next((r["name"] for r in specific if r["name"] in GROUPS), None)
        pool = (
            groups
            if not category
            else [
                r
                for r in rows
                if r["group"] == category and r["name"] != category and not r["parent"]
            ]
        )
        field = "value" if re.search("占比|贡献", q) else "growth"
        pool = [r for r in pool if r[field]]
        if pool:
            top = (min if "降幅" in q else max)(pool, key=lambda r: D(r[field]))
            return (
                f"{year} 年{category or '三类价值'}中，**{top['name']}**为 {top['value']} 亿元{growth(top['growth'])}，占全市 GEP 的 {rate(top['share'])}。"
                + source
            )
    if re.search("明细|分项|细项|细分|包括哪些|包含哪些", q) or specific:
        if not specific:
            selected = [r for r in rows if r["name"] != TOTAL and not r["parent"]]
        else:
            selected = specific
            if re.search("明细|分项|细项|细分|包括哪些|包含哪些|构成", q):
                names = {r["name"] for r in specific}
                selected = [
                    r
                    for r in rows
                    if r["name"] in names or r["group"] in names or r["parent"] in names
                ]
        if len(selected) == 1 and not re.search("表格|列成表", q):
            r = selected[0]
            parts = [
                f"{region} {year} 年{r['name']}价值为 **{r['value']} 亿元**{growth(r['growth'])}。"
            ]
            if r["share"]:
                parts.append(f"占全市 GEP 的 {r['share']}%。")
            if r["physical"]:
                parts.append("实物量为 " + r["physical"] + "。")
            if re.search(DRAFT, q):
                return "".join(parts).replace("**", "")
            return "".join(parts) + f"\n\n> {report['edition']} · {r['source']}"
        intro = f"{region} {year} 年分项价值如下，子项已计入所属大类。"
    elif re.search("三类|构成|结构|占比|组成|表格|列成表|解读|分别|分解", q):
        selected = groups
        if not selected:
            return intro + "报告未提供完整的分类金额。" + source
    elif re.search(
        "面积|人次|旅游区|接待量|游憩|单价|复核|依据|核算范围|上年|增量|原文|出处", q
    ):
        return fallback(report, q)
    elif re.search(r"GEP|总值|同比|多少亿|增长|增速|总量", q, re.IGNORECASE):
        return intro + source
    elif online or re.search(
        "你好|您好|帮助|你是谁|怎么用|你能|hello|hi|嗨", q, re.IGNORECASE
    ):
        return fallback(report, q)
    else:
        return "我还没识别出要查询的指标。可以问我“今年 GEP 总值是多少”“各区排名前三是谁”，或让我把报告写成三句话。"
    return (
        intro
        + "\n\n"
        + table(
            ["项目", "价值（亿元）", "同比", "占总值"],
            [
                [
                    ((r["parent"] + " · ") if r["parent"] else "") + r["name"],
                    r["value"] or "—",
                    rate(r["growth"]),
                    rate(r["share"]),
                ]
                for r in selected
            ],
        )
        + source
    )


def estimate_reply(result, q):
    if not result["available"]:
        return result["notice"]
    rows = result["rows"]
    total = rows[-1]
    lead = max(rows[:2], key=lambda r: abs(D(r["delta"])))

    def gap(row):
        amount = D(row["delta"])
        if not amount:
            return "与报告持平"
        return f"比报告{'高' if amount > 0 else '低'} **{abs(amount):.2f} 亿元**"

    text = (
        f"{result['mode']}下，GEP 为 **{D(total['value']):.2f} 亿元**，{gap(total)}。"
    )
    if D(lead["delta"]):
        text += f"差额最大的分项是{lead['name']}，{gap(lead)}。"
    if re.search(DRAFT, q):
        return text.replace("**", "") + "调节和文化服务沿用报告值，结果仅供参考。"
    text += "\n\n" + table(
        ["项目", "报告（亿元）", "推算（亿元）", "差额（亿元）"],
        [
            [r["name"], r["baseline"], f"{D(r['value']):.2f}", f"{D(r['delta']):+.2f}"]
            for r in rows
        ],
    )
    if price := result["metrics"].get("price"):
        text += f"\n\n本次原水单价 {price} 元/立方米。影像反映面积变化，无法直接测量实际产量或供水量。"
    if not price:
        text += f"\n\n清单合计按原精度为 {total['value']} 亿元。"
    return (
        text
        + "\n\n> "
        + result["scope"]
        + " · 调节和文化服务沿用报告值，结果仅供参考。"
    )


def map_layer(q):
    return (
        2
        if "水资源" in q or "供水" in q
        else 1
        if re.search("农林|农业|农产品", q)
        else 0
    )


def map_reply(result, layer):
    if not result["available"]:
        return result["notice"]
    row = result["rows"][layer - 1 if layer else 2]
    label = (FARM, WATER)[layer - 1] if layer else "物质产品"
    return f"{label}推算价值为 **{D(row['value']):.2f} 亿元**。打开地图可查看对应分布，点击色块查看金额。\n\n> {result['mode']} · {len(result['points'])} 个空间记录。调节和文化服务仅显示总额。"


def forecast_reply(f, topic, question, *, panel):
    from .forecast import explain

    if topic == "briefing" and (cap(question) or "一句" in question):
        return short_forecast(f, question)
    # The compact advisor has its own table and separate copyable plain-text replies.
    if panel or topic == "briefing":
        return explain(f, topic)
    value = f"{D(f['central']):.2f}"
    headline = f"2027 年基准情景为 **{value} 亿元**，比 2026 年估计值{f['movement']}。"
    note = f"\n\n> 深圳市 · 不含深汕特别合作区 · 采用截至 2026 年 {f['plan']['cutoff']} 月的资料，仅供研究。"
    if topic == "gaps":
        rows = sorted(f["items"], key=lambda r: D(r["base"]), reverse=True)
        return (
            f"{f['status']}。**{f['priority']}**\n\n"
            + table(
                ["项目", "填报单位", "已填月份", "当前依据"],
                [
                    [
                        r["name"],
                        r["unit"],
                        f"{r['months']} 个月",
                        {
                            "持平": "沿用上年",
                            "历史": "上年增幅",
                            "玄女": "玄女影像",
                            "气象": "气象估计",
                            "观测": "业务填报",
                        }[r["kind"]],
                    ]
                    for r in rows
                ],
            )
            + "\n\n在年度预测中可以按单月、累计或全年填报，已填数据优先使用。"
            + note
        )
    if topic == "alternatives":
        return (
            f"当前基准为 **{value} 亿元**。按影响金额从大到小排列，每次只改变一个条件。\n\n"
            + table(
                ["调整条件", "2027 年（亿元）", "与基准相比"],
                [
                    [a["label"], f"{D(a['value']):.2f}", a["movement"]]
                    for a in f["comparisons"]
                ],
            )
            + note
        )
    if topic == "drivers":
        return (
            headline
            + f["driver"]
            + "\n\n"
            + table(
                ["项目", "2026 估计", "2027 基准", "变化"],
                [
                    [
                        r["name"],
                        f"{D(r['now']):.2f}",
                        f"{D(r['central']):.2f}",
                        r["movement"],
                    ]
                    for r in f["items"]
                ],
            )
            + f"\n\n金额单位为亿元，其他项目合计 {D(f['fixed']):.2f} 亿元，沿用报告值。"
            + f["risk"]
            + note
        )
    if topic == "history" and f["trend"]:
        t = f["trend"]
        return (
            f"五年间年均复合增长 **{t['annual']}%**。单独延续这一增幅，2027 年为 {t['target']} 亿元，当前分项预测为 {value} 亿元。两种结果仅作对照。\n\n"
            + table(
                ["年份", "报告 GEP（亿元）"],
                [[h["year"], h["value"]] for h in t["series"]],
            )
            + f"\n\n历史总值见送审稿{t['series'][0]['source']}。"
            + note
        )
    if topic == "valuation":
        return (
            "**GB/T 46869—2025** 用于分项计价。未来增速和浮动幅度由方案设定。\n\n"
            + table(
                ["项目", "2027 年计价依据", "价值（亿元）"],
                [
                    [r["name"], r["formula"], f"{D(r['central']):.2f}"]
                    for r in f["items"]
                ],
            )
            + note
        )
    return explain(f, topic)
