# GEP 核算智能体

用自然语言回答 GEP（生态产品总值）科目的“是什么、怎么算、值是多少”。智能体主动联网找资料、选择可计算方法、推导参数并核算；优先交付有依据的完整结果、部分结果或标明假设的估算。正式核算缺参数时仍保留符号，不以0代替。

- 对话层：开源 agent 框架 [nanobot](https://github.com/HKUDS/nanobot)，当前默认模型为 `kimi-k3.1-pro`（`kimi` 预设）。
- 核算层：本仓库的 `gep_core/`。知识库、定级、校验、状态机、审计和计算都是确定性代码，以 MCP 工具的形式交给 agent 调用。

依据的标准：

- GB/T 46869-2025《生态系统评估 陆域生态产品总值核算技术指南》
- DB11/T 2059-2022《生态产品总值核算技术规范》（北京市辖区默认采用）

需求来源为《GEP 核算智能体需求说明书》V3.1，仅作参考，与标准不一致处见 `gep_core/kb/meta.yaml` 的 `spec_mapping_notes`。

## 设计原则

LLM 负责理解问题、找证据、选择方法、组织数值推导与解释结果；数值执行和正式证据校验由代码完成：

- **不编造**：查证证据的原文片段必须能在系统自己保存的快照里逐字找到（V-04），提交的数值必须能从片段里读出（V-05）。
- **不心算**：科目结果只来自 `engine.py`。只有通过校验（S2/S5 且 V1）的参数会代入，其余保持为符号，绝不以 0 代替。
- **不改判**：没有任何工具能设置状态、等级或解锁。校验不通过就回退状态，同一规则连续 3 次不通过升为 S8。
- **可追溯**：每次取数、状态变化和明细登记都写入只能追加的审计日志，同时记录规则版本。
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
  xuannv.py          玄女已发布成果的文件校验、分类面积复算与候选参数
  rules.py           A/B/C/D 定级与 V-01～V-06 校验
  store.py           SQLite：证据、参数状态、明细清单、审计日志
  service.py         业务层，agent 工具与存储之间的唯一通道
  mcp_server.py      暴露给 nanobot 的 16 个 MCP 工具
skills/gep-accounting/SKILL.md   给模型的工作流程与硬性规则
tests/               pytest：核心规则、拦截、审计、计算过程、参数修改、工作台接口，以及全部方法可求值
gep_web/             核算工作台：FastAPI 后端 + 静态前端
deploy/nanobot-config.json       nanobot 配置模板（不含密钥）
scripts/             建实例、渲染标准页面
```

运行时目录不进 git：

| 目录 | 内容 |
|---|---|
| `data/` | 证据库和来源快照 |
| `.nanobot-gep/` | nanobot 实例：会话、日志、WebUI 密钥 |
| `third_party/` | nanobot 源码 |
| `gep_core/kb/pages/` | 标准逐页截图 |

## 安装

需要 Python 3.11，以及 Kimi 国内站（api.moonshot.cn）的 API key。

```bash
python3.11 -m venv /data/heyuhang/gep_env
PIP="/data/heyuhang/gep_env/bin/pip --isolated -i https://mirrors.aliyun.com/pypi/simple/"

mkdir -p third_party
git -c http.proxy=http://127.0.0.1:7890 clone https://github.com/HKUDS/nanobot.git third_party/nanobot
git -C third_party/nanobot checkout 5c72ced          # 当前验证过的版本（v0.4.1）
$PIP install -e third_party/nanobot
$PIP install -r requirements.txt
(cd third_party/nanobot/webui && npm install && npm run build)   # 源码安装不带前端，需要自己编译

echo 'MOONSHOT_API_KEY=sk-...' > .env && chmod 600 .env
scripts/setup_instance.sh
```

本机环境注意事项：

- 全局 pip 配置里的 NVIDIA 额外源会导致 SSL 报错，所以上面统一加了 `--isolated`。
- 访问 GitHub 要走 Mihomo 代理（`127.0.0.1:7890`）。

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

面向普通用户的对话工作台：浅色侧栏、对话主区和按需展开的计算详情。首页从提问开始，“核算结果”独立展示各项价值；公式、来源和修改记录逐层展开。

```bash
scripts/workbench.sh start     # 启动工作台（:8780），后台预热智能体与核算工具
scripts/workbench.sh status
scripts/workbench.sh stop
scripts/workbench.sh restart   # 更新后重启
```

工作台默认监听 **`0.0.0.0:8780`**，使用 HTTP，无需登录。公网端口映射的目标为本服务器的 **TCP 8780**；映射完成后打开 `http://<公网地址>:<公网端口>/`。页面、接口、地图和对话流共用这个端口，不需要另外映射 nanobot 的端口。服务在后台运行，关闭终端后仍可访问。

监听地址和端口可通过 `GEP_WEB_HOST`、`GEP_WEB_PORT` 配置（支持 `.env`，命令行环境变量优先）；例如 `GEP_WEB_HOST=127.0.0.1 scripts/workbench.sh restart` 可恢复仅本机访问。`status` 会报告实际监听地址。匿名访问使用同一份核算资料库；前端各对话以及未指定会话编号的 API 请求分别生成会话编号。

通过 VS Code Remote SSH 使用时，项目的 `.vscode/settings.json` 会自动转发 8780 并打开内部预览。若旧标签页显示“未能加载页面”，打开底部“端口（Ports）”，确认 8780 已转发；没有则点“转发端口”输入 `8780`，再右键该行选择“在编辑器中预览”。使用该行的实际本地地址，本机端口被占用时转发地址可能不是 8780。

尚未配置公网映射时，也可以从自己的电脑通过 SSH 转发访问：`ssh -N -L 8780:127.0.0.1:8780 <服务器>`，然后打开 `http://127.0.0.1:8780`。聊天里的本机链接本身不会建立 SSH 转发。

- **计算过程**：按标准公式逐步列出，每一步包括公式编号、代入的数值及其等级和来源、结果。求和公式会按生态类型等拆成分项。缺参数时显示“已知部分小计”，并注明它不计入正式结果。
- **修改或填写参数**：需要填写来源名称、数据年份、适用范围，并上传来源文件或粘贴原文，再从原文里摘出原文片段。系统先预检，通过六项校验才写入。已锁定的参数还要填写修改原因；解锁和修改都记入审计日志，记录操作人。预检不通过时，原值不变。
- **试算**：在“用到的数据”中展开试算、填写假设值，只看结果变化，不写入任何数据。
- **智能体过程**：直接订阅 nanobot 的公开进度与工具事件。显示真实搜索词、查到的网页链接、阅读网页、核对数据和计算状态；新搜索记录附实际耗时，未取得结果时说明超时、无匹配网页或服务不可用。可以展开回看、打开来源网页或停止生成。不展示模型内部推理文本。
- **辅助计算**：在对话过程里显示输入、依据、表达式与计算结果，始终标明“辅助计算（未审核）”。原文定位可直接读取已经保存的快照，无需重复下载。
- **连续对话**：最近对话与过程记录保存在当前浏览器；服务端沿用 nanobot 会话。切换地区或年份会开启新对话，避免上下文混用。
- **追溯**：本次估算和试算直接在原对话的“查看计算过程”中展开，保留输入、来源和逐步代入结果；查阅方法本身不代表已经保存核算资料。“核算结果”页汇总已核对数据形成的结果，可继续查看来源与修改记录。部分结果始终明确标记，各科目不直接累加成一个总值。

前端是原生 HTML/CSS/JS（`gep_web/static/`），不需要构建工具、前端框架或外部 CDN。后端 `gep_web/app.py` 直接调用核算层；`gep_web/agent.py` 是对 nanobot 原有运行时的薄适配，通过 MCP 调用同一核算层。只需一个 Web 服务及其 MCP 子进程，不再启动 `nanobot serve :8900`。旧版已启动的独立 serve 进程可停止，CLI 和 nanobot 自带 WebUI 仍可独立使用。

工作台只给智能体启用查询所需工具，在运行时禁用通用 shell、文件写入及 CLI 安装工具，不修改 nanobot 第三方源码或原实例配置。停止生成会取消当前任务，已经完成的证据提交仍保留。`GEP_CONFIG` 可指定 nanobot 配置，`GEP_DATA` 同时指定工作台与 MCP 的数据目录；`GEP_XUANNV_ROOT` 可指定独立的玄女成果目录。

完整的 `skills/gep-accounting/SKILL.md` 通过原生 `always: true` 技能机制进入 system 上下文，保证关闭文件工具后规则仍有效；每轮用户消息只保存范围和原问题，不再重复塞入整份规则。DDGS中文查询使用中文地区设置；失败时最多尝试一次备用搜索（可使用已有网络代理），总等待上限10秒。不增加新的智能体层或独立服务。

对外身份统一为“GEP 生态价值助手”。`deploy/SOUL.md` 定义自我介绍与产品身份，`scripts/setup_instance.sh` 将其安装到实例工作区；模型每轮对话都会读取，因此既有对话的后续回答也适用。该规则不删改资料来源、标准或数据集的真实名称。

默认仍使用 `kimi-k3.1-pro`，活动模型预设的 `reasoningEffort` 显式设为 `low`，避免未配置时使用模型默认的最大思考档。数值仍由核算工具执行并保留完整步骤。服务启动时后台预热工具，不发送模型生成请求；失败时保留页面并在下次聊天重试。界面根据实际事件显示“正在分析问题”“正在分析已取得的资料”和“正在生成回答”，不展示内部推理原文。旧会话中的历史规则原文保留，新轮不再继续累积；已有很长历史时，新对话能获得更干净的上下文。

为优先交付结果，每轮对话最多进行8次网页查询，之后先计算已有资料支持的估算或部分结果；来源读取和数值计算仍可继续。下一轮追问获得新的检索预算。原文足以支持估值时可先交付未审核估算，再完善正式证据，不能用未知参数补0凑总值。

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
| 按栅格求和的科目 | 土壤保持（RS-2）、防风固沙（RS-11）需要栅格数据，目前只返回符号结果 |
| 按明细求和的科目 | 作物、景区、道路等明细，需先用 `set_index_members` 登记清单，再逐项取数 |
| 未做 | 任务图（关系图）视图、需求说明书中的 REST 接口、导出、登录与角色 |
| 待业务方确认 | `gep_core/kb/OPEN_QUESTIONS.md`，其中 DB11 表 C.2 的 CN 值和 DB11 公式 B.26 的量级会直接影响结果 |
