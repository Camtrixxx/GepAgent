# 深圳市 GEP 核算工作台

本分支用 [nanobot v0.5.1](https://github.com/HKUDS/nanobot/releases/tag/v0.5.1) 实现深圳独立入口，以多轮对话串联报告解读、玄女影像与量价清单推算、产品价值分布和 2027 年情景预测。在[年度预测](http://127.0.0.1:8781/?view=prediction)可查看五年历史，按月、累计或全年填报 2026 年数据，结合玄女影像、气象资料和国标计价试算。预测助手可比较假设、检查缺项、起草汇报要点，确认后可导出 Word。已包含 2024 至 2026 年两组配对网格，日常使用无需显卡。

在本机直接运行 `scripts/shenzhen.sh`，打开 [深圳工作台](http://127.0.0.1:8781)。新环境请按[深圳版使用说明和数据重建步骤](docs/shenzhen.md)安装。参考 PDF 留在本机，程序按文件摘要识别原件。此文件为送审稿，默认仅监听本机，在线问答需主动勾选。请在有权限的环境使用。

**推算口径**　两期玄女嵌入用于估计空间变化。默认情景依赖报告反推的基期，调节和文化旅游服务沿用报告值。需复核实际全年产品价值时，导入同口径的数量与单价清单。

---

# 原海淀版说明（独立环境与入口）

面向业务人员与领导的生态价值问答与分析工作台：利用已有数据实际计算生态价值，解释过程，开展空间统计与情景分析，并生成可追溯的汇报简报。普通数值问题先定位指定地区、年度与指标，有完整计算参数时执行计算，以结果和关键步骤为主回答，数据来源保留供追溯。明确查原文、原值或来源时直接查阅；缺少数据时交付范围明确的部分结果或标明假设的估算，不以0代替缺失数据。

用户文档：[使用说明 PDF（34页，80组场景例题）](docs/GEP生态价值助手_使用说明.pdf)。包含快速上手、当前界面、计算与来源解读、完整演练、报告下载和常见问题；可编辑内容与生成脚本保存在 `docs/user_guide/`。PDF按本项目资料文件规则保留在本地，不进入Git。

重新生成使用说明：从仓库根目录依次运行 `node docs/user_guide/capture.mjs http://127.0.0.1:8780`、`python docs/user_guide/build_guide.py`、`node docs/user_guide/render_pdf.mjs`、`python docs/user_guide/finalize_pdf.py`。截图步骤需要已启动的工作台，只发送GET/HEAD请求；需先按下文安装Python和Playwright依赖。截图、HTML、分页清单和PDF都是本地生成文件，不提交Git。

主导航为“问一问”和“成果”。成果页分为共享的“区域成果”与当前浏览器的“分析记录”。报告引用、系统算术复核和情景估算分别保留，不能把程序校验通过解释为业务审定，也不将不同版本或范围的结果直接相加。

- 对话层：开源 agent 框架 [nanobot](https://github.com/HKUDS/nanobot)，当前默认模型为 `kimi-k3.1-pro`（`kimi` 预设）。
- 核算层：本仓库的 `gep_core/`。知识库、定级、校验、状态机、审计和计算都是确定性代码，以 MCP 工具的形式交给 agent 调用。

依据的标准：

- GB/T 46869-2025《生态系统评估 陆域生态产品总值核算技术指南》
- DB11/T 2059-2022《生态产品总值核算技术规范》（北京市辖区默认采用）

需求来源为《GEP 核算智能体需求说明书》V3.1，仅作参考，与标准不一致处见 `gep_core/kb/meta.yaml` 的 `spec_mapping_notes`。

## 设计原则

LLM 负责理解问题、找证据、选择方法、组织数值推导与解释结果；数值执行和正式证据校验由代码完成：

- **不编造**：查证证据的原文片段必须能在系统自己保存的快照里逐字找到（V-04），提交的数值必须能从片段里读出（V-05）。
- **不心算**：正式参数核算由 `engine.py` 执行，只有通过校验（S2/S5 且 V1）的参数会代入，其余保持为符号。已有报告引用与 `results.py` 的算术复核单独标注，绝不以 0 代替缺失值。
- **不改判**：没有任何工具能设置状态、等级或解锁。校验不通过就回退状态，同一规则连续 3 次不通过升为 S8。
- **可追溯**：正式参数提交、状态变化和明细登记写入只能追加的审计日志，同时记录规则版本；对话工具调用、分析和导出另存浏览器所属记录。仅浏览公开成果不生成一条核算审计。
- **主动估算**：`what_if` 用于标准模型情景，`calculate` 用于单位换算、加权汇总、多步数值推导与探索性估算。辅助计算逐项记录输入、单位、来源/假设与中间结果，保存到 `data/calculations/`，不写入正式参数，也不代表已经通过来源或量纲审核。

## 目录

```
gep_core/
  kb/                知识库
    meta.yaml          科目登记表、参数类别与取数通道、地区层级、与需求说明书的对应关系
    subjects/*.yaml    22 个科目、65 种方法：公式（带公式编号）、参数、单位、出处、参考值
    tables/*.yaml      36 张标准附录参考值表，逐格抄录
    docs/*.txt         两份标准全文快照，查证时逐字定位原文
    SCHEMA.md          知识库格式说明（新增或修改科目时照此编写）
    OPEN_QUESTIONS.md  标准本身的问题清单，待业务方确认
  kb.py              知识库加载、公式展开、一致性检查
  engine.py          科目计算（sympy）
  calculator.py      有界算术求值与辅助估算，不执行任意Python
  catalog/           固定版本成果与来源摘录（海淀2025报告、北京2024/2025碳价）
  results.py         成果查询、原件校验导入、报告算术复核、可比性检查
  reporting.py       从固定成果/分析快照生成Word或HTML简报，不调用模型补数字
  xuannv.py          玄女已发布成果的文件校验、分类面积复算与候选参数
  rules.py           A/B/C/D 定级与 V-01～V-06 校验
  store.py           SQLite：证据、参数状态、明细清单、审计日志
  service.py         业务层，agent 工具与存储之间的唯一通道
  mcp_server.py      向对话层提供成果、知识、计算、来源与空间分析工具
skills/gep-accounting/SKILL.md   给模型的工作流程与硬性规则
tests/               pytest：核心规则、拦截、审计、计算过程、参数修改、工作台接口，以及全部方法可求值
gep_web/             核算工作台：FastAPI 后端 + 静态前端；product.py为成果接口，workspace.py保存浏览器分析与导出
deploy/nanobot-config.json       nanobot 配置模板（不含密钥）
scripts/             建实例、渲染标准页面
```

运行时目录不进 git：

| 目录 | 内容 |
|---|---|
| `data/` | 证据库、来源快照、导入的原报告、浏览器分析与简报；包含维护令牌，不进Git |
| `.nanobot-gep/` | nanobot 实例：会话、日志、WebUI 密钥 |
| `third_party/` | nanobot 源码 |
| `gep_core/kb/pages/` | 标准逐页截图 |

## 安装

需要 Python 3.11，以及 Kimi 国内站（api.moonshot.cn）的 API key。以下脚本面向Linux，需安装Git、curl、`ss`（iproute2）和`setsid`（util-linux）。本项目工作台无需Node；仅开发浏览器测试或使用上游自带WebUI时需要。

```bash
python3.11 -m venv /data/heyuhang/gep_env
PIP="/data/heyuhang/gep_env/bin/pip --isolated -i https://mirrors.aliyun.com/pypi/simple/"

mkdir -p third_party
git -c http.proxy=http://127.0.0.1:7890 clone https://github.com/HKUDS/nanobot.git third_party/nanobot
git -C third_party/nanobot checkout 5c72ced          # 当前验证过的版本（v0.4.1）
$PIP install -e third_party/nanobot
$PIP install -r requirements.txt
# 可选：仅使用 nanobot 自带 WebUI 时需要，不是 GEP 工作台依赖。
# (cd third_party/nanobot/webui && npm install && npm run build)

echo 'MOONSHOT_API_KEY=sk-...' > .env && chmod 600 .env
scripts/setup_instance.sh
```

本机环境注意事项：

- 全局 pip 配置里的 NVIDIA 额外源会导致 SSL 报错，所以上面统一加了 `--isolated`。
- 访问 GitHub 要走 Mihomo 代理（`127.0.0.1:7890`）。

迁往其他服务器时，将示例虚拟环境路径换成实际路径：`GEP_PY` 用于 `setup_instance.sh`，`GEP_BIN` 用于 `workbench.sh`；同时检查实例配置 `.nanobot-gep/config.json` 中 `tools.mcpServers.gep.command` 的Python路径。配置模板的 `network.proxy` 与MCP的 `env.HTTPS_PROXY` 默认指向本机7890，目标服务器没有该代理时应调整或清空；只更改工作台端口不会更改这些配置。已有实例配置不会被 `setup_instance.sh` 自动覆盖。

## 运行

```bash
set -a && . ./.env && set +a
NB="/data/heyuhang/gep_env/bin/nanobot --home .nanobot-gep"

$NB agent                                  # 终端对话
$NB agent -m "海淀区 2025 年气候调节怎么算"   # 单次提问
$NB webui --no-open --detach --yes         # 浏览器界面，监听 127.0.0.1:8765
$NB gateway stop --config .nanobot-gep/config.json
```

浏览器界面只监听本机。从自己电脑访问时先做端口转发：

```bash
ssh -N -L 8765:127.0.0.1:8765 <服务器>
```

首次打开要用启动时打印的、带 `bootstrapSecret` 的链接。

## 核算工作台（浏览器界面）

面向普通用户的对话工作台：浅色侧栏、对话主区和按需展开的成果详情。首页从提问开始，“成果”显示指定地区和年度的资料版本；原值、实物量、来源、限制和复算过程逐层展开。旧的参数计算视图保留在维护入口，普通用户不必先填写整张参数表。

```bash
scripts/workbench.sh start     # 启动工作台（:8780），后台预热智能体与核算工具
scripts/workbench.sh status
scripts/workbench.sh stop
scripts/workbench.sh restart   # 更新后重启
```

工作台默认监听 **`0.0.0.0:8780`**，使用 HTTP，无需登录。公网端口映射的目标为本服务器的 **TCP 8780**；映射完成后打开 `http://<公网地址>:<公网端口>/`。页面、接口、地图和对话流共用这个端口，不需要另外映射 nanobot 的端口。服务在后台运行，关闭终端后仍可访问。

监听地址和端口可通过 `GEP_WEB_HOST`、`GEP_WEB_PORT` 配置（支持 `.env`，命令行环境变量优先）；例如 `GEP_WEB_HOST=127.0.0.1 scripts/workbench.sh restart` 可恢复仅本机访问。`status` 会报告实际监听地址。公开成果共享，分析记录、导出文件与空间分析资产按当前浏览器身份隔离；调用方自填的会话编号不能获得其他浏览器的会话。此脚本提供后台进程启停，不安装开机自启服务。

通过 VS Code Remote SSH 使用时，项目的 `.vscode/settings.json` 会自动转发 8780 并打开内部预览。若旧标签页显示“未能加载页面”，打开底部“端口（Ports）”，确认 8780 已转发；没有则点“转发端口”输入 `8780`，再右键该行选择“在编辑器中预览”。使用该行的实际本地地址，本机端口被占用时转发地址可能不是 8780。

若服务器已更新、浏览器仍显示旧工作台，先确认带唯一标记的访问是否进入服务器日志。未到达时检查转发目标，可右键8780选择“更改本地地址端口”设为18780，再打开 `http://127.0.0.1:18780/`；服务器仍监听8780，公网映射目标不变。不要反复刷新一个连接到其他实例的本地地址。

页面及脚本按整套静态资源的内容指纹加载同一版本，入口不缓存，脚本和样式每次重校验。更新代码后重启工作台并刷新页面即可；仍停留在升级前页面时，关闭旧预览再从8780端口重新打开。不要为刷新界面清除Cookie或网站数据，以免丢失私人分析的浏览器身份。

尚未配置公网映射时，也可以从自己的电脑通过 SSH 转发访问：`ssh -N -L 8780:127.0.0.1:8780 <服务器>`，然后打开 `http://127.0.0.1:8780`。聊天里的本机链接本身不会建立 SSH 转发。

- **计算过程**：按标准公式逐步列出，每一步包括公式编号、代入的数值及其等级和来源、结果。求和公式会按生态类型等拆成分项。缺参数时显示“已知部分小计”，并注明它不计入正式结果。
- **修改或填写参数**：维护者登录后，需要填写来源名称、数据年份、适用范围，并上传来源文件或粘贴原文，再从原文里摘出原文片段。系统先预检，通过六项校验才写入。已锁定的参数还要填写修改原因；解锁和修改都记入审计日志。预检不通过时，原值不变。程序准入不等于成果审定。
- **试算**：在“用到的数据”中展开试算、填写假设值，只看结果变化，不写入任何数据。
- **智能体过程**：直接订阅 nanobot 的公开进度与工具事件。显示真实搜索词、查到的网页链接、阅读网页、核对数据和计算状态；新搜索记录附实际耗时，未取得结果时说明超时、无匹配网页或服务不可用。可以展开回看、打开来源网页或停止生成。不展示模型内部推理文本。
- **辅助计算**：在对话过程里显示输入、依据、表达式与计算结果，始终标明“辅助计算（未审核）”。原文定位可直接读取已经保存的快照，无需重复下载。
- **连续对话**：最近对话保存在当前浏览器；服务端用浏览器身份与会话编号共同隔离上下文。切换地区或年份会开启新对话。每轮完成、出错或中止的分析在服务端留存，可从“成果→分析记录”重新打开。
- **追溯与导出**：原对话和分析记录均保留输入、来源、逐步代入和真实工具调用；资料查询本身不代表完成计算。可下载Word或HTML简报，以及分析调用记录JSON。对话中要求“生成简报”后，工具准备内容，服务端实际生成文件，回答下方显示下载链接，需点击保存；成果详情的“下载简报”按钮会生成文件并尝试自动下载，仍保留链接供浏览器拦截时重试。生成失败会保留分析并提供重试入口。导出时固定所选结果和分析快照，后续数据变化不会改写已导出的文档。

前端是原生 HTML/CSS/JS（`gep_web/static/`），不需要构建工具、前端框架或外部 CDN。后端 `gep_web/app.py` 直接调用核算层；`gep_web/agent.py` 是对 nanobot 原有运行时的薄适配，通过 MCP 调用同一核算层。只需一个 Web 服务及其 MCP 子进程，不再启动 `nanobot serve :8900`。旧版已启动的独立 serve 进程可停止，CLI 和 nanobot 自带 WebUI 仍可独立使用。

工作台在运行时禁用通用shell、文件写入及CLI安装工具，不修改nanobot第三方源码。公开问答的MCP进程设置 `GEP_AGENT_READ_ONLY=1`，禁止提交共享参数、登记明细或改写缺失状态；查询、抓取来源、计算和空间分析仍可执行并保存独立分析。停止生成会取消当前任务，已完成的分析步骤保留。`GEP_CONFIG` 可指定nanobot配置，`GEP_DATA` 同时指定工作台与MCP的数据目录；`GEP_XUANNV_ROOT` 可指定独立的玄女成果目录。

公开智能体使用 `$GEP_DATA/workbench/agent_workspace` 和 `workbench/sessions`，不读取CLI的个人会话、`USER.md`、`AGENTS.md`、个人常驻技能或共享记忆；产品身份与核算技能由项目文件载入。旧CLI对话仍留在原实例，未自动迁入网页。升级前生成但没有浏览器归属登记的空间地图、分析和导出，也不会因为持有旧编号就自动获准访问；旧链接可能返回404，原文件不被删除，可在当前浏览器重新执行分析。当前没有历史归属批量迁移或跨浏览器认领接口。

完整的 `skills/gep-accounting/SKILL.md` 通过原生 `always: true` 技能机制进入 system 上下文，保证关闭文件工具后规则仍有效；每轮用户消息只保存范围和原问题，不再重复塞入整份规则。DDGS中文查询使用中文地区设置；失败时最多尝试一次备用搜索（可使用已有网络代理），总等待上限10秒。不增加新的智能体层或独立服务。

对外身份统一为“GEP 生态价值助手”。`deploy/SOUL.md` 定义自我介绍与产品身份，`scripts/setup_instance.sh` 将其安装到CLI实例工作区；公开工作台在运行时启动时单独载入产品身份。修改身份或运行规则后重启工作台，使既有网页会话的后续回答使用新配置。该规则不删改资料来源、标准或数据集的真实名称。

默认仍使用 `kimi-k3.1-pro`，活动模型预设的 `reasoningEffort` 显式设为 `low`，避免未配置时使用模型默认的最大思考档。数值仍由核算工具执行并保留完整步骤。服务启动时后台预热工具，不发送模型生成请求；失败时保留页面并在下次聊天重试。界面根据实际事件显示“正在分析问题”“正在分析已取得的资料”和“正在生成回答”，不展示内部推理原文。旧会话中的历史规则原文保留，新轮不再继续累积；已有很长历史时，新对话能获得更干净的上下文。

为优先交付结果，每轮对话最多进行8次网页查询，之后先计算已有资料支持的估算或部分结果；来源读取和数值计算仍可继续。下一轮追问获得新的检索预算。原文足以支持估值时可先交付未审核估算，再完善正式证据，不能用未知参数补0凑总值。

网页来源快照只读取HTTP/HTTPS公网地址，逐次校验DNS与跳转并固定连接到已验证IP，保留原域名的Host、SNI及TLS证书验证；拒绝账号密码URL、本机、内网和元数据地址。最多4次跳转、10 MB正文，采用30秒读取预算及单次I/O超时；仍支持服务器配置的 `HTTPS_PROXY`。配置代理、主机路由和TLS信任属于部署者管理的基础设施，此校验不能代替网络出口隔离；网站不支持限量原始正文读取时返回明确错误。来源刷新生成独立内容指纹，已引用快照保持不变。

## 成果资料、时间对比与报告

程序内置的是可追溯的资料版本，不是已审定成果库：

- `haidian-2025-report-v1`：同事提供的《北京市海淀区生态系统生产总值（GEP）核算技术报告（2025年度）》，2026年11月编制。17个指标、三大类合计与总值分别登记。供给产品4项只知合计，分项值为 `null`，并用 `included_in` 指向合计；不填零、不重复填14.20亿元。
- `haidian-2025-supply-statistics-v1`：海淀统计局2025年全年农业生产统计补充，农业27536.0万元、林业17734.3万元、牧业0、渔业0，合计45270.3万元；蔬菜及食用菌26651吨是部分产品产量。数据与同年原供给条目关联，在成果页直接可见。它们是现价行业产值，未扣人工等投入，林业还含培育、造林抚育活动；不能当作GEP净贡献或替换原14.20亿元。[官方表格及Excel](https://zyk.bjhd.gov.cn/sjkf/jdsj/202601/t20260126_4803285.shtml)保留单元格定位与文件指纹，`scripts/build_supply_statistics.py`可离线复核原下载文件。
- 报告的10项调节服务可按固定参数做算术复核，明确保留水源涵养单位、释氧碳/二氧化碳基数、固碳类型顺序、噪声面积换算和授粉单产单位等解释。完整GEP的复核仍引用供给和文化服务的报告值，标为**部分复算与引用汇总**。固碳允许显式改变 `carbon_price`（元/吨二氧化碳）做情景，比较基准采用未舍入的同方法复算值，不覆盖报告原值。
- `beijing-carbon-price-2024`、`beijing-carbon-price-2025`：北京地方碳配额线上成交均价111、106元/吨二氧化碳，分别关联政府原文和核对过的摘录。时间对比得到差值−5元/吨、约−4.5045%，**只是价格变化，不是海淀GEP或固碳实物量同比**。未提供2024年海淀完整GEP，不生成虚构趋势。
- 报告引用的森林面积、地表面积口径和影像时段与当前玄女生产资产存在差异。两套资料保留各自版本；报告中可空间化的127.14亿元只含供给与调节服务，不能将全部GEP按面积摊至任意地块。

部署包包含原文摘录、Word正文块/表格行位置与原文件SHA256；原DOCX不进Git。没有原件时来源明确显示 `excerpt_only`，不能声称系统持有完整原报告。维护者可在服务器导入已核对版本：

```bash
/data/heyuhang/gep_env/bin/python scripts/import_report.py \
  '北京市海淀区生态系统生产总值（GEP）核算技术报告（2025年度）3.docx' \
  --data data
```

导入核对文件SHA256和每处已登记摘录，原子保存原件、结构化快照及回执到 `data/catalog/sources/`，不修改 `gep.sqlite` 的证据与参数。源文件修改后哈希不符会拒绝，需建立新的成果版本，不能静默覆盖旧版本。部署时使用自定义 `GEP_DATA` 应同时传相同的 `--data`。

Word和HTML简报来自同一份结构化快照，包含所选结果、原值、方法、输入与计算、来源、限制及核查状态；生成不需要额外模型调用。有实际完成的计算时，先展示本次计算摘要，再列已有成果对照与依据；仅整理资料时不出现“已计算”摘要。导出数据清单与文档字节分别有SHA256，用于复核和归档。报告引用值、情景值及不同范围结果分别列示，不自动相加。

实际计算返回`calculation_summary`，记录计算项数、沿用项数及对应明细。单项计算为1项计算，调节服务合计为10项计算，GEP组合结果为10项调节服务计算加供给/文化2项已有值；这不代表所有指标都从原始数据独立测算。该摘要只随成功的真实计算产生，不能由“有方法”或“可复算”推断完成。聊天、保存记录和导出保留完整数据；模型上下文只去掉重复分项和冗余来源文字，避免超过工具响应长度限制。

供给补充记录的`kind=statistical_reference`、`role=supplement`、`supplements_result_id`关联原记录；原记录在查询、详情和数据集接口均附`supplementary_results`。同一指标可有不同资料版本，客户端应以完整`id`区分，不能只按`indicator_id`覆盖或累加。默认主报告仍为17指标，5条统计参考不计入GEP构成。统计SUPPLY支持`recalculate_result`，实际求四行业之和，返回`kind=statistical_aggregation`及0项独立计算、4项已有统计引用，明确只是统计合计核对，不支持修改官方原值或套用碳价。Word/HTML将相关统计参考单独成表，与原GEP资料分别保存。

## 公开访问与维护权限

公开查询、对话、复算、情景分析、空间统计和生成简报不要求账号。共享参数变更、来源上传或写入需要维护者权限；公开问答工具不能自行提升权限。来源名称和用户填写的 `actor` 不是认证凭据，成果是否业务审定也不是程序权限的同义词。

维护令牌优先取环境变量 `GEP_ADMIN_TOKEN`；本地备用文件为 `$GEP_DATA/workbench/maintainer.token`（默认 `data/workbench/maintainer.token`），首次初始化会生成。初始化会将工作台目录收紧为700，密钥、令牌与工作区数据库收紧为600，恢复备份后也会检查。通过界面维护入口输入令牌，或API请求使用 `Authorization: Bearer <维护令牌>`。令牌不写进源码、接口示例、对话或验收日志。更换环境变量后重启服务；更换当前有效维护令牌使旧维护登录失效。

浏览器身份由签名的HttpOnly、SameSite Cookie维护，访客凭据有效期30天，维护登录12小时。HTTPS访问时Cookie设置Secure；公网使用维护登录和私人分析时应通过受信任的反向代理提供HTTPS，并让应用正确识别转发后的协议，单纯端口映射仍是HTTP。当前没有跨设备账号同步；清除Cookie、换浏览器或访客凭据到期后，无法自动找回原浏览器的私人分析。维护登录也不会授予其他浏览器分析的读取权。需要长期保存时下载简报与调用记录。部署备份应保留整个 `GEP_DATA`（含 `workbench/cookie.key`、`workbench/workspace.sqlite`、`workbench/sessions` 与导出文件），不要只复制主核算SQLite。

部署仍是一个FastAPI工作台及MCP子进程，遥感兼容计算用独立Python进程；不需要新增数据库服务、检索服务或容器编排。可部署程序是当前交付形态，原生前端不需构建。首次安装/升级运行 `pip install -r requirements.txt`，其中 `python-docx` 用于Word简报。模型配置、区域/核算年、方法指标库、参数和维护权限分别保留在实例配置、请求上下文、YAML知识库、核算库及上述权限配置中。

## 标准化接口

完整HTTP请求结构见运行服务的 `/openapi.json`，交互说明在 `/docs`。现有 `/api/` 为当前接口合同；新增可选字段保持兼容，破坏性变更需另立版本。成果目录 `schema_version=1`、报告数据清单 `schema_version="1.0"` 分别表示数据格式，不能用它们代替报告或方法版本。

| 方法与路径 | 输入与用途 | 输出与权限 |
|---|---|---|
| `GET /api/health` | 健康检查 | 核算/智能体可用状态 |
| `GET /api/access` | 当前访问身份 | `role`、`can_edit`、分析隔离说明 |
| `POST /api/access/login` | `{"token":"<维护令牌>"}` | 设置维护Cookie；令牌错误返回401 |
| `POST /api/access/logout` | 退出维护身份 | 清除维护Cookie，公开访问继续可用 |
| `GET /api/results` | `region`、`year`、可选 `query` | `datasets`、`results`、当前浏览器的 `analyses`；严格匹配地区与年份 |
| `GET /api/datasets/{dataset_id}` | 固定资料版本编号 | 指标清单、合计、来源与版本限制 |
| `GET /api/results/{result_id}` | 查询所得结果编号 | 数值/单位/原值、实物量、来源摘录及定位、方法与核查情况 |
| `POST /api/results/{result_id}/recalculate` | `{"overrides":{}}` 或固碳价格情景 | 计算步骤、输入、原值、解释、独立 `analysis_id`；不会改基准 |
| `POST /api/compare` | `left_id`、`right_id` | `comparable`、`reasons`、`delta` 与独立分析；不可比时差值为空 |
| `POST /api/chat` | `message`、`region`、`year`、可选 `session_id` | SSE进度、工具活动、文本及终止事件；完成时给 `analysis_id`；简报成功时附 `report.download_url`，失败时附 `report_error` |
| `GET /api/analyses/{analysis_id}` | 分析编号 | 仅所属浏览器可读，其他访问返回404 |
| `GET /api/analyses/{analysis_id}/trace` | 分析编号 | 下载含工具参数、返回及时间的JSON记录；同上 |
| `POST /api/reports` | `result_ids`、`analysis_ids`、`title`、`format` (`docx`/`html`) | 固定快照并生成文件，返回 `id`、`sha256`、`download_url` |
| `GET /api/reports/{report_id}/download` | 导出编号 | 当前浏览器所属Word/HTML附件 |
| `GET /api/reports/{report_id}/manifest` | 导出编号 | 与文档对应的固定数据清单及快照指纹 |
| `GET /api/xuannv`、`POST /api/xuannv/analyze` | 资产状态或已文档化的范围/分析操作 | 空间结果、地图及分析记录；资料覆盖和时段不伪装成请求年实测 |
| `GET /api/xuannv/records/{record_id}/{filename}` | `filename` 仅 `record.json` 或 `map.png` | 当前浏览器已登记归属的空间记录或地图；无归属返回404 |
| `POST /api/change`、`POST /api/source/text`、`POST /api/source/file` | 现有共享参数与来源维护 | 需要维护者权限，匿名访问403；参数仍需原有校验 |

成果金额的 `value` 以 `unit` 为准（年度估值通常为 `元/年`）；`display_value/display_unit` 保存原报告数值，不能把亿元与元混用。`physical` 可包含实物量或 `kind="valuation_basis"` 的计价基数。`verification` 将来源核对、算术复核、业务确认分别记录。来源 `sha256` 若带 `hash_scope="excerpt"` 是摘录指纹，不能称为整页/原文件指纹。

HTTP错误使用对应状态码：401认证失败，403权限或来源限制，404编号不存在或不属于当前浏览器，422请求格式/参数不支持。FastAPI请求错误使用 `detail` 字段；权限中间件及部分领域工具使用 `{"error":"E_…","message":"…"}`，调用方须同时检查HTTP状态和领域错误；`comparable=false` 是有效业务答复，不是网络失败。聊天一旦开始流式返回，后续失败用SSE `error` 事件说明，不能把HTTP200等同回答完成。API响应（含权限拒绝）提供 `X-Request-ID` 以关联分析记录，并设置 `Cache-Control: no-store`；分析与导出接口不允许跨浏览器使用相同编号获取数据。

模型重试通过SSE `status`（`stage=retry`）公开等待、恢复或耗尽状态；`error`包含安全的`category`与`retryable`。这些状态不表示已经取得计算结果。辅助计算的更正使用显式关联：MCP `calculate`成功返回`calculation_id`；本轮发现自身公式或单位错误时，可在重新计算中传`supersedes_calculation_id`和`correction_reason`。工作台只确认同一分析内先前成功计算的关联，不自动修改其他分析或正式成果。普通价格/面积情景不隐式作废旧结果。

发生更正时，SSE活动可带`calculation_updates`，每项以`event_id`和`calculation_id`定位本轮计算，仅更新更正元数据，`null`表示清除相应标记。`review_status=superseded`的旧过程仍保留输入、步骤和原数值，但不进入报告有效摘要；`corrected`表示更正关系已关联，仍不等于业务审核；`unresolved_correction`表示未能确认关联，原记录未被替换。聊天、保存记录和Word/HTML使用同一后端关联规则。

API客户端需要保留Cookie，才能在下一请求读取自己的分析或下载简报。最小调用示例（运行于本地测试终端，未包含维护令牌）：

```bash
curl -c /tmp/gep-client.cookies -b /tmp/gep-client.cookies \
  'http://127.0.0.1:8780/api/results?region=%E6%B5%B7%E6%B7%80&year=2025&query=%E5%9B%BA%E7%A2%B3'
curl -c /tmp/gep-client.cookies -b /tmp/gep-client.cookies \
  -H 'Content-Type: application/json' \
  -d '{"overrides":{"carbon_price":120}}' \
  'http://127.0.0.1:8780/api/results/haidian-2025-report-v1:RS-3/recalculate'
curl -c /tmp/gep-client.cookies -b /tmp/gep-client.cookies \
  -H 'Content-Type: application/json' \
  -d '{"left_id":"beijing-carbon-price-2024:carbon_price","right_id":"beijing-carbon-price-2025:carbon_price"}' \
  'http://127.0.0.1:8780/api/compare'
```

同一核算层通过MCP提供 `query_results`、`get_result`、`recalculate_result`、`compare_results`，与HTTP使用同一成果目录和公式。`prepare_report` 返回报告准备请求，不自行创建文件；工作台完成当前轮分析归档后，按有权访问的成果和同一会话的近期分析生成附件。每次最多选择40项成果、10项分析，关联展开最多40条记录；报告API支持 `docx`/`html`，暂不直接导出PDF。模型不负责凭空拼装最终数值。

## 玄女遥感成果接入

已适配同事发布的 [xuannv_haidian_gep](https://modelscope.cn/datasets/WeijieWu/xuannv_haidian_gep)。智能体通过 `analyze_xuannv` 查询地块、运行地表分类、寻找相似地块、逐像元试算土壤保持，再接入原有价值核算。`get_xuannv_parameters` 保留最小成果读取能力。架构仍为“对话层 + 核算层”；遥感适配器属于核算层，兼容旧模型的独立 Python 环境通过本地进程调用，不新增常驻服务。

```mermaid
flowchart TB
  U[用户：问题或地块范围] --> A[对话层：nanobot / K3.1 Pro]
  A --> M[MCP：选择数据与核算工具]
  subgraph Core[核算层]
    D[固定版本资产与SHA256] --> E[离线验证：真实影像 → 编码器 → embedding]
    D --> R[遥感适配：分类 / 空间查询 / 相似检索]
    E --> T[检查输出与历史导出差异]
    R --> P[水平面积与逐像元参数]
    P --> C[有来源的计算 / 正式证据准入检查]
  end
  M --> R
  M --> C
  C --> V[界面：地图、中文计算步骤、分析记录]
  R --> V
```

下载需要本机 ModelScope SDK 已登录获批账号。完整清单为 **4,291 个文件、55,241,492,724 字节**，含生产权重、六个月 embedding、原始影像和训练数据包。默认命令只同步约20 MB的最小成果；完整接入使用 `--all`，支持恢复下载和逐文件校验。工作台“遥感数据”显示实际进度，只有 `complete_receipt.json` 与最终校验成功才能认定全量下载完成。日常分析使用本地资产，不向模型传递账号凭据。

```bash
PY=/data/heyuhang/gep_env/bin/python
$PY -m pip install modelscope==1.40.3  # 仅首次下载需要，核算运行依赖在 requirements.txt
$PY scripts/sync_xuannv.py           # 默认存入 data/external/xuannv_haidian_gep
$PY scripts/sync_xuannv.py --check   # 离线校验文件并从分类栅格复算面积
MODELSCOPE_DOWNLOAD_PARALLEL_WORKERS=8 $PY scripts/sync_xuannv.py --all --workers 4
$PY scripts/sync_xuannv.py --all --check

# 旧随机森林需要独立依赖，避免改动工作台环境。
$PY -m venv ../gep_xuannv_env
MLPY=../gep_xuannv_env/bin/python
$MLPY -m pip install -r requirements-xuannv.txt
$MLPY scripts/prepare_xuannv.py --classify   # 588维特征、500棵树、全区后处理及逐像元对比
$MLPY scripts/prepare_xuannv.py --encoder 3 # 解包校验，真实影像编码及发布embedding比较
scripts/workbench.sh restart
```

可直接问：“用玄女数据帮我估一下海淀森林一年固定的碳值多少钱，碳价按111元一吨二氧化碳，再看看涨两成。”这里111元是用户指定的价格情景，不能据此声称是当前市场价。

- **实际面积**：森林水平面积9471公顷（947100个10米像元），坡度改正面积约10199.28公顷；核算使用前者。六类水平面积合计43051.84公顷。这里的“森林”是发布者的遥感分类口径，不等同于官方森林资源调查口径，不能据此覆盖原有统计证据。
- **实际时段**：影像覆盖2025年12月至2026年5月，NDVI特征来自2025年。用于某一年度时须明确时间近似，不能说成该年实测。
- **质量和映射**：发布者600点检验的面积加权总体精度约77.27%，属于AI辅助影像判读，并非外业实测。该精度针对发布版全区，不表示某个地块或新运行的原始预测具备相同精度。园地与草地、湿地与水域等混合类不能直接当作单一生态类型；没有灌丛类不代表灌丛为零。
- **空间范围**：支持WGS84经纬度矩形和GeoJSON Polygon/MultiPolygon，按10米网格中心统计。结果明确边界裁切和缺测范围。地名不自动变成臆造的矩形；当前发布包只覆盖海淀。
- **模型重算**：使用6×64维月度embedding、3×64维邻域特征和12维NDVI，共588维。小范围实时运行随机森林；全区读取离线重跑后的成果，并保留复算时间、与发布分类的差异数。不会把读取发布地图说成运行了新影像编码。
- **相似地块**：输入真实经纬度参考点，逐月计算embedding余弦相似度，排除缺测、自身和相邻重复点。相似度不等于分类准确率或参数反演精度。
- **栅格计算**：土壤保持须显式提供有单位和依据的R/K值，使用每个像元的LS、C及0.01公顷面积相乘后汇总，不使用类别均值相乘或占位R/K/Qtot。当前只返回未审核实物量，换算价值仍需其他参数。
- **追溯**：逐文件校验固定清单SHA256；每次分析生成独立记录、地图和范围信息。记录保存在 `GEP_DATA/remote_sensing/`，计算输入保留记录号。界面显示地图、像元面积换算、中文计算步骤和完整记录链接。
- **适用边界**：原始影像编码验证限于该生产包的输入合同；任意新传感器、新地区或连续参数模型需要另行适配和验证。现有分类检验不满足所有核算参数的正式反演准入条件，因此不自动写入S5证据。混合类别、跨年度影像和缺测填补都会保留说明。

编码器压缩包与同目录散装 `embedding_map.pt` 的数值并不相同。生产网格由压缩包中的embedding生成；编码器对比使用经过清单校验的压缩包，不能混用散装文件。压缩包历史导出命令包含16像元上下文和中心裁切，当前发布代码采用128像元标准输入；离线编码验证会记录这一流程差异、设备差异及实测数值，运行成功不等于完全复现历史导出。验证输出独立保存，不替换已核对的生产网格。下载资产保持原样，解压、特征和模型复算缓存位于资产根目录 `.gep_cache/`。

本次全量下载已通过独立离线复核。当前代码在3个真实图块上运行通过，同一真实输入重复运行误差为0；全区随机森林重算与发布分类逐像元差异为0。**历史编码器导出尚未数值复现**：官方冻结输入的12个张量中11个指纹相同，高分SAR不同；完整资产及9个部署TAR未提供所需冻结输入、参考输出和旧导出脚本，不能只用设备或上下文解释差异。已通过的能力、333项Python测试、6个真实模型对话及外部资料缺口见[接入验收报告](tests/acceptance/README.md#玄女完整接入验收2026-11-12)。

可用 `GEP_XUANNV_ROOT` 指定共享资产根目录，`GEP_XUANNV_PYTHON` 指定独立环境的 Python（保留虚拟环境路径，不解析成系统解释器）。API为 `GET /api/xuannv`、`POST /api/xuannv/analyze`；地图与记录通过受限的 `/api/xuannv/records/{id}/...` 读取。

同步脚本固定已适配的数据版本，文件变化或面积不一致会明确报错，不静默使用新版本，也不写入正式证据库。单元测试见 `tests/test_xuannv*.py`；真实K3.1 Pro对话用例见 `tests/acceptance/xuannv_full_cases.json`。完整数据就绪后运行：

```bash
MLPY=../gep_xuannv_env/bin/python
$MLPY -m pytest tests/test_xuannv_spatial.py -q
GEP_RUN_REAL_XUANNV=1 $MLPY -m pytest tests/test_xuannv_real.py -q
node tests/browser_xuannv.mjs http://127.0.0.1:8780
```

## 开发

2026-11-26的系统优化、72个真实用户问题、逐轮核查与性能对照见[系统优化验收](tests/acceptance/OPTIMIZATION_RESULTS.md)。评测分别记录进度、答案首字、完整结束及失败耗时；通信成功不作为数值或语义正确的证明。新用例在 `tests/acceptance/optimization_cases.json`，独立数值、来源、范围和实际文档核查保留修复前后的记录。

工作台会保留完整工具调用，仅在交给模型时压缩重复内容和汇总分项；公开重试状态区分服务繁忙、限流与配置问题。未改变K3.1 Pro模型或正式参数准入。辅助计算依然需要真实输入/明确假设，数据缺失不能填0，模型输出也不等于业务审定。

```bash
PY=/data/heyuhang/gep_env/bin/python
$PY -m pytest -q tests                 # 全部测试
node --test tests/test_stream.mjs       # SSE 分片、中文与断流解析
# 可选浏览器检查（使用 third_party/nanobot/webui 的 Playwright，需安装浏览器）
node tests/browser.mjs http://127.0.0.1:8780
$PY -m gep_core.kb check               # 知识库一致性检查
$PY -m gep_core.kb show RS-5           # 查看某科目各方法展开后的公式与参数键
$PY scripts/render_pages.py            # 重新生成 kb/pages/（人工核对公式用）
```

修改知识库的要求：

- 格式见 `gep_core/kb/SCHEMA.md`。
- 公式、上下标、表格数值必须对照标准页面截图转录，因为 PDF 文本层会把公式弄乱。
- 每个公式写上公式编号，每个参考值写上条款或表号。
- 改完先跑 `check` 和测试。

## 现状

| 部分 | 状态 |
|---|---|
| 知识库 | 两份标准的全部科目已录入，共 22 个。需求说明书的 CS-3 科研与自然教育在两份标准中均无依据，只登记、无方法 |
| 取数通道 | 玄女面积与地块查询、随机森林重算、embedding相似检索、逐像元试算已适配；生产编码器支持离线真实影像验证。正式反演准入仍需满足参数精度、时段与方法要求 |
| 按栅格求和的科目 | 正式核算仍依赖满足标准的输入；玄女土壤保持支持真实逐像元未审核实物量试算，不能直接替代完整科目或价值量 |
| 按明细求和的科目 | 作物、景区、道路等明细，需先用 `set_index_members` 登记清单，再逐项取数 |
| 产品接口与导出 | 已提供成果/分析/报告REST接口、Word/HTML导出、浏览器身份隔离和维护者认证 |
| 尚未实现 | 任务图视图、普通用户账号及清除身份Cookie后的自助历史找回 |
| 待业务方确认 | `gep_core/kb/OPEN_QUESTIONS.md`，其中 DB11 表 C.2 的 CN 值和 DB11 公式 B.26 的量级会直接影响结果 |
