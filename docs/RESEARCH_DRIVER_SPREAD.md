# 把“变化了多少”拆成“哪两项在推、哪一项可能推翻它”

对照基线：`5bc9a4b894639e302878c443163ea9384b6d1f43`。不是按代码设计模板；没有以单一光模块公司的现金图代替完整研报。首页、独立 PDF 的底稿、离线正文和新正式候选复用同一归因器，22 篇既有研报不重写、不删减。独立财经与设计二审均未完成，不宣称已超过外部读物。

## 读一张图，不要把三张图相加

1. **原始两期**：披露的具体金额、页码和公司口径。缺上年同期，保留原图，不造同比。
2. **变动归因**：各组成项对净结果的有符号影响。不仅标最大贡献，还定量指出反向项抵消了多少。持平区分「两项都没变」和「两项变动完全抵消」。反向试算固定一项，问另一项到什么值会使净结果与上年相等；它不是预测。
3. **规模还是单位经济性**：当两期分母均为正且经济口径适用时，令 `N=A×r`。规模贡献 `ΔA×(r₁+r₀)/2`，单位贡献 `Δr×(A₁+A₀)/2`；互换先后顺序不改变结论。精确分数相加等于净额变化，图上才作舍入。这是第 2 项的**另一种**解释，不能与第 2 项叠加。
4. **利润到现金**：两张表中经营现金的事实键、金额和物理页码都相同，才连接净利润变动、兑现差额变动及购建付现变动，瀑布终点为购建后现金余量的同比差。没有把末行算两遍；余量不等于可分红现金或股权自由现金流。

银行的每百元收息留下净额的比率**不是**净息差；保险两项服务差额**不是**承保利润；地产合并毛利**不是**签约售价；公允价值损益或利润等可能为负的基数不强算“单位经济性”。事实不足时仍显示来源和下一期观察指标，不虚构量价结构或因果。

## 与外部研究的比较范围

参考 App Economy Insights 的 [Amazon: The CapEx Equation](https://www.appeconomyinsights.com/p/amazon-the-capex-equation)（把再投资与兑现联系起来）及 [TSMC: Not Slowing Down](https://www.appeconomyinsights.com/p/tsmc-not-slowing-down)（核对支持增长论点的分项与替代解释）。借其设问方法，不复制图形。单份法定披露无法回答同业领先、客户采购、资本回报和未来利用率时不填空。这一版的证据是更多可核对的判断，不是图表数量本身。

## 覆盖及可重跑验证

- 19 家 / 22 篇 / 67 组来源问题；56 组配对归因，22 组可双因素拆解（属于前 56），12 个跨表现金图。11 组单期观察不强制比较。原研究文章及归档字节保持不变。
- 代表性原件：海康威视 2026H1、法拉电子 2025FY、源杰科技 20269M、中国人寿 2026H1。保险服务归因可生成，但原正式出版阻断保留。
- 不在现有目录的新公司原件：[汇川技术 2025 三季报](https://static.cninfo.com.cn/finalpage/2025-10-24/1224727210.PDF)，SHA256 `51acead44d399b6fe337c9a01e534370fbeffdd1852e363e7ecba6ec434508b7`。底稿确认营业收入 316.6260646969 亿元（p.9），经营现金流量净额 39.3065905366 亿元（p.11），购建支出 20.7169706221 亿元（p.11）。购建后仍为正的 **18.5896 亿元**，但同比**少了 7.9491 亿元**；不要把余额为正写成改善。扣非缺可比证据，不画该项归因。
- [宁波银行 2025 三季报](https://static.cninfo.com.cn/finalpage/2025-10-28/1224746398.PDF)，SHA256 `08bf46ba96a0a05d9a9da4f372f1618f1bcb7e683cf4eaf366c7d7ec95a6fb4f`。p.12 的 267.16 亿收息减 129.46 亿付息，闭合至 137.70 亿净利息收入，同比增 16.07 亿。仅测试其银行底稿及归因，不宣称已发布或完成人工研究。
- 汇川首跑曾误拒绝标准的季度累计合并利润表表头；修正独立表头识别，仍拒绝母公司口径、联列表及正文提及。离线长文独立 PDF 回读 97 个源格。V2 原用同比规则判断同一份 PDF 的「9M 减单季 Q3」；改为明确声明、严格限定收入项目、分类、表头、同年、单位、减号的跨期间划分。其他混期计算仍拒绝。同份原件完整走完 `--deliver --formal` 并通过 Chromium/WebKit 浏览器验收，生成的是待审正式候选，不是自动准予新公司上线。
- Chromium：1440/768/390；WebKit：375。逐页检查所有问题和可用的归因/跨表切换、直接链接、原图符号比例与横向溢出。移动端非真机。机器检查不替代对商业归因、版式及同业质量的独立人工判断。

```sh
python site/portal_builder.py --out public
python -m unittest discover -s site -p test_portal.py
python -m unittest discover -s skills/ashare-financial-storytelling/tools -p 'test_*.py'
python -m unittest discover -s research/shared -p 'test_*.py'
python site/qa_portal.py --out /tmp/driver-qa
python skills/ashare-financial-storytelling/tools/start_report.py ORIGINAL.pdf --work-root work/fresh
# 选用支持完整交付的原始 PDF；目录须为空。使用原版浏览器及中文字体。
python skills/ashare-financial-storytelling/tools/start_report.py ORIGINAL.pdf --deliver --formal --work-root work/fresh-formal
```

完整共享测试含四份归档大 PDF；其下载网址与固定 SHA 见 `.github/workflows/verify-v10-sankey-research.yml`。不提交本地下载、个人数据或未审核候选到正式目录。本页记录构建时状态，不以 PR、分支、截图或单次预览代替正式域名的核验。
