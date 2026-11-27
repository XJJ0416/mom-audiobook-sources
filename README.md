# 听书云端自动书源管家（Source Hub）

本仓库为妈妈专属听书 App 提供**无人值守的书源聚合、双分区分类与热更新配置**，配合客户端本地的「健康分 + 冷却机制」，让妈妈打开推荐页即可直接收听，无需子女频繁手工修源。

## 目录结构

- `config/upstreams.json`：开源社区长期维护的书源与真人有声书源上游地址列表
- `config/family_picks.json`：子女可随时编辑的「置顶精选推荐书单」与默认题材标签
- `config/tts_rules.json`：热更新 HTTP TTS 规则与小说听书净化正则
- `presets/xfpeiyin_speakers.json`：语音音色参考目录元数据
- `scripts/aggregate_sources.py`：聚合、语法校验、去重并分流产出 `dist/` 文件
- `dist/`：客户端直接拉取的最终产物（`audio_sources.json`、`novel_sources.json`、`manifest.json` 等）

## 安全托管到你自己的 GitHub 仓库（只需 3 步，无需把密码发给任何人）

1. 登录 [GitHub](https://github.com)，右上角 `+` → `New repository`，新建一个仓库（例如 `mom-audiobook-hub`，设为 Public 方便国内 CDN 镜像拉取）。
2. 在本地打开终端进入本目录（`source-hub`），运行以下命令推送（Git 会弹出浏览器 OAuth 登录窗，按提示授权即可）：
   ```bash
   git init -b main
   git add .
   git commit -m "init: source hub"
   git remote add origin https://github.com/<你的用户名>/mom-audiobook-hub.git
   git push -u origin main
   ```
3. 打开仓库页面的 **Actions** 标签页，启用 Workflow 即可每天自动同步更新。

## 平时如何给妈妈推荐新书？

只需在 GitHub 网页上直接编辑 `config/family_picks.json`，往 `audioPicks` 或 `novelPicks` 里加一条书名/作者，然后到 Actions 页点一次 `Run workflow`（或等凌晨自动运行），妈妈下次打开 App 就会自动出现在首页置顶推荐里。
