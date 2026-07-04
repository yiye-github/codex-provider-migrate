# codex-provider-migrate
用户不同provider之间会话迁移

## 本地工具

迁移 Codex 会话 provider：同步修改 `~/.codex/sessions` 中
`session_meta.payload.model_provider`，以及 `~/.codex/state_5.sqlite` /
`~/.codex/sqlite/state_5.sqlite` 中 `threads.model_provider` 的索引记录。

常用命令：

```bash
# 查看当前有哪些 provider，以及各自会话数量
python3 scripts/migrate_codex_provider_sessions.py --list-providers

# 只统计 custom -> 当前 ~/.codex/config.toml 的 model_provider，不写入
python3 scripts/migrate_codex_provider_sessions.py

# 确认后写入 custom -> 当前 provider
python3 scripts/migrate_codex_provider_sessions.py --apply

# 任意 provider A -> B，只统计不写入
python3 scripts/migrate_codex_provider_sessions.py --from-provider A --to-provider B

# 任意 provider A -> B，确认写入
python3 scripts/migrate_codex_provider_sessions.py --from-provider A --to-provider B --apply
```

参数说明：

- `--from-provider NAME`：要找回的旧 provider，默认是 `custom`。
- `--to-provider NAME`：迁移到的新 provider；不填时读取 `~/.codex/config.toml`
  里的 `model_provider`。
- `--apply`：真正写入；不加时只是 dry-run 统计。
- `--list-providers`：只列出 JSONL 会话和 SQLite 索引中的 provider 分布。
- `--sessions-dir PATH`：指定 Codex JSONL 会话目录，默认 `~/.codex/sessions`。
- `--state-db PATH`：指定 Codex SQLite 索引库，可重复填写；默认检查
  `~/.codex/state_5.sqlite` 和 `~/.codex/sqlite/state_5.sqlite`。
- `--config PATH`：指定 Codex 配置文件，默认 `~/.codex/config.toml`。

写入时会自动备份被修改的 `.jsonl` 和 `.sqlite` 文件，备份文件后缀为
`.bak`、`.bak.1` 等。