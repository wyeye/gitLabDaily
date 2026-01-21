# GitLab 提交报告生成器

一个简单的 Python GUI 工具：输入 GitLab 账号/密码或访问令牌、时间范围与大模型配置，自动拉取该账号在所有项目的提交记录，并按项目生成报告。

英文版： [README.md](README.md)

## 功能
- 支持 GitLab 账号密码或个人访问令牌
- 支持自建 GitLab（可配置 Base URL）
- 按时间范围拉取提交记录
- 调用 OpenAI 兼容接口生成中文报告
- 自动保存 Markdown 报告
- 支持日报/周报/自定义模板
- 可选全分支统计

## 环境要求
- Python 3.9+

## 安装依赖
```bash
pip install -r requirements.txt
```

## 运行
```bash
python app.py
```

## 使用说明
1. 输入 GitLab 地址、账号、密码/Token。
2. 输入开始日期和结束日期（YYYY-MM-DD）。
3. 配置大模型的 Base URL、API Key、模型名称等信息。
4. 选择“报告类型”（日报/周报/自定义），将自动替换系统提示词。
5. 勾选“所有分支”可覆盖非主分支提交。
6. 勾选“读取代码”可将提交 diff 作为额外上下文（可能更慢）。
7. 调整“读取代码提交数上限 / 每条 diff 字符上限”以控制上下文大小。
8. 如需排查“无提交记录”，可勾选/取消“仅本人提交”，或填写作者关键字（提交作者的名字/邮箱/别名）。
9. 点击“开始生成报告”。
10. 点击“保存配置”将当前配置保存到 `config.json`，下次打开自动加载。

## 打包成 EXE（Windows）
安装 PyInstaller 并打包 GUI 程序：
```bash
pip install pyinstaller
pyinstaller --onefile --noconsole app.py
```
生成的 exe 位于 `dist/` 目录。

## 注意事项
- GitLab 如果开启 2FA，建议使用个人访问令牌（Token）。
- 默认使用 OpenAI 兼容接口：`{Base URL}/v1/chat/completions`。
- 报告默认保存到 `reports/` 目录下，可在界面中修改保存路径。
- `config.json` 包含密钥信息，请妥善保管，避免提交到代码仓库。
- Git 提交作者取自本地 git 配置的 name/email，可能与 GitLab 用户名不同。
