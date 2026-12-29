# 2026-12-26 · 目录图解与行业分析

基线 [bb11b87](https://github.com/kobolibra/financials/commit/bb11b873bc13a7a55c255763276f795a7363702c)。19 家、12 个行业、22 篇，保留原有独立报告网址与 HTML。公开目录曾停在 17 家，现与首页一起从同一个目录生成。

## 阅读与核对

在公司研究中按行业、期间和空格分隔的关键词筛选。标题进入原文，图解打开该公司该期。报告链接、图解选项和筛选可通过网址保留。三季报图解取前三季度累计，单季指标由目录另标。图解两期各科目共用含零的线性标尺。展开计算查看原始元值和物理页。图中亿元值独立舍入，复算使用原值。

本次编译 67 组，56 组可比较。其余只展示本期。上期缺一项即禁止分项同比与情景推演。两项相减时，第一项按本期减上期，第二项反向，合计必须等于差额变化。各情景只固定一项。净利息收入还要逐期与报表净额闭合。含财务公司的集团须先区分资金来源，目录不将其经营现金用于一般企业的现金转换诊断。

分项仅在当期有完整同维度分区并核对合并收入和成本时显示。7 篇通过此项。分项同比要求两期分别闭合。例如本期和上期某分项的收入、成本若等额多计，毛利不变，复核仍须拒绝受影响的分解。

## 研究边界

分析底稿继续使用原有三表账本。银行收付息、一般企业的利润现金差、再投资余量、归母扣非差额和毛利复用同一计算模块。新增保险、证券和地产的有限研究题，不开放未通过正式审核的出版路径。保险服务收支不含分保和投资，证券两项合计不等于自营利润，地产合并毛利不等于开发分部毛利。券商与地产专项公式同时用合成数据和原件回放验证，未完成新公司原件到正式出版的验证。

旧光通信与 V10 通过目录指定历史账本，其余读取来源档案。旧页码账本不等同于本轮逐格重验。中际旭创原件第 139 页一元列差、翱捷科技镜像等价性及应收分母分歧继续按原报告保留。独立人类财经与视觉复核 NOT_CHECKED。

## 可重复验收

在仓库根目录使用未优化的 Python。共享套件需要历史 PDF，下载程序核对 SHA。浏览器使用 Playwright、中文字体和 Chromium、WebKit。可用 CHROMIUM_PATH 和 WEBKIT_PATH 指定可执行文件。

```sh
python research/rebuild-v10/download_originals.py
python -m unittest discover -s research/shared
python -m unittest discover -s skills/ashare-financial-storytelling/tools
python site/portal_builder.py --out public
python -m unittest discover -s site
python scripts/check_handoff.py
python scripts/check_release_contract.py
python scripts/check_pr35_quality_handoff.py
python site/qa_portal.py --out /tmp/local
python site/qa_portal.py --out /tmp/live --url https://financials-in-visuals.pages.dev/
```

四视口本地检查通过，范围为首页 1440、768、390 Chromium 和 375 WebKit，逐题检验标尺、正负方向、金额公式、横向溢出及路由，另测空结果和跨期过滤。该检查不能替代各篇完整图形复核。生产状态须在合并后另查本次提交的部署与实际返回字节。


## 30 份原件回放

首次针对行业做原件检查时发现，地产存货以在建、已完工或拟开发产品列示时未触发专用门禁。双重上市的五位港股代码与下一行序号拼接、封面只有简称及繁体年报短标题也会阻断身份识别。这些样本已用于修复，不能算盲测。

[回归结果](../research/quality/sector-workbooks-20261226.json)按文档 SHA、代码和期间记录。18 家公司 30 份历史原件，未传公司名称或代码参数，30 份完成底稿。87 组有本期值，其中 63 组有比较值。13 份保留出版阻断。中信证券、中国人寿及万科的年报和中报分别走证券、保险、待确认的地产研究逻辑。招商银行中报利息收支对上披露净额。底稿通过不授予任何新报告上线资格。

FIN-6 复跑见[新回执](../research/quality/sector-workbooks-20261226-fin6.json)，上一版保留为历史。同一 30 份原件，96 组有本期值，其中 68 组有比较值，出版阻断由 13 份降为 6 份。美的、三一、茅台的财务公司经营现金行逐行闭合后剔除，现金检验改用剔除后经营现金，剔除额写入底稿。天孚通信与海尔智家年报、三一重工年报与三季报的摘要表比较期列可逐元对上合并报表（含“调整后”列），三项主要指标比较基础得到核验；其余指标仍按重述待核处理，不做同比。剩余 6 份为证券、保险和地产，只出研究底稿与未披露清单，不放行出版。

在新的空工作目录复跑，再验证数值、原件页、逐项影响和限制状态。

```sh
python scripts/restore_probe_originals.py --out work/restored-probe
for f in work/restored-probe/*_original.pdf
do
    python skills/ashare-financial-storytelling/tools/start_report.py "$f" --work-root work/lens-regression
done
python scripts/check_sector_replay.py work/lens-regression
```
