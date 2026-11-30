"""Build the editable, paginated HTML source for the GEP user guide.

Run: python docs/user_guide/build_guide.py
Then: node docs/user_guide/render_pdf.mjs
The renderer uses the repository's existing Playwright installation.
"""
from collections import OrderedDict
from html import escape
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
PAGES = []


def box(title, body, warm=False):
    return f'<aside class="note {"warm" if warm else ""}"><b>{title}</b><div>{body}</div></aside>'


def prompt(text, label="直接这样问"):
    return f'<div class="prompt"><span>{label}</span><p>{escape(text)}</p></div>'


def bullets(items):
    return '<ul>' + ''.join(f'<li>{x}</li>' for x in items) + '</ul>'


def table(headers, rows):
    return '<table><thead><tr>' + ''.join(f'<th>{x}</th>' for x in headers) + '</tr></thead><tbody>' + ''.join('<tr>' + ''.join(f'<td>{x}</td>' for x in row) + '</tr>' for row in rows) + '</tbody></table>'


def page(title, body, section="开始使用", sub="", cls=""):
    PAGES.append(dict(title=title, body=body, section=section, sub=sub, cls=cls))


def image(name, caption, extra=""):
    return f'<figure class="{extra}"><img src="assets/{name}" alt="{escape(caption)}"><figcaption>{caption}</figcaption></figure>'


def build():
    cases = json.loads((HERE / 'cases.json').read_text())
    if isinstance(cases, dict):
        cases = cases['cases']
    assert len(cases) == 80
    groups = OrderedDict()
    for case in cases:
        groups.setdefault(case['category'], []).append(case)
    assert len(groups) == 10 and all(len(v) == 8 for v in groups.values())
    page('GEP 生态价值助手', '''
      <div class="cover-mark"><svg viewBox="0 0 64 64"><path d="M14 47C7 19 34 13 51 13c0 24-11 40-34 33m0 0 27-25" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round"/></svg></div>
      <div class="cover-kicker">用户使用说明 · 场景案例版</div>
      <h1>GEP 生态价值助手<br><em>使用说明</em></h1>
      <p class="cover-sub">从一句日常问题开始，<br>看懂结果，查清依据，带走一份报告。</p>
      <div class="cover-stats"><div><strong>80</strong><span>组场景例题</span></div><div><strong>80</strong><span>条配套追问</span></div><div><strong>3</strong><span>个完整演练</span></div></div>
      <div class="cover-band">先会用，再问深一点。<br><span>无需掌握公式，也可以开始查询和核对生态价值。</span></div>
      <div class="cover-meta"><b>heyuhang</b><br>2026 年 11 月 30 日 · v1.2<br>面向业务人员、汇报人员与成果查阅者</div>
      ''', section="使用说明", cls="cover")
    page('按需要阅读', 'TOC_PLACEHOLDER', sub='第一次用，先看第 3 页；已有明确任务，可直接翻到例题。')
    page('三分钟，完成第一次查询',
         '<div class="steps"><div><b>1　打开工作台</b><p>使用管理员提供的网址，无需普通用户账号。本项目当前 VS Code 转发地址是 <a href="http://127.0.0.1:18780/">http://127.0.0.1:18780/</a>；它只适用于已建立转发的本机，不能当成公网地址分享。</p></div><div><b>2　确认地区和年份</b><p>点击右上角范围按钮，确认“海淀 · 2025 年”。切换地区或年份会开启新对话；默认范围也会影响没有写地区、年份的提问。</p></div><div><b>3　提问并发送</b><p>在“问一问”的输入框里写一句话，点击向上箭头。首页建议按钮会帮你填好问题，仍需点击发送。</p></div></div>'
         + prompt('海淀的生态价值有多少？先给我一句结论，再告诉我数据来源。')
         + '<h3>回答出来后，做这三件事</h3>' + bullets(['看清“海淀、2025年”和金额单位；不要只记住一个数字。', '展开本轮活动或结果卡片，看看查了什么、是否真正进行了计算。', '接着问“主要由哪几部分组成？”或“帮我整理成一份简洁简报”。'])
         + box('有参数就先算，明确查原值时只查', '普通价值问题会优先执行可用计算，先给结果和关键步骤。想看资料原文的数字，可以明确说“只查原报告值，不重算”。相关追问留在同一对话，换任务时点击“新对话”。'), sub='不必先填写参数表，也不必知道指标编号。')
    page('界面一：从“问一问”开始',
         image('home.png', '图 1　当前工作台首页，截图日期：2026-11-30。')
         + table(['位置', '怎么用'], [('左侧“新对话”', '开始一个独立任务，避免沿用上一任务的假设。'), ('左侧“问一问 / 成果”', '前者发起对话，后者查看已有资料与保存的分析。'), ('右上角地区与年份', '先确认范围；问其他地方时也应在问题中写清。'), ('下方输入框', '输入日常问题并发送；生成时可以点击“停止生成”。'), ('左侧最近对话', '回到当前浏览器保存的会话，继续追问。')])
         + box('生成时能看到什么', '公开过程会显示搜索词、网页链接、阅读资料和计算活动。它展示实际执行记录，不是模型内部思考原文。'), sub='先定位三个地方：范围、输入框、结果入口。')
    page('界面二：“成果”里到底放什么',
         image('results.png', '图 2　海淀 2025 年区域成果；原GEP与官方统计参考分别展示。')
         + '<div class="two"><div class="mini"><h3>区域成果</h3><p>按地区、年份整理的共享资料。先看总值与分类，再点进某一项查看来源和方法。</p></div><div class="mini"><h3>分析记录</h3><p>当前浏览器产生的问答、复算和情景分析。用来找回过程、核对结果、重新下载简报。</p></div></div>'
         + box('供给产品现在能查什么', '点开农业、林业、畜牧或渔业，可看2025年官方统计补充。统计产值与GEP分项分开显示，不覆盖原有14.20亿元；新计算仍保存在分析记录。'), sub='一处查已有资料，一处找自己的分析。')
    page('界面三：点开一项，顺着依据看',
         image('result-method.png', '图 3　固碳详情中的原文、复算与情景入口。120仅为截图填表示例，未点击计算。', 'method-screen')
         + table(['要做什么', '在详情里找什么'], [('查原始依据', '展开数据来源，查看摘录、章节位置；有网页时点“打开原始网页”。'), ('计算当前指标', '“计算这项价值”；GEP总值按钮为“计算可计算部分并汇总”。'), ('看看碳价改变的影响', '展开“改变碳价做情景分析”，填价格，再点“计算情景”。'), ('继续问或带走文件', '“继续追问”会填入问题；计算完成后可“下载本次计算简报”。')])
         + box('没有复算按钮，也可以查询', '四行业统计值可以查；“核对统计合计”只检查公开值之和。独立核算GEP仍需产品量价、投入成本等依据，不能把统计求和当成生态价值重算。'), sub='路径：成果 → 区域成果 → 点击具体指标。')
    page('看懂结果，比记住数字更重要',
         table(['看到的表述', '用普通话理解'], [('已有成果 / 报告引用', '已有资料中的数值，本轮不一定重新计算过。'), ('本次计算 / 组合计算', '已执行计算；组合计算还包含沿用已有值的部分，卡片会注明项数。'), ('情景 / 辅助计算（未审核）', '按你给的条件或说明过的假设试算，不是新的正式成果。'), ('待业务核对', '来源或算术可以查看，但仍需要业务人员确认适用性。'), ('未提供 / 缺少数据', '目前不知道，不能当成零。'), ('已更正 / 更正后', '同一轮分析内成功关联更正后，保留旧过程、使用新结果；仍不等于业务审核。')])
         + '<h3>看计算过程，按这个顺序</h3><div class="flow"><span>用到什么数</span><i>→</i><span>来自哪里</span><i>→</i><span>怎样代入</span><i>→</i><span>算出多少</span></div>'
         + prompt('请用中文解释每一步，把数字、单位和来源放在一起；最后说明还缺什么。', '看不懂时，继续问')
         + '<h3>最常见的单位</h3>' + table(['写法', '含义'], [('元/年、万元/年、亿元/年', '年度价值。1万元 = 10,000元；1亿元 = 10,000万元。'), ('公顷、hm²、亩', '面积单位。1公顷 = 15亩 = 10,000平方米。'), ('吨碳、吨二氧化碳', '不能混用；由碳量换算二氧化碳量要乘44/12。')])
         + box('汇报前，至少核对五件事', '地区、年份、单位、来源、结果状态。生态价值估算也不等于可以直接收到的现金。'), sub='同一个数值，来源和用途可能完全不同。')
    page('演练 1：查成果，做一次简短汇报',
         prompt('海淀2025年的生态价值有多少？主要是哪几部分？我要向领导汇报，请讲简单一点。')
         + '<div class="value-hero"><span>海淀 2025 年 · 组合计算示例</span><strong>约205.94 <small>亿元/年</small></strong><p>10项调节服务实际计算；供给、文化沿用原有GEP资料值，待业务核对。</p></div>'
         + table(['分类', '本次采用金额（约）', '怎样得到'], [('供给产品', '14.20亿元/年', '原GEP资料值；四行业统计另列。'), ('调节服务', '112.94亿元/年', '按已登记参数计算10项服务后汇总。'), ('文化服务', '78.80亿元/年', '沿用原有GEP资料值，未独立重算。')])
         + prompt('把刚才的内容整理成100字以内的汇报摘要，保留地区、年度、来源和待核对说明。', '接着追问')
         + '<h3>你可以怎样检查</h3>' + bullets(['本次未舍入汇总约205.940059668亿元；205.94是简洁显示，不要再把总值加一次。', '统计合计4.52703亿元不能加入GEP。牧业、渔业统计为0，原GEP分项仍缺值。', '林业统计含造林、抚育成本；生态贡献核算仍缺投入等依据。'])
         + box('想要文件，再加一句', '“把这次结果生成一份简洁Word简报，包含总值、三大类、来源和使用限制。”回答完成后点击真实下载链接保存。'), section='跟着做', sub='从宽泛问题出发，不需要自己拼接所有分项。')
    page('演练 2：复算固碳，再改一个价格',
         prompt('报告里的固碳价值怎么来的？按海淀2025年报告参数复算，并把过程讲清楚。')
         + '<p>下面是当前报告复算规则的示范值，覆盖城市绿地、森林、园地与草地、耕地、湿地与水域五类，<b>不只是森林</b>。</p>'
         + '<div class="calc"><p><b>① 按各类型面积和速率分别计算，再相加</b><br>全年固定碳量：15,787.653 吨碳/年。</p><p><b>② 把碳量换成二氧化碳量</b><br>15,787.653 × 44 ÷ 12 = 57,888.061 吨二氧化碳/年。</p><p><b>③ 按每吨二氧化碳 106 元计价</b><br>57,888.061 × 106 = 6,136,134.466 元/年<br>约 <b>613.61 万元/年</b>。</p></div>'
         + prompt('碳价改成120元每吨二氧化碳，其他条件不变；与刚才106元的复算结果相比，多多少？', '在同一对话继续')
         + table(['结果', '数值'], [('120元价格情景', '6,946,567.32元/年，约694.66万元/年。'), ('相对106元复算基准的增加额', '810,432.854元/年，约81.04万元/年。'), ('原报告引用', '600万元/年，保留原值，不被情景覆盖。')])
         + box('注意这里的两个“原值”', '报告写的600万元，与按当前说明复算的613.61万元不同。比较价格变化时使用同方法、未舍入的复算值。来源中的面积口径和速率对应关系仍需业务核对。', True), section='跟着做', sub='原报告、同参数复算、改变价格的情景，分开看。')
    page('演练 3：比较年份，不把不同事混在一起',
         prompt('北京2025年的碳价比2024年下降了多少？请说明来源，别把价格变化当作海淀GEP同比。')
         + '<div class="compare"><div><span>2024 年 · 基期</span><strong>111</strong><small>元/吨二氧化碳</small></div><div class="compare-arrow">→</div><div><span>2025 年 · 比较期</span><strong>106</strong><small>元/吨二氧化碳</small></div></div>'
         + '<div class="calc"><p>价格差额：106 − 111 = <b>−5元/吨二氧化碳</b></p><p>变化比例：(106 − 111) ÷ 111 × 100% ≈ <b>−4.50%</b></p></div>'
         + '<p>这些是已有来源记录中的<b>北京地方碳市场年度线上成交均价</b>，不是全国碳市场价格，也不是今天的实时价格。</p>'
         + prompt('那海淀2025年的GEP比2024年增长了多少？', '再问一个边界问题')
         + box('遇到缺少历史数据，合理结果是什么', '当前成果目录没有完整的海淀2024年GEP。系统应说明无法直接计算同比，列出需要补充的同口径数据；不应把碳价降幅套到GEP总值上。')
         + '<h3>比较前先对齐</h3>' + bullets(['同一地区和指标；不要把北京全市与海淀区直接比较。', '同一种单位、范围和方法；报告值与情景值需明确区分。', '确认哪一年是基期。反向比较，差额符号和百分比会改变。'])
         + '<p class="small">页面操作：范围选“北京 · 2025年” → 成果 → 碳价条目 → 与上一年比较。提问时明确地区和年份，也可直接在对话中完成。</p>', section='跟着做', sub='系统能做比较，也应在不可比时清楚说明。')
    page('用地图数据：先说明“哪一块”',
         '<p><b>入口：</b>成果 → 地图与数据 → 查看海淀地图。也可以点“用这些数据算一算”，检查自动填入的问题，再发送。</p>'
         + prompt('用现有遥感资料看看海淀有多少森林，请给我面积、地图、数据时段和限制。')
         + '<h3>问具体地块，最好提供真实范围</h3>'
         + '<div class="prompt"><span>模板 · 先替换方括号里的内容</span><p>统计这个范围的森林和湿地水域混合类面积：西边界[经度]，南边界[纬度]，东边界[经度]，北边界[纬度]。坐标是WGS84，请说明有效覆盖和分类限制。</p></div>'
         + bullets(['也可在对话里粘贴真实GeoJSON。没有边界时，请同事提供；当前界面没有直接画地块的编辑器。', '只说公园名称，不等于系统已经取得公园边界。可以先让它找资料，并确认是否真的有可用范围。', '先看类别面积，再讨论价值。面积统计不能自动等同于该地块完整GEP。'])
         + table(['当前资料情况', '使用时怎么说'], [('玄女资产覆盖海淀', '超出覆盖范围时，不能套用海淀的影像或参数。'), ('影像时段为2025-12至2026-05', '用于年度解释时要写清时段近似，不能冒充2025全年实测。'), ('“湿地水域混合类”等分类', '按原类别名称表达，不直接说成全部为水面或某一生态类型。'), ('报告和影像面积可能不同', '先核对面积口径、时间和分类，不自动用一套替换另一套。')])
         + box('还可以继续问', '“找3块与这个参考点相似的位置，解释相似的依据。”请提供一个真实参考点的WGS84经纬度。相似度是特征接近程度，不是分类准确率，也不是生态价值高低。'), sub='地图帮助看空间分布，估值还需要适用的方法和参数。')
    page('导出、保存，交给同事',
         '<h3>方式一：在对话里要一份报告</h3>'
         + prompt('把刚才的结果生成一份简洁Word简报，保留地区、年份、来源、计算步骤和待核对事项。')
         + '<p>等回答完成后，点击下方下载链接。仅有一句“已经生成”不代表文件已保存到你的电脑，要检查下载是否成功。</p>'
         + '<h3>方式二：从成果或分析记录导出</h3>'
         + table(['入口', '适合的用途'], [('区域成果顶部“下载 Word 简报”', '导出整套所选区域成果；与对话中的简洁简报有所区别。'), ('具体成果详情的“下载已有成果”', '带走该项已有原值；计算后用“下载本次计算简报”导出新结果。'), ('成果 → 分析记录 → 打开分析', '导出某次复算、情景或问答的Word/HTML，也可下载调用记录。')])
         + box('需要PDF怎么办', '系统直接生成Word和HTML。需要PDF时，先下载Word，再用办公软件“另存为PDF”或“导出PDF”；也可打开HTML后用浏览器打印为PDF。')
         + '<h3>怎样保留自己的记录</h3>' + bullets(['最近对话保存在当前浏览器；服务端分析可在“成果 → 分析记录”查看。', '给同事分享时发送已下载的文件。你的私有分析或下载链接不一定能在对方浏览器打开。', '重要结果及时下载。换浏览器或清除网站Cookie后，当前没有普通账号自助找回功能。', '生成失败时先查看已保存分析；报告专用入口可重新生成简报。'])
         + '<p class="small">后面的80组问题可以直接复制。每条附一条追问和核对重点；结果以当前可用资料及实际调用为准，不保证每个场景都能得到完整金额。</p>', sub='建议保存“报告文件 + 必要的计算或调用记录”。')

    case_starts = []
    global_num = 0
    for group, group_cases in groups.items():
        case_starts.append((group, len(PAGES) + 1))
        for half in range(2):
            cards = []
            for c in group_cases[half * 4: half * 4 + 4]:
                global_num += 1
                cards.append(f'''<article class="case-card" data-case="{global_num}"><div class="case-heading"><span class="case-number">{global_num:02d}</span><h3>{escape(c['title'])}</h3></div><p class="case-question">“{escape(c['question'])}”</p><p><b>接着问</b>　{escape(c['followup'])}</p><p class="case-check"><b>重点看</b>　{escape(c['expected'])}</p><p class="case-limit">{escape(c.get('limit', ''))}</p></article>''')
            page(group, ''.join(cards), section='80组场景例题', sub=f'第 {global_num - 3:02d}–{global_num:02d} 例 · 先问一句，再按需要追问。', cls='case-page')
    page('遇到这些情况，怎么处理',
         table(['你看到的情况', '建议这样处理'], [('页面打不开 / 仍是旧界面', '先确认实际网址或VS Code转发地址。本机18780转到服务器8780。关闭旧预览，从端口面板重新打开；不要为了刷新而清Cookie。'), ('“成果”里没有内容', '核对地区与年份，点击刷新。当前有海淀2025 GEP资料、同年四行业统计及北京2024/2025碳价，其他范围可能没有已登记成果。'), ('网页搜索未完成', '看是超时、没有匹配网页还是服务不可用。可追问“先用已保存资料给出可支持的结果，并说明缺口”。'), ('回复等待较久', '展开活动看进展；复杂搜索和上游繁忙可能较慢。需要时停止生成，缩小问题，或在新对话重试。不要连续重复提交同一大任务。'), ('只给了部分结果或补数清单', '按提示补最关键数据，或明确允许哪些假设；不能让系统用0补未知项。'), ('两次金额不一样', '先比地区、年份、单位、面积、价格与方法，再确认一项是引用还是复算。让系统逐项解释差异。'), ('下载没有弹出 / 文件未保存', '点击保留的下载链接；若生成失败，从同一浏览器的分析记录重新生成简报。检查浏览器下载拦截。'), ('旧分析链接显示找不到', '先回到创建记录的浏览器。别人的链接、丢失Cookie或旧身份记录不能靠复制编号找回。'), ('看到了已更正的旧结果', '看标记与更正原因，使用有效的新结果；旧步骤留下来是为了回查，不是让你把两次结果相加。'), ('想上传报告或改共享数据', '普通对话没有附件上传入口。请维护者通过“核算资料”维护来源与参数；给自己的试算参数可直接写在问题里。')])
         + box('反馈问题时，带上这些信息', '原问题、地区和年份、哪一步异常、页面显示的提示，以及当前浏览器可下载的分析记录。不要只发一个没有单位的数字。'), section='随手查', sub='先确认范围和状态，通常比反复点击更有效。', cls='faq-page')
    page('把这三段存下来，随时开问',
         prompt('请查[地区][年份]的已有GEP成果，先给总值和三大类，再说明来源、口径和待核对事项。用业务人员能听懂的话解释；缺失的数据请直接说明。', '模板 1 · 查成果、做汇报')
         + prompt('请按[报告或数据名称]复核[指标]，逐项写出输入值、单位和来源。把计算过程用中文说明，并区分报告原值、本次复算和差异；无法确认的地方列出来。', '模板 2 · 查方法、核对数字')
         + prompt('沿用刚才的地区、年份和方法，只把[参数]改为[数值与单位]。请给出情景结果、相对基准的差额、计算过程和限制，并生成一份简洁Word简报。', '模板 3 · 改条件、带走报告')
         + '<h3>几个词，一句话记住</h3>'
         + table(['词语', '理解方式'], [('GEP', '生态系统在一定时期提供的产品与服务的价值表达。'), ('实物量 / 价值量', '前者是吨、立方米等“有多少”，后者是元等“估值多少”。'), ('复算 / 情景', '复算按指定参数再算；情景是假设条件改变后再算。'), ('来源指纹', '检查所存内容是否改变的标记；摘录指纹不代表整份文件或整个网页。')])
         + '<div class="endnote"><b>关于本说明书</b><p>作者 heyuhang；编制日期2026-11-30。操作路径依据当前工作台，截图来自同日实际页面。演练与例题数值来自已登记的海淀2025 GEP资料、同年农业统计、北京2024/2025碳价及已有复核记录；不是本次重新开展正式GEP核算。</p><p>本书覆盖指标查询、空间统计、时间对比、数据来源、核算方法、单位解释、限制条件、报告生成，并补充价格情景、数据补齐、记录恢复等用法。软件更新或资料变化后，请以实际界面和来源为准。</p></div>', section='随手查', sub='方括号是需要替换的内容；不要把占位文字原样发送。')

    toc_left = [(PAGES[n-1]['title'], n) for n in range(3, 13)]
    toc_right = [(f'{name} · 8例', start) for name, start in case_starts]
    def toc(items):
        return '<div class="toc-list">' + ''.join(f'<a href="#page-{n}"><span>{escape(t)}</span><b>{n:02d}</b></a>' for t,n in items) + '</div>'
    PAGES[1]['body'] = '<div class="two toc-columns"><div><h3>先把日常操作学会</h3>' + toc(toc_left) + '</div><div><h3>按场景直接找例题</h3>' + toc(toc_right) + '</div></div>' + toc([(PAGES[-2]['title'], len(PAGES)-1),(PAGES[-1]['title'],len(PAGES))]) + box('推荐读法', '第一次使用：第3–7页 → 选一个演练 → 复制一条问题。<br>准备汇报：第8、12页 → 报告类例题。<br>核查结果：第6、7、9、10页 → 来源、方法和单位类例题。') + '<p class="small">阅读PDF时可点击目录跳转。全书以普通用户操作为主，示例中的价格、面积和年份是具体任务条件，不会自动代表实时市场或所有地区。</p>'
    assert len(PAGES)==34
    css = '''
@page { size: A4; margin: 0; }
* { box-sizing: border-box; }
html { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
body { margin: 0; color: #243b32; font: 10.3pt/1.68 "Noto Sans CJK SC", sans-serif; background:#e8ece7; }
.page { width:210mm; height:297mm; padding:15mm 17mm 18mm; background:#fff; margin:0 auto; position:relative; break-after:page; overflow:hidden; }
.page:last-child { break-after:auto; }
.running { display:flex; justify-content:space-between; font-size:8.2pt; color:#718174; border-bottom:1px solid #dce5dc; padding-bottom:3mm; margin-bottom:7mm; }
.running b { font-weight:500; color:#38634e; }
.page-title { font-size:23pt; line-height:1.4; margin:0 0 2mm; letter-spacing:-.4px; }
.sub { color:#738076; margin:0 0 6mm; font-size:10pt; }
.content p { margin:2.5mm 0; }
h3 { font-size:12pt; margin:5mm 0 2.2mm; line-height:1.5; }
a { color:#346b52; text-decoration:none; }
ul { margin:2mm 0 4mm; padding-left:5mm; }
li { margin:1.5mm 0; }
table { border-collapse:collapse; width:100%; font-size:9.8pt; margin:3mm 0 4mm; table-layout:fixed; }
th { background:#eaf1e9; text-align:left; color:#315441; font-weight:600; }
td,th { padding:2.7mm 3mm; vertical-align:top; border-bottom:1px solid #e1e8df; overflow-wrap:anywhere; }
td:first-child, th:first-child { width:31%; }
.note { padding:3.5mm 4mm; background:#eef4ee; border-left:3px solid #5f856c; border-radius:0 5px 5px 0; margin:4mm 0; }
.note>b { display:block; font-size:10.5pt; margin-bottom:1mm; }
.note div { font-size:9.8pt; }
.warm { background:#fbf4e8; border-left-color:#b6874c; }
.prompt { margin:4mm 0; padding:3mm 4mm; background:#f5f7f3; border:1px solid #e0e7dc; border-radius:7px; }
.prompt>span { display:block; font-size:8.8pt; color:#6d8170; margin-bottom:1mm; }
.prompt p { margin:0; font-size:11.2pt; line-height:1.7; color:#214b38; }
.steps { counter-reset:step; }
.steps>div { margin-bottom:4mm; padding-left:4mm; border-left:2px solid #b9ccb7; }
.steps b { font-size:12pt; }
.steps p { margin:1mm 0; }
figure { margin:2mm 0 4mm; }
figure img { width:100%; max-height:115mm; object-fit:contain; display:block; border:1px solid #dce5d8; border-radius:7px; }
figcaption { font-size:8pt; color:#7a857b; margin-top:2mm; }
.method-screen img { max-height:118mm; object-fit:contain; background:#f2f4ef; }
.two { display:grid; grid-template-columns:1fr 1fr; gap:5mm; }
.mini { padding:1mm 3.5mm; background:#f6f8f4; border-radius:7px; }
.mini h3 { margin-top:3mm; }
.mini p { font-size:10pt; }
.flow { display:flex; gap:3mm; align-items:center; justify-content:space-between; padding:4mm 3mm; background:#f1f5ef; border-radius:6px; }
.flow span { font-weight:500; color:#3d654e; }
.flow i { color:#809982; font-style:normal; }
.small { font-size:9pt; color:#748174; }
.value-hero { background:#edf3ea; padding:5mm 6mm; border-radius:9px; margin:5mm 0; }
.value-hero span { font-size:9.5pt; color:#627a63; }
.value-hero strong { display:block; font-size:32pt; line-height:1.5; color:#2e6044; }
.value-hero small { font-size:12pt; }
.value-hero p { font-size:9pt; margin:0; }
.calc { padding:3mm 5mm; border-left:3px solid #b5cbb1; background:#f8faf6; margin:4mm 0; font-variant-numeric:tabular-nums; }
.calc p { margin:3mm 0; }
.compare { display:flex; gap:9mm; justify-content:center; align-items:center; margin:6mm 0; padding:6mm; background:#eff4ec; border-radius:9px; }
.compare span, .compare small, .compare strong { display:block; text-align:center; }
.compare strong { font-size:33pt; line-height:1.5; color:#2e6044; }
.compare small { color:#668066; }
.compare-arrow { font-size:26pt; color:#9ab293; }
.case-card { border:1px solid #dce6d8; border-radius:8px; padding:3.5mm 4.5mm; margin:0 0 4mm; background:#fcfdfb; }
.case-heading { display:flex; gap:3mm; align-items:center; }
.case-heading h3 { margin:0; font-size:11.6pt; }
.case-number { color:#5b7f5c; font-size:10pt; background:#edf3e8; padding:0 2mm; border-radius:3px; }
.case-card p { font-size:9.5pt; line-height:1.65; margin:2mm 0 0; }
.case-card .case-question { font-size:11.2pt; color:#22513b; font-weight:500; margin:2.5mm 0; }
.case-check { color:#4c6252; }
.case-limit { font-size:8.8pt!important; color:#6b7b64; }
.faq-page table { font-size:9.4pt; }
.faq-page td { padding:2.5mm 3mm; }
.toc-list a { display:flex; justify-content:space-between; gap:3mm; padding:3.3mm 0; border-bottom:1px solid #e6ece1; font-size:9.8pt; }
.toc-list b { color:#879c81; font-weight:500; }
.toc-columns { margin-bottom:5mm; }
.toc-columns h3 { color:#496e4f; }
.endnote { margin-top:5mm; padding-top:4mm; border-top:1px solid #d9e4d5; color:#758171; font-size:8.5pt; }
.endnote p { margin:2mm 0; }
footer { position:absolute; left:17mm; right:17mm; bottom:9mm; display:flex; justify-content:space-between; border-top:1px solid #dce5d8; padding-top:2mm; font-size:8pt; color:#8a9486; }
.cover { background:#f5f7f0; padding:23mm; }
.cover .running, .cover .page-title, .cover .sub, .cover footer { display:none; }
.cover-mark { color:#52794e; width:20mm; height:20mm; margin-bottom:10mm; }
.cover-kicker { color:#53754c; font-size:12pt; margin-bottom:13mm; }
.cover h1 { font-size:32pt; line-height:1.6; font-weight:600; margin:0; color:#234a35; }
.cover h1 em { font-style:normal; color:#61805a; }
.cover-sub { font-size:15pt; line-height:1.9; color:#6b7c64; margin-top:8mm!important; }
.cover-stats { display:flex; gap:14mm; margin:13mm 0; }
.cover-stats strong { display:block; font-size:28pt; line-height:1.5; font-weight:500; color:#496e43; }
.cover-stats span { font-size:10pt; color:#74866b; }
.cover-band { padding:6mm 0 6mm 5mm; border-left:2px solid #abc19b; font-size:13pt; line-height:1.9; }
.cover-band span { font-size:10pt; color:#74866b; }
.cover-meta { position:absolute; left:23mm; bottom:23mm; font-size:10pt; line-height:1.9; color:#718068; }
@media screen { .page { margin:8mm auto; box-shadow:0 2px 14px #21372213; } }
'''
    html = '<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="author" content="heyuhang"><title>GEP 生态价值助手｜使用说明</title><style>' + css + '</style></head><body>'
    for n, p in enumerate(PAGES, 1):
        html += f'<section class="page {p["cls"]}" id="page-{n}" data-title="{escape(p["title"], quote=True)}"><header class="running"><b>GEP 生态价值助手 · 使用说明</b><span>{p["section"]}</span></header><h2 class="page-title">{p["title"]}</h2><p class="sub">{p["sub"]}</p><main class="content">{p["body"]}</main><footer><span>heyuhang · 2026.11.30</span><span>{n:02d} / {len(PAGES):02d}</span></footer></section>'
    html += '</body></html>'
    (HERE/'使用说明.html').write_text(html)
    (HERE/'pages.json').write_text(json.dumps([{'page':i,'title':p['title'],'section':p['section']} for i,p in enumerate(PAGES,1)],ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'pages':len(PAGES),'cases':len(cases),'followups':len(cases),'html':str(HERE/'使用说明.html')},ensure_ascii=False))


if __name__ == '__main__':
    build()
