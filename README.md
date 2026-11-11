# GEP 核算智能体

用自然语言回答 GEP（生态产品总值）科目的“是什么、怎么算、值是多少”。缺失参数按查证、反演、评估三级取数，系统自动校验，最后算出科目结果；缺参数时返回符号表达式。

- 对话层：开源 agent 框架 [nanobot](https://github.com/HKUDS/nanobot)，模型为 Kimi。
- 核算层：本仓库的 `gep_core/`。知识库、定级、校验、状态机、审计和计算都是确定性代码，以 MCP 工具的形式交给 agent 调用。

依据的标准：

- GB/T 46869-2025《生态系统评估 陆域生态产品总值核算技术指南》
- DB11/T 2059-2022《生态产品总值核算技术规范》（北京市辖区默认采用）

需求来源为《GEP 核算智能体需求说明书》V3.1，仅作参考，与标准不一致处见 `gep_core/kb/meta.yaml` 的 `spec_mapping_notes`。

## 设计原则

LLM 只负责理解问题、找证据、解释结果。其余由代码决定：

- **不编造**：查证证据的原文片段必须能在系统自己保存的快照里逐字找到（V-04），提交的数值必须能从片段里读出（V-05）。
- **不心算**：科目结果只来自 `engine.py`。只有通过校验（S2/S5 且 V1）的参数会代入，其余保持为符号，绝不以 0 代替。
- **不改判**：没有任何工具能设置状态、等级或解锁。校验不通过就回退状态，同一规则连续 3 次不通过升为 S8。
- **可追溯**：每次取数、状态变化和明细登记都写入只能追加的审计日志，同时记录规则版本。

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
  rules.py           A/B/C/D 定级与 V-01～V-06 校验
  store.py           SQLite：证据、参数状态、明细清单、审计日志
  service.py         业务层，agent 工具与存储之间的唯一通道
  mcp_server.py      暴露给 nanobot 的 12 个 MCP 工具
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

GEP 专用界面，内容包括：科目总览、逐步计算过程、参数表、证据查看、修改参数、试算，右侧是智能体对话。

```bash
scripts/workbench.sh start     # 启动智能体接口（nanobot serve :8900）和工作台（:8780）
scripts/workbench.sh status
scripts/workbench.sh stop
```

从自己的电脑访问时，先转发端口：`ssh -N -L 8780:127.0.0.1:8780 <服务器>`，然后打开 `http://127.0.0.1:8780`。

- **计算过程**：按标准公式逐步列出，每一步包括公式编号、代入的数值及其等级和来源、结果。求和公式会按生态类型等拆成分项。缺参数时显示“已知部分小计”，并注明它不计入正式结果。
- **修改或填写参数**：需要填写来源名称、数据年份、适用范围，并上传来源文件或粘贴原文，再从原文里摘出原文片段。系统先预检，通过六项校验才写入。已锁定的参数还要填写修改原因；解锁和修改都记入审计日志，记录操作人。预检不通过时，原值不变。
- **试算**：在参数表里填假设值，只看结果变化，不写入任何数据。
- **智能体**：点参数旁的“智能体查”，会把查证请求填进对话框。智能体用的是同一个数据目录，它查到数据后，界面会自动刷新。

前端是纯 HTML/JS（`gep_web/static/`），不需要编译。后端 `gep_web/app.py` 直接调用核算层，不经过大模型。

## 开发

```bash
PY=/data/heyuhang/gep_env/bin/python
$PY -m pytest -q tests                 # 全部测试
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
| 取数通道 | 查证、评估可用。反演（接遥感 embedding）未接入 |
| 按栅格求和的科目 | 土壤保持（RS-2）、防风固沙（RS-11）需要栅格数据，目前只返回符号结果 |
| 按明细求和的科目 | 作物、景区、道路等明细，需先用 `set_index_members` 登记清单，再逐项取数 |
| 未做 | 任务图（关系图）视图、需求说明书中的 REST 接口、导出、登录与角色 |
| 待业务方确认 | `gep_core/kb/OPEN_QUESTIONS.md`，其中 DB11 表 C.2 的 CN 值和 DB11 公式 B.26 的量级会直接影响结果 |
