# Skill 10.7 单原件到成稿复验

基线提交 `c40829c558d50befa20279cafecf8c1397a76014`。源杰旧版冷启动只生成四项候选，既没有在通用入口读入单季营收，也没有读出只有同比增幅、缺少上年同期金额的季报表内扣非归母。此前的发布个案已在专用清单修好。华能水电的本期合并利润表可独立勾稽，但比较期信用减值栏为空，旧全链编译会因此退出。两起故障的共同影响是把原件已经能解释的经济关系留在正文之外。

| 原件 | 复验角色 | 实际出稿 |
|---|---|---|
| 源杰科技 2026 三季报，13 页 | 生产事件回归，单原件起步 | 两个收入时段汇入累计利润主图，跟踪毛利贡献、现金购建缺口、营运资本和扣非 |
| 华能水电 2026 半年报，228 页 | 此前只完成技术探针，本轮从原件完成编稿 | 比较电量、结算说明与量化毛利桥，拆折旧和应收对现金的不同影响，保留本期独立闭合的利润主图 |
| 招商银行 2026 一季报 | 银行通路原件探针 | 核实净收入利润桑基和跨两期的归母归因桥候选。既有银行正式稿继续走原有发布及浏览器流程 |
| 天孚通信 2026 三季报 | 列位对抗样本 | 回读窄栏折行的真实单季收入。重述比较基准仍须另外完成，当前期源格识别没有授权比较期写作 |

两份成稿均用同一归档原件重新编译并进行四视口全图复验，各七图、合计五十六次真实 SVG 导出。按当前 HTML、原件与图证完成逐图作者复核，两份档案的严格审稿各核对六种来源关系。读图、来源与会计的核查与独立专业评审分别登记。此复验覆盖光通信与水电的一般企业报表，以及银行技术路径。保险、券商和地产的单 PDF 成稿能力、独立盲评、第二位人为审稿仍未建立。

## 复跑

在仓库根目录使用 `pymupdf`、Chromium、WebKit 和 Noto CJK 字体。以下示例使用水电原件，替换参数即可运行源杰版本。测试会重跑两个 PDF 从入库到编辑编译的路径，并修改真实操作数验证错列和桥段遗漏会失败。

```bash
python -m unittest discover -s skills/ashare-financial-storytelling/tools -p test_editorial_decisions.py

export FINANCIALS_DOSSIER_ROOT=work/10-7-candidate
tools=skills/ashare-financial-storytelling/tools
examples=research/quality/editorial-generalization/10.7
code=600025
period=2026H1
dossier="$FINANCIALS_DOSSIER_ROOT/$code/$period"
python "$tools/start_report.py" research/quality/historical-peer-evidence/600025_2026H1.pdf \
  --short 华能水电 --work-root "$FINANCIALS_DOSSIER_ROOT"
cp "$examples/$code/"{research-brief,v2-draft}.json "$dossier/"
python "$tools/v2_builder.py" apply --code "$code" --period "$period"
python "$tools/fin_intake.py" preflight --code "$code" --period "$period" --require-research-evidence
python research/shared/source_publication.py "$dossier" "$dossier/report.html"
python scripts/qa_offline_candidate.py "$dossier/report.html" --out "$dossier/chromium"
python scripts/qa_offline_candidate.py "$dossier/report.html" --engine webkit --out "$dossier/webkit"
python research/shared/autonomous_editorial_audit.py --dossier "$dossier" \
  --html "$dossier/report.html" --out "$dossier/audit.json" \
  --review-template "$dossier/review-tasks.json"
```

源杰科技替换为 `code=688498`、`period=20269M` 和 `research/issuers/688498/source/688498_20269M_complete_original.pdf`。去除或伪造源格、修改文章后沿用旧图证、在实际桥里删除科目但在元数据补写科目，都需要重新通过审核。报告出具人按当前图证在档案内填写作者自评及现时对标后，使用 `--strict` 检查。两份样本的证据指纹、具体首屏和图序决策见 [verification.json](verification.json)。

将对应样本目录的 `editorial-self-review.json` 同时复制到档案可复验作者审稿。在同一环境依据图证运行 `--strict`。更换渲染版本或字体时更新当前证据并重新完成作者复核。
