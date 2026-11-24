# 企业经营数据分析平台

当前版本0.2.0，需求基线在docs目录。已实现本地登录、企业与角色隔离、Excel/CSV预览、可编辑字段映射、老板审批、字段模板以及独立批次入库。

## 直接体验
双击run-local.cmd。启动器会验证代码指纹，旧服务占用8000时选择8001至8010中的可用端口；使用本次自动打开的地址。页脚应为0.2.0。测试密码在.local/demo-accounts.json，仅存在本机、不进入Git。

员工employee-a上传→核对工作表和表头→编辑字段映射并填写业务含义→提交审批；老板owner-a登录→字段审批→确认该版本并保存模板→输入需排除的合计行或备注行号→按映射入库。老板也可上传并审批本人批次。

可点击DeepSeek按钮，在确认只发送字段名后取得建议；不发送数据行。调用需要有效密钥、模型ID和网络，真实服务尚未完成集成验证，失败可手动映射。密钥保存在Git忽略的.env，禁止写入代码。

## 开发命令
```powershell
python -m venv --system-site-packages .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m scripts.init_demo
.\scripts\start.ps1
```
安装临时目录若含特殊符号导致失败，可将当前进程TEMP及TMP设置为项目.local/tmp再安装。虚拟环境已配置的本机无需重新安装。

## 测试
```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'
.\.venv\Scripts\python.exe -m pytest -q
```
本阶段30项测试通过，包含HTTP登录、权限、上传、审批和入库闭环；当前环境已能执行此前受限的HTTP测试。保留NO_SOCKET_TESTS=1供特殊受限环境使用，正常验证不要设置。

## 数据边界
支持.xls、.xlsx、.csv，上限5MB、5000行、100列。原文件和全量解析结果存入.local私有SQLite，预览仅显示20行。正式入库需先老板审批；金额不合法整批拒绝，空值保留空值，合计行需显式排除。相同批次同版本重复提交不重复入库；已提交批次不允许覆盖。

各批次独立保存，跨批次业务去重、追加合并、快照替换、历史更正和汇总尚未实现，不能将重复业务跨文件提交后直接累加。日期当前保留原始语义，单位换算和指标公式审批待后续实现。字段模板按本企业完全相同的列结构匹配。

服务仅监听127.0.0.1。本地开发数据库尚无生产级存储加密、二次验证、备份和完整限流，请用虚构或脱敏数据体验。AI经营报告、支付与企业微信未开放。

## Git
本地main保存已验证基线。数据库、.env、凭据及缓存均忽略，不配置远端或自动推送。变更前阅读AGENTS.md及docs/IMPLEMENTATION.md；提交前执行测试和git diff --check。
