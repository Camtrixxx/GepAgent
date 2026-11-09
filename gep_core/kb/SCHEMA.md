# 知识库格式（kb/）

```
kb/
  meta.yaml            参数类别、生态系统类型、地区层级、共享参数键、科目登记表
  subjects/<CODE>.yaml 每个科目一个文件
  tables/<id>.yaml     标准附录中的参考值表（GB/T 表 C.x、DB11 附录 E 等）
  docs/*.txt           两份标准全文快照（NFKC 规范化），查证时逐字定位原文用
  pages/               标准逐页 PNG 与文本层，仅供人工核对公式
```

## subjects/<CODE>.yaml

```yaml
code: RS-5                 # 本系统科目码，见 meta.yaml subjects
name: 气候调节
group: 调节服务             # 物质产品 | 调节服务 | 文化服务
spec_code: RS-5            # 需求说明书 V3.1 科目码；无对应写 null
standards:                 # 两部标准中的章节；不适用写 null
  GB: "A.11"
  DB11: "B.1.9, B.2.9"
definition: >-             # 指标内涵，转述标准原文
applicable_types: [森林, 灌丛, 草地, 农田, 湿地, 城市]   # 标准表 3 / DB11 表 1
notes: []                  # 口径差异、需求说明书与标准不一致处、易错点
methods:
  - id: db11               # 方法 id，同科目内唯一
    name: 蒸散耗能法（DB11/T 2059-2022）
    standard: "DB11/T 2059-2022 B.1.9 公式 B.22～B.24；B.2.9 公式 B.45"
    default_for: [北京]     # 哪些地区默认用该方法；GB 方法写 [全国]
    priority_note: ""      # 标准对方法优先级的说明，如“优先采用方法 1”
    index_sets:            # 公式中求和下标的取值集合
      i: [森林, 灌丛, 草地, 农田, 湿地, 城市]
    params:
      EPP:
        name: 单位面积植被蒸腾消耗热量
        symbol: "EPP_i"            # 标准中的原始符号
        unit: "kJ/(m²·d)"
        category: vegetation       # 见 meta.yaml categories
        index: i                   # 按下标 i 分列；二维写 [i, j]；标量省略
        shared_key: null           # 跨科目共用的参数键（见 meta.yaml shared_keys），否则省略
        source_hint: "市生态环境部门，低频更新(5年)"   # 标准数据清单（GB 表 B.2/B.3、DB11 附录 D）
        refs:                      # 标准给出的参考值；没有就省略
          - {value: 0.577, scope: 北京, source: "DB11/T 2059-2022 E.8", table: null}
        table: null                # 参考值在 tables/ 里的表 id，如 GB_C22
        derive: null               # 由其他量推算时写推算公式说明（文字）
    calc:                          # 按顺序计算；expr 语法见下
      - {id: Ept, expr: "sum_i(EPP[i]*S[i]*D*10**6/(3600*r))", unit: kWh/a, ref: "B.23"}
      - {id: Ewe, expr: "Ewt*rho_w*q*10**3/(3600*r) + Ewh*y", unit: kWh/a, ref: "B.24"}
      - {id: Ett, expr: "Ept + Ewe", unit: kWh/a, ref: "B.22"}
      - {id: Vtt, expr: "Ett*Pe", unit: 元/a, ref: "B.45"}
    physical: Ett                  # 实物量结果对应的 calc id
    value: Vtt                     # 价值量结果对应的 calc id（元/a）
```

### expr 语法

- 标量参数直接写名字：`D`、`r`。
- 分列参数写 `X[i]`，二维写 `X[i,j]`，下标必须是 index_sets 里的字母。
- 求和：`sum_i(...)`，对 index_sets.i 的每个成员展开；可以嵌套 `sum_i(sum_j(...))`。
- 可引用前面 calc 的 id。
- 可用函数：`log`、`log10`、`exp`、`sqrt`、`Min`、`Max`、`Abs`；分段用 `Piecewise((a, cond), (b, True))`。
- 百分数参数在公式里按标准原文处理：标准写“%”且公式直接相乘时，在 expr 里显式写 `/100`，并在 notes 里说明。

## tables/<id>.yaml

```yaml
id: GB_C22
title: 各省、自治区、直辖市水面蒸发折算系数
source: "GB/T 46869-2025 表 C.22"
page: 66                      # PDF 页码
unit: "1"
used_by: [RS-5.k_evap]        # 哪些科目参数会用到
columns: [省份, 折算系数]
rows:
  - [全国平均, 0.618]
  - [北京, 0.577]
notes: []
```

数值逐格照抄，不得推算或补全；看不清的格子写 null 并在 notes 里注明页码。
