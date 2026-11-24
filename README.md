# 企业经营数据分析平台

V0.1.0 本地开发骨架，需求基线为docs内V1.0文档。当前实现登录、企业隔离、老板/员工访问控制、CSV/XLS/XLSX结构预览、历史预览与去重、操作记录及离线网页。DeepSeek已指定为后续模型供应商。

## 本机启动
版本0.1.3起，启动器校验当前代码与运行服务是否一致。8000已有旧版本时自动选择8001至8010，不结束旧进程。请使用本次自动打开的新地址，并核对页脚0.1.3；单纯刷新旧端口不能更新旧后端。
最快方式：双击项目根目录的`run-local.cmd`。启动成功后会自动打开浏览器，窗口内显示测试账号与随机密码；保持窗口打开。该入口需在普通本机环境运行，当前受限执行环境仍无法完成HTTP启动验证。

在项目根目录使用PowerShell：
```powershell
python -m venv --system-site-packages .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m scripts.init_demo
.\scripts\start.ps1
```
已有依赖环境下可直接运行前三条中的初始化与启动，不需要下载前端依赖。开发启动时仅绑定127.0.0.1。打开 http://127.0.0.1:8000 。测试凭据在.local/demo-accounts.json，测试用原表在samples/sales.csv。账号为owner-a、employee-a、owner-b，密码随机生成，不在文档或Git中。

## 验证
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```
当前执行环境限制socketpair，已运行的无网络验证为10通过、4项HTTP用例跳过。受限环境可设置`$env:NO_SOCKET_TESTS='1'`；正常本机不设置此变量，执行全部测试。若本机安装的其他pytest插件干扰，可设置`$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD='1'`。此前本机editable安装遇到临时路径含特殊符号的问题，改用项目.local/tmp作为当前进程TEMP和TMP后已安装成功。
接口协议：http://127.0.0.1:8000/openapi.json 。本版本接口路径与V1.0完整接口草案的阶段性差异见docs/IMPLEMENTATION.md。

## 数据与安全边界
SQLite仅用于本地开发，没有生产加密、行级数据库隔离、二次验证和完备限流，不能直接对外发布或上传真实客户敏感数据。Bearer会话只保存在服务进程及浏览器内存中，1小时过期、重启失效。数据库和测试凭据均在.local且被Git忽略。上传原文件仅在内存解析；保存最多20行预览和字段，并非原文件归档或正式业务数据入库。测试样例完全虚构。

上传暂限制5MB、5000行、100列；规则推荐表头与字段，未执行合计行删除和经营计算。用户必须核对结构。不存在自动付款、推送、定时任务或虚构AI报告。

## DeepSeek接口交付
不要把密钥写进仓库。使用本机忽略文件.env配置DEEPSEEK_API_KEY和DEEPSEEK_MODEL；DeepSeekProvider.from_env只读取允许的模型设置，进程环境优先。当前只提交可独立测试的适配器，不从上传接口自动发送客户数据；需下一阶段完成脱敏、授权记录、结构协议及预览确认后再打开。测试使用模拟HTTP响应，不产生费用。DEEPSEEK_ENABLED预留给后续启用流程，当前没有自动外发调用。

## Git工作流
main为已验证基线；新功能用feature/功能名分支。提交前执行测试及git diff --check，再提交。已忽略数据库、.env、凭据和缓存。当前仅本地仓库，无远端；以后指定远端后再设置remote并push。建议提交顺序为文档基线、工程骨架、独立功能，每个提交同步验收状态。

## 旧版XLS
支持真正的.xls工作簿，使用xlrd 2.0.2。公式读取保存结果，不重算；加密文件需先解密。HTML或CSV改后缀不是有效XLS。可用samples/sales_legacy.xls选择工作表销售试用。升级后重启run-local.cmd并刷新页面；新环境按pyproject.toml安装依赖。
