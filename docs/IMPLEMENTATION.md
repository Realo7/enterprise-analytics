# 实施状态与技术决策

## 0.5.0 经营报告交付
用户要求持续推进至AI经营报告。本轮补齐数据集、订单编号、日期规范化、元与万元换算、追加去重冲突检查、整表替换及入库前影响预览。整表替换由老板操作，作用于当前数据集，原始批次与报告快照保留。旧批次仍属于default数据集。

大屏与报告共用analytics计算事实。大屏固定五项已支持指标，可调整顺序和名称，保存布局版本，展示每日趋势与数据明细。报告包含概览、亮点与异常、周期对比和建议，每日模式只陈述事实。对比采用前一等长周期及去年同期，缺少前期数据和分母为零时明确呈现。

DeepSeek只接收汇总事实及候选建议，返回结构化行动编号。服务端校验候选范围，程序按事实包渲染全部数值。该方案采用模板、规则、事实包与模型组合，生成范围受当前已支持指标约束。每份报告固化批次、确认版本、数据版本和比较周期。

报告仅老板可访问，每月手动经营报告两次。额度在提交时原子预占，重复请求复用，失败退回，模型失败以明确标识回退事实模板。每日事实和自动报告独立计量。自动周月报默认关闭，可选择授权DeepSeek，本地进程每分钟检查，服务停止期间任务暂停，重新启动后补最近完整周期。任务包含去重与中断恢复。

2026年12月5日DeepSeek真实调用使用虚构汇总事实验证成功。接口端到端测试覆盖入库、权限、布局、报告、配额及自动调度。Edge无头浏览器在本环境启动失败，浏览器视觉及点击验收尚未完成。scripts/verify_report_browser.py提供可复现的独立验收，playwright属于可选测试依赖。演示账号由scripts/seed_report_demo.py创建在独立虚构企业，其密码保存在本机忽略文件。

## 第四阶段 0.4.0
批次提交新增business_key_fields。页面入库时可输入业务键字段，服务端在企业范围内读取既有已提交批次，形成完整业务键的记录参与重复识别，同一新批次内的重复键也会跳过。业务键字段未配置时保留原有独立批次行为。重复判断结果返回skipped_duplicates，原批次和审计记录保留。

当前业务键由字段值直接组成，尚未支持客户自定义复合键表达式、快照替换和历史回滚。金额字段适合作为演示键，真实企业应优先选择订单号、客户编号或业务流水号等稳定标识，后续需要加入标准字段。

## 第三阶段 0.3.0
老板大屏现支持业务日期周期筛选。汇总接口接收start和end参数，统计经过确认并入库的标准记录。周期内没有business_date的记录不纳入指定周期，返回data_revision和period用于前端标识。空周期显示零记录和零金额，保留已提交数据。

跨批次业务键去重、追加与快照替换尚未实现。当前每个提交批次仍是独立事实来源，避免在缺少客户业务主键和周期规则时自动合并。

## 第二阶段 0.2.0
字段映射编辑→待审批版本→老板确认→企业字段模板→独立批次入库已实现。上传会保存原文件BLOB及最多5000行全量解析结果，页面仍仅预览20行；已创建旧预览需重传一次补齐原文件。入库前可明确排除合计及备注行，金额验证失败整批不入库；批次提交事务化，同一版本重复提交不重复记录，更改已入库批次返回冲突。

模板按当前企业及完全一致的列位置和名称匹配，仍需逐批确认业务含义。该阶段确认的是字段含义说明，不是完整指标公式审批。记录按独立批次保存，尚未定义跨文件业务键与统计范围，不计算跨批次汇总，也不支持追加合并、快照替换、历史更正。日期暂保留原值，单位换算尚未开放。员工仅可处理本人上传的批次。

DeepSeek建议入口需点击确认发送字段名，不发送样例行；真实外部调用未验证，失败允许手工映射。服务仍为本地开发配置，原文件未实现生产级加密与备份。数据库新增表以幂等创建升级，保留旧用户与预览。

## 2026年11月25日 旧服务复用修复
用户在页面遇到旧后端的“仅支持.xlsx和.csv；旧.xls请先转换”。当前源码已删除此提示，前端无该校验文本；旧启动器只按健康状态复用服务，使旧进程持续接收上传成为主要原因。受限环境不能访问用户监听进程，未直接取得在线响应。

新启动器核对版本、工作区和代码指纹；旧服务占用8000时在8001至8010启动当前代码。健康接口冻结启动时源码指纹，避免旧进程读取新文件后冒充当前版本。请使用启动器本次自动打开的地址，不沿用旧标签页。

本次24项无网络回归通过，4项HTTP用例因环境限制跳过；新增旧版本服务不复用、当前构建复用、跨工作区拒绝、端口占满及实际.xls上传路由逻辑验证。在线页面仍待本机验证。

## 2026年11月25日 XLS增量
用户追加.xls要求，覆盖V1.0中旧.xls先转换的首期范围建议。后端以xlrd 2.0.2解析实际BIFF/OLE内容，前端允许.xls；HTML或CSV仅改后缀为.xls会被拒绝。日期按工作簿日历转换，公式只读取保存结果，不重算。损坏和加密文件返回可理解的错误，宏不执行。其余导入审批、正式入库与AI状态保持原阶段边界。

开发依赖已包含xlrd；本机共享依赖环境已有2.0.2。更新代码后需重启本地服务并刷新浏览器。samples/sales_legacy.xls为自建虚构样例，可选择工作表“销售”体验多工作表上传。

本次无网络回归19项通过，4项HTTP集成测试因既有socketpair限制跳过。覆盖BIFF8/OLE实际二进制文件、中文、两种日期系统、空值、布尔、错误值、表头及工作表选择、行数上限和错误后缀内容；尚未在浏览器验证上传。

2026-11-24 · V0.1.0。需求文档版本V1.0，软件版本独立管理。

## 当前完成
M1本地基础：FastAPI模块化单体、SQLite初始化迁移、带盐密码哈希、过期Bearer登录、后端租户与角色过滤、审计、私有预览存储。M2起步：CSV/XLSX有界解析、表头建议、字段别名、手工指定工作表和表头行、原始行号、预览记录与重复检查。前端本地静态资源，无外部CDN。

这不是M1生产安全验收完成，也不是M2完整导入闭环。组长权限暂未开放。普通员工目前仅可看本人上传的预览，尚未实现按行裁剪员工业务事实。

## 接口阶段差异
本地直接使用POST /imports/preview，暂未实现V1.0里的uploads分阶段上传、异步任务、字段确认与commit接口。此接口只保存预览，不允许正式入库。GET /dashboard只做老板权限检查和未配置空状态。未实现的业务接口不返回假成功。

## 决策记录
ADR01：先使用本机现有Python和FastAPI，减少安装阻塞；前端用原生HTML/CSS/JS，后续可迁移。ADR02：SQLite只服务本地，生产迁移至支持强制租户隔离的数据库并完成迁移演练。ADR03：用户已确定DeepSeek；模型ID由API交付时确认，不固化旧型号。ADR04：本地范围限制比套餐建议更严格；正式额度由压测确定。

## 下一步
1. 接收DeepSeek账户可用模型和本机密钥配置，完成脱敏输入、授权开关及字段输出校验。
2. 实现字段确认、口径版本及老板审批，保存租户模板。
3. 实现原文件私有归档、业务键和批次版本、正式入库和更正。
4. 再做指标、固定大屏、员工事实、报告，最后接企业微信和支付。
尚未决定的价格抵扣、保留期和额度仍以10决策清单为准，不在代码中默认生效。

## 参考
- https://fastapi.tiangolo.com/tutorial/request-files/
- https://docs.python.org/3/library/sqlite3.html
- https://api-docs.deepseek.com/

外部服务商能力按实施时官方文档核验；已编写适配器仍需真实账户集成测试。

## 本轮验证记录
本机虚拟环境已建立，editable包安装完成。解析、DeepSeek模拟及直接路由权限测试10项通过；4项TestClient HTTP集成用例因执行环境阻止socketpair而跳过，未确认网页可实际监听访问。JS语法、Python编译和Git空白检查通过。

DeepSeek本机密钥已配置在Git忽略的.env，不记录其值。模型暂按官方文档使用deepseek-flash，可在本机调整；尚未发出真实API请求，不能视为密钥有效性或额度验证。上传接口仍不调用模型。

不支持套接字的受限环境可用NO_SOCKET_TESTS=1运行无网络测试；正常本机应去掉该变量运行全部用例。httpx与当前Starlette TestClient组合有弃用提示，待完整HTTP验证后决定切换httpx2或匹配版本，不能以忽略警告替代兼容测试。

## 2026-12-05 生产字段与全屏图表 0.6.0
修复生产源表经过预览后丢失业务字段的问题：扩展规则识别、DeepSeek允许的字段集合、映射模型、数量/百分比校验、入库与生产汇总。原文件日期格式正常，已有解析可正确转换；另补数字日期兼容并尊重工作簿1900/1904日期系统。

大屏采用六指标/六图布局，生产指标和销售指标分开选模板，保留企业/数据集布局版本与权限校验。支持日期、物料筛选及全屏。不同物料与规格的数量不相加；平均单据损耗率按单据算术平均，原表损耗率与数量计算不符会提示。生产报告使用生产事实，百分比和百分点标注清楚。

原有已入库版本不覆盖；解析升级后再次上传创建待审核版本。未入库的同文件预览更新为新解析结果。真实源文件及浏览器截图仅用于私有隔离验收，未加入Git，也未发送模型。100条源记录完整通过API流程，浏览器六图及返回工作台已验证。自动回归覆盖生产映射、数值日期、异种物料隔离、生产报告与布局权限、旧版本重新审核。

## 2026-12-06 大屏弹性布局 0.6.1
底部空白来自画布高度clamp上限250px，以及外层未分配视口剩余高度。改为main/workspace/dashboard/content的Flex高度链，图表区用Grid等分剩余空间；桌面取消固定画布高度，窄屏及短视口采用自然滚动。Canvas按容器实际尺寸及devicePixelRatio重绘，不用位图拉伸；排名图采用横向布局处理长名称。隔离浏览器验证六种分辨率、窗口连续缩放、物料筛选与返回工作台，检查画布非零、桌面页面高度、底部剩余空间、横向溢出及脚本错误。源数据和截图未进入Git。

## 2026-12-06 AI陌生行业方案 0.7.0
新增industry_plans与industry_runs。DeepSeek仅接收源字段名、非空/数值/日期计数、业务说明及严格Schema，输出覆盖来源列的字段定义、最多六个指标和待确认事项。拒绝不存在的来源列、重复编号、未知运算、非数值计算及任意附加字段。老板确认前不可运行，确认记录包含原草稿哈希、确认用户、时间和说明；确认后版本不可修改。模型不执行代码，受支持运算由Decimal计算。

新增AI行业分析页面，支持方案编辑和复用；专属数据集的大屏呈现指标、分组图及确定性公式/数据质量明细。所有入口后端校验老板角色与租户归属；过期登录或切换账户不回填前一用户数据。独立保存每次分析；不自动合并历史批次，不接原周月报。无市场调研、任意公式或每行派生字段落库。真实DeepSeek使用虚构门店数据验证；浏览器验收使用该次真实返回方案作为固定响应，计算核对2张工单、平均实收210元、单位工时收入84元/小时。

## 2026-12-08 老板DeepSeek配置 0.7.1
新增settings/deepseek读取、保存、连接测试及移除接口。后端强制老板角色、按tenant_id隔离。SecretStr接收密钥，手工格式校验及专用验证错误脱敏；返回值仅含掩码/来源/模型/时间。Windows DPAPI使用当前账户及企业标识作为额外熵加密，数据库仅存密文、末4位和无密钥审计记录。移除写入停用状态，阻止静默回退.env。

ContextVar限定单次模型调用的企业上下文，覆盖字段映射、行业方案、手动报告和调度报告；上下文退出恢复。未设置企业配置保留原环境变量模式。连接测试只发送固定消息，不发送客户数据，成功审计不含密钥。网页提供保存、留空保留原Key、测试、移除、退出清空；非Windows网页加密存储返回明确不可用，不降级明文。

回归覆盖员工越权、企业隔离、密钥不回显（含校验错误）、数据库无明文、跨企业解密失败、并发上下文隔离、保留/移除与停用、模型错误脱敏，以及三类AI调用使用企业配置。浏览器验收使用虚构密钥和模拟连接响应，验证保存掩码、重启跨进程解密、退出清空、员工隐藏入口与移除停用，不调用真实客户密钥。

## 2026-12-08 阶段1/2 0.8.0
新增documents/sheet_math模块及document_reviews，捕获有界工作表矩阵和合并区域，支持多层表头展平、公共信息关联、范围/排除/填充/修正、明细与结算分离。公式经AST白名单解释，无eval；仅同表数值、引用、四则运算与SUM矩形范围，限制单元格、节点、递归及累计计算量。校验数量×单价、整单明细合计及含运费应付，筛选部分范围时明确不作为整单对账。

标准映射方案绑定解析版本ID及哈希，后续重新解析不改变已确认方案的数据来源。行业方案绑定解析版本，新增family/version、missing_policy、business_key_fields及数值字段source_unit/scale。行业清洗生成规范值，只在入库时应用一次换算。新增industry_commits与前置影响预览/expected_revision校验，支持追加、快照、幂等、重复识别、业务键冲突拒绝、历史保留。新旧口径或关键解析规则不混算；新口径可绑定当前批准的解析版本。

新增解析/清洗页面、正式行业入库界面、标准CSV导出和HTML口径确认单。所有访问按租户/角色及文件归属校验，确认和正式行业入库仅老板可做。导出内容转义、防CSV公式注入；页面异步结果检查登录身份。原有临时分析兼容保留，阶段3行业报告入口明确未接入，避免空报告。

私有验收用两份单据完整验证12行明细、金额与运费/应付对账、浏览器确认、DS方案、正式入库、大屏、标准明细/确认单下载、版本复制、快照及历史。用户源文件、其数据和截图均不进Git。使用虚构仓库样表的字段及类型计数完成真实DeepSeek新Schema调用，17字段、6指标校验通过；不发送明细值。


## 2026-12-11 Field mapping diagnostics

Field mapping now disables thinking mode explicitly, includes a JSON example and allows 8192 output tokens. It detects blank content and truncated responses before schema validation. The endpoint distinguishes timeouts, network failures, upstream HTTP errors and invalid model output without exposing keys, source values or raw provider errors. Existing tenant isolation and manual approval remain enforced. Mock regression tests cover output failures, safe error messages and absence of automatic proposals. Live provider validation is pending because the execution environment cannot resolve the API host.


## 2026-12-11 Dashboard business views

The dashboard supports automatic, sales and production views. Automatic view follows the latest active import with recognized business fields; sales totals exclude production-only records. Existing summary callers retain their all-record behavior unless they request a profile. The page explains missing business dates and whether date filters exclude those records. Dataset and date filters reset on logout. Mixed-business and undated-record regression tests pass; the socket-restricted suite reports 58 passed and 32 skipped. JavaScript syntax and whitespace checks pass. Live service restart and browser validation remain pending because local socket access is blocked.


## 2026-12-11 本地热更新

启动器默认添加 uvicorn --reload，限定监听 app/scripts 的 Python 文件，并通过 ANALYTICS_DEV_RELOAD=1 启用开发模式。前端每两秒检查源码指纹，等待后端加载新版本后刷新；编辑中的表单和已选文件会先询问，避免自动丢失。开发模式会话以 SHA-256 令牌哈希持久化，继续执行到期、退出撤销及用户启用状态校验；浏览器仅在 sessionStorage 中保存当前标签页令牌，不保存密码。大屏自动刷新恢复数据集、业务视图及日期。普通启动保留内存会话行为且无开发状态接口。关闭启动器时同步停止重载进程组。

验证：Python 回归（受限网络环境跳过 HTTP 测试），前端 Node 回归覆盖等待后端、静态刷新、未保存编辑取消和登录恢复/退出。实际浏览器与服务进程重载验收受当前环境套接字权限限制，需用户首次重启后启用。

## 0.9.0 Team daily reporting

See [trial guide](V0.9-quickstart.md). Additive daily_* tables track dated roles, revisions, releases and explicit owner views. Existing owner/employee authorization remains in effect for legacy APIs. Team releases are immutable snapshots, guarded by a revision and fingerprint inside a write transaction. Local reload now uses scripts.dev_server with graceful worker exit code 75 and relaunch by scripts.run_local instead of socket handoff. Full Python suite passed (97 tests). Local Chromium exercised employee submit, drag-to-release, and owner official totals after a worker reload. Multi-device access and enterprise messaging were not tested or enabled.


## Employee and group leader mapping approval

Team daily reports now link to standard import for non-template spreadsheets. New uploads prompt non-owners to review header names before calling DeepSeek. Manual mapping remains available. Pending proposals are deduplicated per author and batch. Owners see pending requests first, with filenames and account names. Approval does not commit data or submit a daily report. Verified via 98 Python tests and a Chromium exercise using a stubbed model and isolated database.

## 字段审批与经营大屏一键发布

选好文件后点击 DeepSeek 建议字段，自动预览、提取单据明细并仅发送表头及列号。可修改自动填入的标准字段，点击一次提交。老板在字段审批中选择审批通过并生成大屏，前端传 publish=true，后台在同一事务内确认单据、模板、映射与追加入库。失败回滚，可退回重填。兼容旧 API 仅审批的调用。原先缺少指标的已批记录需重提，未自动修改历史数据。

仓储采购视图按采购明细金额统计，排除底部合计与运费，按商品及供应商分组。默认追加至 default 数据集。99 项 Python 测试通过。隔离数据库浏览器测试用真实进货单副本与模拟模型结果核对了 12 条、9495 元，未向模型服务发送原表。团队日报仍独立统计。

## 0.9.0 电销字段映射修复

## 0.9.1 表格联动日报

按业务日期与成员生效记录分组，在同一事务写入已审批批次、daily_imports 来源关联和 daily_entries 版本。手填与导入共用数值及库存冲突校验。已关联批次排除在普通经营汇总和旧报告之外，日报不改写历史快照。默认数据集经营大屏每 15 秒检查团队数据，组长工作台保持 20 秒。未接入团队周月报和企微。详见 V0.9-quickstart.md。

## 已审批模板直接入库

上传页默认启用模板匹配。预览接口本身不写入经营数据，上传按钮另行调用 apply-template。服务端按企业、列号、列名、表头位置、金额单位和单据解析规则验证最新已批模板，复用原映射，跳过模型和重复审批。仅追加到默认数据集。用事务保存自动复用记录、原模板编号、审计和入库结果，不冒用审批人。相同文件内容与工作表不重复追加。已有申请、特殊入库规则、单位变化、单据有人工修正时需复核。表头未变但业务含义变化时，上传人需取消勾选重新送审。

老板打开的普通经营大屏每 15 秒检查最新批次。隔离浏览器已验证员工首次上传、老板审批、组长同格式上传免审、自动刷新及重复上传拦截。测试使用模拟 DeepSeek。

## 自适应公司经营大屏

取消业务视图选择框，当前公司和数据集自动识别已审批记录的指标类型；主视图优先最新已入库的已知业务，同时有其他类型时在同一页独立展示。仅绘制有有效观测的图，必要时显示批次记录数；有真实业务日期才显示日趋势。无标准业务指标的新表可由提交人明确选择基础记录数统计，老板确认后发布，未知字段保留在原文件中，不猜测金额。标准指标映射、审批与数值校验继续生效，行业专属指标仍通过已有 AI 行业分析方案另行审批。大屏渲染不依赖模型调用。

销售大屏对缺少业务日期的已入库明细按员工展示实收、成交金额及记录数柱状对比；有真实日期的数据仍按日展示趋势。混合日期时两组图分开展示，日期筛选继续排除无日期记录。缺失金额以空值保留，不用入库时间代替业务日期，不修改历史批次。

新增客户姓名、通话时长、跟进状态和电销表头别名。模型建议在合法列与标准字段范围内归一化，容许额外属性、字符串列号及缺失确认标志，服务端强制人工确认。已知电销表头可补齐异常 JSON，前端明确区分本地补齐和模型建议。无有效映射的其他表及重复或不存在的列仍报错；未自动提交数据。销售大屏通话次数按通话时长非空行统计，成交笔数按其中成交金额大于零的行统计；未映射金额不推断笔数，不跨表去重。缺业务日期须查看全部日期。审批通过并生成大屏保持原事务入库逻辑。

## 0.9.2 日报大屏与行业推荐

老板打开经营大屏，在团队日报日期旁筛选小组和员工。实时已交按当前有效提交计算，正式组报按上报快照计算。提交进度和迟交提示始终来自实时状态。个人明细中的上次提交只作参考。日报筛选不会改变其他已入库表格的统计。组报更新状态以整组为准。

日报的电销、生产、仓运分别保存指标卡，支持拖动、箭头排序、改名、标准或加宽、移除与恢复。沿用 dashboard_layouts 和版本冲突检查，无需迁移。普通销售和生产表格沿用原布局存储，通话次数和成交笔数仍按数据自动补充。图表位置、采购和行业卡片暂不开放自定义。

AI行业分析新增本地识别。按表头精确匹配电销、生产制造、仓储物流、采购、维修服务，每类至少两个特征，冲突或不足时标为待确认。简单表可直接生成草稿，复杂表头先确认解析。仅对明确单位和白名单内可加字段建议合计，独立单位列或币种列存在时保守省略。按分组和日期推荐图表。老板核对后再确认，沿用原正式入库校验。DeepSeek 仍需单独同意发送范围。以上流程不改变员工上传和已审批模板复用。

验证覆盖日报个人与快照差异、企业隔离、布局版本、无模型本地建议、未知表头和多单位回退。

### 0.9.2 迭代验收

上传未匹配时同时请求 DeepSeek 标准映射和本地行业建议。前者只发送表头，后者不联网。标准业务继续按原规则计算。未映射标准指标时，可在同一申请中确认本地推荐的分类计数和白名单合计。服务端重算并校验建议摘要，老板一次审批后按原模板规则复用。额外指标仅留批准列，按相同方案和日期口径汇总。无法推断时仍需明确确认基础统计，复杂公式另走行业分析。

大屏图表按企业、数据集和区域保存顺序、宽高档位与类型，拖动排序，环形图限非负且总和为正。点击图表查看图表数据，普通业务可分页查看同一业务筛选范围的入库字段和原行号，排除客户联系方式。团队个人明细和行业口径仍用各自的入口。快捷日期筛选用于表格统计，团队日报按独立日期。销售、生产和采购支持部分指标与前一等长期间、上年同期对比，缺少基数或基数为零不显示，绝对变动达到 20% 提示复核。主动打开或刷新当日全部团队大屏并成功渲染时记录已看，后台轮询和自动跳转不计。

回归包括维修表首次审批、复用、无效数值拦截、租户边界、图表配置冲突和日期对比。隔离浏览器验证使用模拟 DeepSeek，未发送真实业务数据。
