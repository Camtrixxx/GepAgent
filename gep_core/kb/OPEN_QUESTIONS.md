# 知识库待确认问题

Issues found while transcribing the two standards, which only the business side or the authors can settle. Each entry is tagged with its location (standard, PDF page).

| # | Subject | Problem | Location | Current handling |
|---|---|---|---|---|
| 1 | RS-1 | **CN values in 表 C.2 are decimals between 0 and 1**, but formula C.21 `S = 25400/CN − 254` needs the usual 0–100 curve number. Using the table as printed gives S ≈ 52 663 mm at CN = 0.48, and the 湿地 rows (CN = 0) divide by zero. Most likely the table is CN/100. Checked against the page image: the table really prints these numbers. | DB11 p28 | Transcribed as printed. db11_m1 is not computable until this is confirmed. |
| 2 | RS-1 | Runoff coefficient: DB11 E.2 and GB C.1 use % (0–100), but DB11 表 D.1 says dimensionless [0,1]. | DB11 p31/p37, GB p52 | Treated as %; the formula divides by 100. |
| 3 | RS-1 | C.20 gives daily runoff, and the text does not say to sum it over the year. | DB11 p27-28 | Assumed an annual sum. |
| 4 | RS-1 | The ×60 coefficient in C.24 has no stated unit. | DB11 p28 | Transcribed as printed. |
| 5 | MP-7 | GB 表 7 lists the value indicator for 其他物质产品 as "产量"; it is probably a misprint for 产值. | GB p? | Recorded in notes. |
| 6 | RS-1 | Neither standard gives values for the reservoir depreciation rate or unit operating cost (Cwe, Pwe, Dr). GB cites NB/T 10857-2021 in A.2 and SL 654-2014 in A.6. | GB p23-24 | Must be obtained from source. |
| 7 | CS-4 | DB11 formula F.12 has no γ, but its symbol list defines γ and main formula B.51 includes γ. | DB11 p45 | Transcribed as printed (no γ). |
| 8 | CS-1/CS-4 | Neither standard gives a recommended value for γ (value range (0, 1]). JR has no unit or source. | DB11 p22-23, p44 | Must be obtained by survey or literature. |
| 9 | CS-2 | F.15/F.16 mix 万元 and 元 without converting. P_l is written as 元/a but by dimension should be 元/晚; RP_l is written as m²/a but should be 元/m². | DB11 p48, p51 | expr adds ×10⁴; units recorded in notes. |
| 10 | CS-1 | The dimensions of F.2 do not close. | DB11 p41 | Transcribed as printed. |
| 11 | CS-2/CS-4 | GB 表 3 marks only 城市, while the DB11 body lists six ecosystem types. | GB p7, DB11 p9 | applicable_types = [城市]. |
| 12 | RS-10 | A.70 prints Q = Σ(Y_i × D_i), but Q is in kg/a, Y in t/a and D in %. The formula omits the /100 and ×10³ conversions. | GB p42 | Checked against the page image. expr adds /100 × 10³ from the units. |
| 13 | RS-7/RS-8 | GB's method numbering means opposite things in A.9 and A.10. A.9.1.2 a)/b) write "排放量" while the lead sentence says concentration. GB cites "表 D.9 / D.12", which are actually C.9 / C.12. | GB p36-38 | Read as concentration; ids keep GB's numbering. |
| 14 | RS-8 | The 总氮 row in DB11 表 E.6 matches the 氨氮 row in GB C.12 exactly, so it may be mislabelled. GB C.12 has no 总氮/总磷 limits. Neither standard says how to choose a method when some pollutants exceed the limit and others don't. | DB11 p39, GB p58 | Transcribed as printed. |
| 15 | RS-9 | Noise units differ: GB has NA in dB/km and Q in dB; DB11 has NA in dB and Q in dB·km. Neither gives a D_NA value. GB 表 3 lists only 城市 (optional). | GB p41, DB11 p17 | Each method uses its own standard's units. |
| 16 | RS-11 | **B.26 prints ×10⁻³** (checked against the page image). If S is in kg/m² and A in km², converting to t needs ×10³, a factor of 10⁶ different. Q_L/Q_P are listed in kg/m but are used as lengths in z/Q. No value is given for the maximum erosion distance z. | DB11 p18 | Transcribed as printed. Confirm before computing. |
| 17 | RS-11 | GB A.11 gives no conversion factor from kg/m·km² to t/a. GB A.12 writes Vsf as 元/t, which should be 元/a. | GB p26-27 | Treated as 元/a. |
| 18 | RS-2 | C.10 defines θ in radians but splits the cases at 9%/18% slope. C.12 gives f as a 0–1 fraction while C.11 uses %. | DB11 p25 | In C.11, f is entered as a % number. |
| 19 | RS-11 | No values are given for a_i in C.34, and it is unclear whether SC is a % or a fraction. In C.27, N_d is used for two different quantities. | DB11 p28-30 | Recorded in notes. |
| 20 | RS-6 | The standards don't say whether lake storage A^1.128 is applied lake by lake or to the total lake area. GB 表 3 marks 灌丛 and 草地 "—", but 表 C.5 gives runoff equations for both. No runoff equations for 旱田园地 or 城市绿地. | GB p7/p55, DB11 p13 | Single scalar, transcribed as printed. |
| 21 | RS-2/RS-11 | Both standards sum over accounting units (grid cells or patches), not ecosystem types, so these subjects can only be computed from gridded data. They currently return symbolic results. | — | Open index set. |
| 22 | RS-3 | GB 表 C.17 (灌丛土壤/植被固碳速率比) has all 26 values identical to C.16 (森林); the page image confirms this. | GB p62-63 | Transcribed as printed. |
| 23 | RS-3 | The mangrove rate in C.17 is 1.39 tC/(hm²·a), while C.19 gives 444.27 gC/(m²·a). The standard doesn't say which to use. | GB p60, p64 | Both kept. |
| 24 | RS-3 | The A.37 text says grassland vegetation carbon is not counted, but the formula keeps GVCSR and gives no value. The agricultural zone coefficients don't say which provinces belong to which zone. | GB p33-34 | Coefficients stored as refs by zone. |
| 25 | RS-3 | DB11 doesn't say how the three farmland cases combine. 表 D.2 lists the straw-to-grain ratio as "%", but it is actually a ratio. The wetland rates are in g C/(m²·a) and need ×0.01. | DB11 p26, p34, p40 | Recorded in notes. |
| 26 | RS-4 | GB A.8.1.3 says the oxygen calculation should use Q_CO2 from the sequestration-rate method, but the RS-3 GB default is the biomass method. | GB p36 | Recorded in notes. |
