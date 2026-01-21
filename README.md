# GitLab Commit Report Generator

A simple Python GUI tool: input GitLab credentials or token, date range, and LLM settings to fetch commit history across all projects and generate per-project reports.

Chinese version: [README_CN.md](README_CN.md)

## Features
- Supports GitLab username/password or personal access token
- Works with self-hosted GitLab (configurable Base URL)
- Fetches commits by date range
- Generates Chinese reports using OpenAI-compatible APIs
- Saves reports as Markdown
- Supports report templates (daily/weekly/custom)
- Optional all-branches mode

## Requirements
- Python 3.9+

## Install
```bash
pip install -r requirements.txt
```

## Run
```bash
python app.py
```

## Usage
1. Enter GitLab Base URL, username, and password/token.
2. Enter start and end dates (YYYY-MM-DD).
3. Configure LLM Base URL, API Key, and model.
4. Choose report type (Daily/Weekly/Custom) to auto-fill the system prompt.
5. Enable “All branches” to include non-default branches.
6. Enable “Read code” to include commit diffs as extra context (may be slower).
7. Adjust “Max diff commits” / “Max diff chars” to control how much code context is sent.
8. If commits are missing, toggle “Only my commits” or add author keywords (name/email/alias).
9. Click “Generate Report”.
10. Click “Save Config” to store settings in `config.json` (auto-loaded on next launch).

## Build EXE (Windows)
Install PyInstaller and build a GUI executable:
```bash
pip install pyinstaller
pyinstaller --onefile --noconsole app.py
```
The exe will be in the `dist/` folder.

## Notes
- If GitLab uses 2FA, use a personal access token.
- OpenAI-compatible endpoint: `{Base URL}/v1/chat/completions`.
- Reports are saved to `reports/` by default.
- `config.json` contains secrets; do not commit it to git.
- Git author name/email may differ from GitLab username.
