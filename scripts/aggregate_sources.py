#!/usr/bin/env python3
"""
云端书源聚合、语法校验与双分区打包脚本。

设计原则（端云分离）：
1. 云端不做跨国机房直接测活正文站点，避免海外 IP 被国内网站封锁造成大面积误杀。
2. 云端仅负责：拉取多路开源书源、校验 JSON 结构与必填字段、过滤明显废源、按 URL 去重、
   严格分流为「真人有声源(type=1)」与「电子书源(type=0)」，并规范化题材标签。
3. 真实可用性由客户端本地网络下的「端侧健康分 + 冷却机制」实时评估。
"""

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
DIST_DIR = ROOT_DIR / "dist"

CATEGORY_KEYWORDS = {
    "年代家庭": ["年代", "家庭", "种田", "家长里短", "婚姻", "婆媳", "生活", "日常"],
    "都市言情": ["言情", "都市", "现代", "甜宠", "总裁", "豪门", "女生", "浪漫", "职场"],
    "历史评书": ["评书", "历史", "单田芳", "袁阔成", "田连元", "刘兰芳", "三国", "清史", "明朝"],
    "悬疑推理": ["悬疑", "推理", "侦探", "破案", "惊悚", "灵异", "盗墓", "刑侦"],
    "相声小品": ["相声", "小品", "郭德纲", "德云社", "戏曲", "曲艺"],
    "经典名著": ["名著", "文学", "散文", "经典", "传记"],
    "穿越重生": ["穿越", "重生", "古言", "宫斗", "宅斗", "古代"],
}

BLOCKED_DOMAINS = (
    "localhost",
    "127.0.0.1",
    "example.com",
)


def fetch_json_from_urls(urls: list[str], timeout: int = 20) -> tuple[Any, str | None]:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SourceHubAggregator/1.0"
    }
    for url in urls:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").lstrip("\ufeff").strip()
                if not raw:
                    continue
                data = json.loads(raw)
                return data, url
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError) as exc:
            print(f"  [WARN] Fetch failed for {url}: {exc}", file=sys.stderr)
    return None, None


def is_valid_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    u = url.strip().lower()
    if not (u.startswith("http://") or u.startswith("https://")):
        return False
    return not any(bad in u for bad in BLOCKED_DOMAINS)


def has_rule_dict(obj: Any, required_keys: tuple[str, ...]) -> bool:
    if not isinstance(obj, dict):
        return False
    return any(bool(str(obj.get(k, "")).strip()) for k in required_keys)


def is_valid_book_source(src: Any) -> bool:
    if not isinstance(src, dict):
        return False
    url = src.get("bookSourceUrl")
    name = src.get("bookSourceName")
    if not is_valid_url(str(url or "")) or not str(name or "").strip():
        return False

    # 排除明确失效/仅作废标记的源
    name_str = str(name)
    group_str = str(src.get("bookSourceGroup") or "")
    if any(tag in name_str for tag in ("失效", "已挂", "停用", "测试专用")):
        return False

    # 至少需要搜索或发现入口，且必须有目录+正文/音频规则
    has_entry = bool(str(src.get("searchUrl") or "").strip()) or bool(str(src.get("exploreUrl") or "").strip())
    has_toc = has_rule_dict(src.get("ruleToc"), ("chapterList", "chapterName", "chapterUrl"))
    has_content = has_rule_dict(src.get("ruleContent"), ("content", "sourceRegex"))
    if not (has_entry and has_toc and has_content):
        return False

    # 跳过纯漫画/图片源 (bookSourceType == 2)
    src_type = src.get("bookSourceType", 0)
    if src_type not in (0, 1):
        return False
    if "漫画" in group_str and src_type != 1:
        return False

    return True


def normalize_categories(src: dict[str, Any], is_audio: bool) -> list[str]:
    text_blob = " ".join([
        str(src.get("bookSourceName") or ""),
        str(src.get("bookSourceGroup") or ""),
        str(src.get("exploreUrl") or "")[:500],
    ])
    matched = []
    for cat, kws in CATEGORY_KEYWORDS.items():
        if any(kw in text_blob for kw in kws):
            matched.append(cat)
    if not matched:
        matched.append("有声小说" if is_audio else "综合精选")
    return matched


def normalize_source(src: dict[str, Any]) -> dict[str, Any]:
    cleaned = dict(src)
    cleaned["bookSourceUrl"] = str(cleaned["bookSourceUrl"]).strip().rstrip("/")
    cleaned["bookSourceName"] = str(cleaned["bookSourceName"]).strip()
    cleaned["enabled"] = True
    cleaned["enabledExplore"] = bool(str(cleaned.get("exploreUrl") or "").strip())
    is_audio = cleaned.get("bookSourceType", 0) == 1
    cats = normalize_categories(cleaned, is_audio)
    # 写入规范化分组，同时保留基础特征便于端侧题材聚合
    cleaned["bookSourceGroup"] = ",".join(cats)
    return cleaned


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Aggregate and validate open-source Legado sources.")
    parser.add_argument("--dry-run", action="store_true", help="Run checks without writing dist files.")
    args = parser.parse_args()

    upstreams_cfg = json.loads((CONFIG_DIR / "upstreams.json").read_text(encoding="utf-8"))
    family_picks = json.loads((CONFIG_DIR / "family_picks.json").read_text(encoding="utf-8"))
    tts_rules = json.loads((CONFIG_DIR / "tts_rules.json").read_text(encoding="utf-8"))

    dedup_audio: dict[str, dict[str, Any]] = {}
    dedup_novel: dict[str, dict[str, Any]] = {}
    dedup_http_tts: dict[str, dict[str, Any]] = {}
    dedup_replace_rules: dict[str, dict[str, Any]] = {}
    upstream_stats = []

    # 预置本地默认 HttpTTS 与听书净化规则
    for item in tts_rules.get("httpTts", []):
        if isinstance(item, dict) and item.get("name") and item.get("url"):
            dedup_http_tts[str(item["name"]).strip()] = item
    for item in tts_rules.get("replaceRules", []):
        if isinstance(item, dict) and item.get("pattern"):
            dedup_replace_rules[str(item["pattern"])] = item

    for upstream in upstreams_cfg.get("upstreams", []):
        uid = upstream["id"]
        print(f"Fetching upstream: {uid} ({upstream['name']})...")
        data, used_url = fetch_json_from_urls(upstream.get("urls", []))
        if not isinstance(data, list):
            print(f"  [WARN] Upstream {uid} returned non-list or failed.", file=sys.stderr)
            upstream_stats.append({"id": uid, "ok": False, "url": None, "rawCount": 0})
            continue

        accepted = 0
        for item in data:
            if not is_valid_book_source(item):
                continue
            norm = normalize_source(item)
            key = norm["bookSourceUrl"]
            if norm.get("bookSourceType", 0) == 1:
                if key not in dedup_audio:
                    dedup_audio[key] = norm
                    accepted += 1
            else:
                if key not in dedup_novel:
                    dedup_novel[key] = norm
                    accepted += 1

        print(f"  [OK] {used_url} -> raw={len(data)}, accepted_new={accepted}")
        upstream_stats.append({"id": uid, "ok": True, "url": used_url, "rawCount": len(data), "accepted": accepted})

    for upstream in upstreams_cfg.get("httpTtsUpstreams", []):
        uid = upstream["id"]
        print(f"Fetching HttpTTS upstream: {uid} ({upstream['name']})...")
        data, used_url = fetch_json_from_urls(upstream.get("urls", []))
        if not isinstance(data, list):
            print(f"  [WARN] HttpTTS upstream {uid} failed.", file=sys.stderr)
            continue
        accepted = 0
        for item in data:
            if isinstance(item, dict) and str(item.get("name") or "").strip() and str(item.get("url") or "").strip():
                k = str(item["name"]).strip()
                if k not in dedup_http_tts:
                    dedup_http_tts[k] = item
                    accepted += 1
        print(f"  [OK] {used_url} -> httpTts accepted_new={accepted}")

    for upstream in upstreams_cfg.get("replaceRuleUpstreams", []):
        uid = upstream["id"]
        print(f"Fetching ReplaceRule upstream: {uid} ({upstream['name']})...")
        data, used_url = fetch_json_from_urls(upstream.get("urls", []))
        if not isinstance(data, list):
            print(f"  [WARN] ReplaceRule upstream {uid} failed.", file=sys.stderr)
            continue
        accepted = 0
        for item in data:
            if isinstance(item, dict) and str(item.get("pattern") or "").strip():
                k = str(item["pattern"])
                if k not in dedup_replace_rules:
                    dedup_replace_rules[k] = item
                    accepted += 1
        print(f"  [OK] {used_url} -> replaceRules accepted_new={accepted}")

    merged_tts_rules = {
        "version": tts_rules.get("version", 1),
        "description": tts_rules.get("description", ""),
        "httpTts": list(dedup_http_tts.values()),
        "replaceRules": list(dedup_replace_rules.values()),
    }

    audio_list = sorted(dedup_audio.values(), key=lambda x: (not x["enabledExplore"], x["bookSourceName"]))
    novel_list = sorted(dedup_novel.values(), key=lambda x: (not x["enabledExplore"], x["bookSourceName"]))

    # 安全护栏：确保严格分离
    assert all(s.get("bookSourceType") == 1 for s in audio_list), "audio_sources contains non-audio source!"
    assert all(s.get("bookSourceType", 0) == 0 for s in novel_list), "novel_sources contains non-novel source!"

    print(
        f"\nSummary: audio_sources={len(audio_list)}, novel_sources={len(novel_list)}, "
        f"httpTts={len(merged_tts_rules['httpTts'])}, replaceRules={len(merged_tts_rules['replaceRules'])}"
    )
    if args.dry_run:
        print("Dry-run completed. No files written.")
        return 0 if (len(audio_list) > 0 and len(novel_list) > 0) else 2

    audio_path = DIST_DIR / "audio_sources.json"
    novel_path = DIST_DIR / "novel_sources.json"
    tts_path = DIST_DIR / "tts_rules.json"
    picks_path = DIST_DIR / "family_picks.json"
    manifest_path = DIST_DIR / "manifest.json"

    write_json(audio_path, audio_list)
    write_json(novel_path, novel_list)
    write_json(tts_path, merged_tts_rules)
    write_json(picks_path, family_picks)

    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = {
        "schemaVersion": 1,
        "generatedAt": now_iso,
        "files": {
            "audioSources": {
                "path": "dist/audio_sources.json",
                "count": len(audio_list),
                "sha256": sha256_file(audio_path),
            },
            "novelSources": {
                "path": "dist/novel_sources.json",
                "count": len(novel_list),
                "sha256": sha256_file(novel_path),
            },
            "ttsRules": {
                "path": "dist/tts_rules.json",
                "sha256": sha256_file(tts_path),
            },
            "familyPicks": {
                "path": "dist/family_picks.json",
                "sha256": sha256_file(picks_path),
            },
        },
        "appUpdate": {
            "latestVersionCode": 10000,
            "latestVersionName": "1.0.0",
            "downloadUrls": [],
            "releaseNotes": "初始版本",
        },
        "upstreamStats": upstream_stats,
    }
    write_json(manifest_path, manifest)
    print(f"Wrote dist artifacts to {DIST_DIR}")
    return 0 if (len(audio_list) > 0 and len(novel_list) > 0) else 2


if __name__ == "__main__":
    raise SystemExit(main())
