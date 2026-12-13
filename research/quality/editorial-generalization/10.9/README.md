# 单份原件的研究、图形与验收 · 10.9

[从原入口开始](../../../../START_HERE.md)。自动发现目录继续指向同一生产合同。PR 134 的独立实现留作历史对照。新流程吸收其经营诊断、图表选题和证据边界，保留原有逐元勾稽、行业路由、原生双端图形和发布审计。自动评分、第二份账本、第二套 HTML 发布状态均不进入生产。

## 样本及结果

[逐文件哈希、路由与浏览器记录](verification.json) 记录本次本地复验，非盲测。按文件计，16 家、57 个路径、55 个独立 PDF。两处重复不计作独立泛化证据。

| 入口结果 | 文件数 | 交付含义 |
|---|---:|---|
| 工业公司可撰稿 | 38 | 仍需复核原页、附注、反例与视觉 |
| 银行可撰稿 | 1 | 银行业务问题与期间回报 |
| 生成底稿但需补证 | 16 | 比较基础未确认或关键合并数据缺失，停止自动撰稿 |
| 停止 | 2 | 中国人寿半年报需核法定名称，翱捷科技 2024 三季报上期营业利润差额 −0.01 元 |

以仓库根目录为工作目录，按 verification.json 的 intake 列表将每个 path 单独传入下列命令，每份使用独立目录。缺少已登记的历史原件时先运行 research/rebuild-v10/download_originals.py。不得用跳过差额或修改版本提高通过数。

```sh
T=skills/ashare-financial-storytelling/tools
python "$T/start_report.py" "$pdf" --work-root "work/replay/$(basename "$pdf" .pdf)"
python -m unittest discover -s "$T" -p test_workbook_integration.py
python -m unittest discover -s "$T" -p test_editorial_decisions.py
python -m unittest discover -s "$T" -p test_statement_extract.py
```

## 成稿与反例

- 源杰科技 2026 年前三季度、华能水电 2026 半年度从原件与既有作者简报重建。按 test_editorial_decisions.py 装配本目录同代码的八问，apply、严格 preflight、生成 HTML，两次生成字节相同。源杰科技不从半年报借产品结构。
- 海康威视用已有复核账本测试三类图。期间归母收益率 9.42%，按未取整的三因子核对。现金转换周期估算 147.19 天，删除应收期初值后停止估算。删除一项上期分部成本后禁用分项毛利图。伪造图形 facts 无法替代表达式。见 test_workbook_integration.py。
- 上述两份重建稿及原有海康威视、招商银行页面共 34 张图。按 scripts/qa_offline_candidate.py 用 Chromium 1440、768、390 和 WebKit 375 检测，共 136 对 SVG 与 PNG 导出核对。另对三类候选图用两种引擎分别测 1040 和 350 像素，均无文本越界、重叠或点标遮挡。候选图未替换正式页面。
- 招商银行、有研新材、江苏银行另做历史档案回放。数据哈希只证明本次输入与输出标识。正式部署、独立人类财经及美术二审、本批以外行业的适配能力均不由本次测试证明。
