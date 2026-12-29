# Codex Len

在本机查看 Codex 的用户输入、上下文组成和 token 用量。点击色条、用量或事件可定位到原始 JSONL 文件、行号和字段。

## macOS 启动

需要 Python 3.9+。启动脚本自动创建 `.venv`，读取压缩日志时安装 `zstandard`。只有三次真实实验需要登录 Codex CLI。

```bash
cd ~/Documents/github/codex_len
bash start.command live --project ../Ray_tracer_bull
```

浏览器自动打开 http://127.0.0.1:8765 。在同一项目发一条 Codex 消息，面板每秒检查一次。按 Ctrl+C 停止。

## 常用命令

| 目的 | 命令 |
|---|---|
| 离线回放三步 Python 实验 | `bash start.command demo` |
| 运行三次 Codex 并对比，消耗额度 | `bash start.command experiment` |
| 查看全部本地会话，默认隐藏输入 | `bash start.command live --all` |
| 查看之前的实验 | `bash start.command live --batch runs/批次名` |
| 运行测试 | `.venv/bin/python -m unittest discover -s tests` |

实验依次读取 main.py、执行 test-skill、修改并测试 main.py。每次从同一份副本开始，原始 CLI 输出在 `runs/`。匹配到 thread ID 后优先显示对应的会话日志。

## 验证与排错

- 没有数据时检查 `~/.codex/sessions` 或 `$CODEX_HOME/sessions`。云端聊天未写入本机时，改用实验模式。
- CLI 自动查找 PATH 和 Mac 桌面版。检查登录可运行 `/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex login status`。
- 端口占用时加 `--port 8766`。如压缩日志不可读，运行 `.venv/bin/python -m pip install -r requirements.txt`。
- 组成条按可见字符估算。用量表读取日志，缓存已含在输入中。缺失值显示为横线。压缩文件使用解压后行号。演示前请隐藏原文。
