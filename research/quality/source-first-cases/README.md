# 两份原件，两个问题，不是两种行业模板

这些是**已修复样本的可重复回归**，不是盲测，不是新公司的全自动投资结论。蓝图与原件指纹、证据索引锁定；换公司、换期、公告更正时先读新原件，不复用旧蓝图与数值。

| 原始公司披露 | 选题及其反证边界 |
|---|---|
| [深南电路，2026 半年报](https://static.cninfo.com.cn/finalpage/2026-08-27/1225512708.PDF) | 印制电路板贡献最多新增收入，却不是毛利率改善最强的业务；封装基板的改善、库存占用、经营净现金与购建要分别检验。不得断言所有库存都有订单，或每笔借款都用于新厂。 |
| [兴业银行，2026 三季报](https://static.cninfo.com.cn/finalpage/2026-10-30/1225643700.PDF) | 投资收益、估值、汇兑应在各自原行及合计层面阅读；终止确认子项不能重复相加。再看信用成本、不同资本口径，不能把期末资本率或不良率当现金流。 |

**重现**：使用仓库已有依赖（PyMuPDF 与已安装的 Playwright Chromium/WebKit）。从上表的公告下载原 PDF。工作目录必须是仓库下一个新的空目录，不能覆盖原始材料。以下相对路径从库根运行：

```bash
case_id=002916-2026H1
url=https://static.cninfo.com.cn/finalpage/2026-08-27/1225512708.PDF
# 第二例改用 case_id=601166-20269M 与上表对应 URL。
python skills/ashare-financial-storytelling/tools/start_report.py "$PDF" \
  --url "$url" --work-root "work/replay-$case_id" --deliver --formal \
  --source-map "research/quality/source-first-cases/$case_id-map.json" \
  --author-plan "research/quality/source-first-cases/$case_id.json"
```

正式候选位于输出目录的 `<公司>/<期>/formal/<公司>/<期>/report.html`，不是外层账本草稿。退出 4 是候选待审，**不是已发布**。独立人类签字与后续陌生原件盲测不能从作者自评或像素校验推导出来。

**迁移决策**：先列重要矛盾和可能相反的解释；原表支持哪一层，就只解释那一层。同口径双期流量可用 `reader_lens` 对照同比，种类/时间/单位/来源不合则拒绝，不把余额累计成流量。若问题直接问某个产品、风险比率或融资行，`evidence_first` 允许作者以前台原表回答，保留合并金额图作补充；列名失配即停。其他发行人并不一定应使用这两个可选部件。未披露分解应写明未知，而非增加新适配器去猜。

**本次验收**：[两份原件/成稿指纹与门禁结果](acceptance.json)；[深南电路逐图作者自查](002916-2026H1-author.json)、[兴业银行逐图作者自查](601166-20269M-author.json)。已在 Chromium 1440/768/390 和 WebKit 375 截图，桌面与手机逐图目检；同业为翱捷科技、源杰科技及招商银行、杭州银行。两份仍只缺正式独立评审凭据；作者自查不能代替独审，两个修复样本不能证明全行业通过。
