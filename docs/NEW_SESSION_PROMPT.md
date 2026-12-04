# 开新 ChatGPT 对话时的启动指令（可直接复制）

现行执行合同以 main 上 `SKILL.md` 的 Contract version 为准（2026-12-04 为 10.8.0）。**新公司先读 Playbook 10 交付蓝图，再执行 Playbook 09 自主研究/视觉审美返工流程**，用原始 PDF 和当前目录自己识别有证据的重要研究问题，对照两份成熟同库作品的实际桌面/手机截图，生成并修完逐图审稿清单。CI 源数学、浏览器和部署通过不是顶级研究或审美认证。v9 和历史 PR35 的“十一家”或迁移结论均是过去快照，今天只以 main、当前 catalog、现时原件和 SHA 为准。



**新会话执行顺序**：完整读取当前 Skill/Playbook 09、现行原件、两份同领域同库对照；主动把原件支持的毛利、费用、分部、现金与资本质量逐项核对并编成研究后再设计；从真实四视口/每图截图发现自己应修的审美缺口，不要求用户替你逐项排查。PR35 相关历史仅在核对当时版本时读取，不再用于今天的真实发布判断。独立专家二审仍 NOT_CHECKED。



请继续我的 **Financials in Visuals** 项目。GitHub 真实工作仓库：

https://github.com/kobolibra/financials

**在任何分析、编码、展示或发布前，必须通过 GitHub 连接或者网页访问，逐个实际读取 main 分支这些文件；不能凭对话记忆猜测已经读过：**

1. `START_HERE.md`
2. `project-status.json` + `PROJECT_STATE.md`（只采用现行状态，不要被历史 archive 的旧 “latest v9” 误导）
3. `AGENTS.md` + `docs/HANDOFF_PROTOCOL.md` + `docs/REPORT_RELEASE_CHECKLIST.md`
4. `skills/ashare-financial-storytelling/SKILL.md` **全文**
5. 该 Skill 的 `research/01`、`02`、`03`、`04`、`05` **五份全文**
6. `site/research_catalog.json`、两份最相关的现时完整公司报告与桌面/手机截图、数据账本、最新 GitHub Actions 和 Cloudflare 实际状态
7. `skills/ashare-financial-storytelling/playbooks/10_DELIVERY_BLUEPRINT.md`、`playbooks/09_SELF_DIRECTED_DELIVERY.md` 和 `research/shared/autonomous_editorial_audit.py`，完成自主缺口识别及返工

**不要假设 `SKILL.md` 已经装成 ChatGPT 全局 Skill。读不了就明确指出；绝不可说“我已经严格按 Skill”但实际上没读。**

我的新任务是：**按照原有完整 Skill 对我提供的这家公司的原始财报进行机构级财务研究、财报拆解、批判性复核与 App Economy Insights 水准的原创可视化出版。**

要求：
- 原始 PDF 完整字节、报告期/币种/合并口径/修订版/SHA 与原始行列、重大附注、三张报表勾稽必须准确；任何未知标为 NOT_CHECKED，不能猜。
- 两条基线并列：深入的公司/行业会计和经营实质研究，以及至少同等重视 AEI/FT 风格的高水平财务信息设计；研究论点和反证先于图表。
- 根据关系选择真财务桑基图（金额严格守恒才画）、带符号瀑布、完整利润/现金/资本/分部/增长/历史图等。不同会计维度不能相加，不能制造“未披露差额”业务；不是简单堆图表。
- 新公司要在**同一个** https://financials-in-visuals.pages.dev/ 公司研究库（公司清单以 `site/research_catalog.json` 为准）添加新的**独立、离线可用的完整 HTML**。不得再次做独立四公司/新版本入口，不得破坏已有报告。
- 强制真实页面截图审查（1440/768/390），尤其中文字体、图形标注、Sankey 尺度/数据源、手机端阅读；测试导航、SVG、源码重新生成、GitHub 和 Cloudflare 公开部署。
- 财务研究审查、原创设计审查和工程/浏览器审查为不同的质量门槛；每项 PASS/FAIL/NOT_CHECKED。不能用“CI PASS”、“图表数量”冒充“顶级研究交付”，也不能假装另一名人类审稿人已经签字。

**开始时只需报告已经实际读取的关键规范、当前真实项目状态和此次财报如何进入既有系统，然后推进真实研究。** 不要让我重新讲述旧对话，也不要用方案和赞美代替作品。

结束前必须按照 `docs/HANDOFF_PROTOCOL.md` 更新长期交接文件；如果某项需继续追查，直接查原始文件完成，不要无谓地把它推给下一次对话。

> **更短的固定使用方式**：若已把 [Project 固定指令](CHATGPT_PROJECT_INSTRUCTIONS.md) 放进 ChatGPT Project settings，今后在**同一 Project 内**直接上传新 PDF 并说“按 Financials in Visuals Skill 分析并发布这家公司”。但每次仍须显式读取 GitHub main；Project 指令不能保证 GitHub 最新文件自动同步。一次性设置流程见 [SETUP_PERSISTENT_CONTEXT.md](SETUP_PERSISTENT_CONTEXT.md)。


**新增 Skill v8.4 质量闭环（所有新对话必读并执行）**：读取 `docs/SKILL_EVOLUTION_PROTOCOL.md` 与 `skills/ashare-financial-storytelling/quality-regressions.json`；先运行 `python scripts/check_release_contract.py` 和 `python scripts/check_handoff.py`，确认新公司的 `research/issuers/<code>/release-gates.json` 对本次原始 PDF/生成网页/逐图源证据一一对应，历史七家豁免不得延伸给未来公司。针对任何新的源会计、视觉或上线错误，先修源头和真实网页，加入可执行反例、更新唯一 Skill 和交接；不允许只有汇报没有复现与回归。
