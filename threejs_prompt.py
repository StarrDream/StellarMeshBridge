"""
Dynamic loader & GitHub remote updater for the Three.js 3D modeling prompt.

The prompt text is stored externally as Markdown in `prompts/threejs_modeling_prompt.md`
so that editing the `.md` file locally—or pushing an updated `.md` file to GitHub—takes
effect without rebuilding the executable.

Author: 小梦 (QQ: 2649933509)
"""

from __future__ import annotations

import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from blender_env import USER_AGENT, get_app_dir, get_resource_path

PROMPT_DIRNAME = "prompts"
PROMPT_FILENAME = "threejs_modeling_prompt.md"
PROMPT_REL_PATH = f"{PROMPT_DIRNAME}/{PROMPT_FILENAME}"

# Remote sources for zero-rebuild prompt updates from GitHub
PROMPT_REMOTE_SOURCES: list[tuple[str, str, bool]] = [
    (
        "GitHub Raw",
        "https://raw.githubusercontent.com/StarrDream/StellarMeshBridge/main/prompts/threejs_modeling_prompt.md",
        False,
    ),
    (
        "GitHub Raw (直连)",
        "https://raw.githubusercontent.com/StarrDream/StellarMeshBridge/main/prompts/threejs_modeling_prompt.md",
        True,
    ),
    (
        "jsDelivr CDN",
        "https://cdn.jsdelivr.net/gh/StarrDream/StellarMeshBridge@main/prompts/threejs_modeling_prompt.md",
        True,
    ),
    (
        "Fastly jsDelivr CDN",
        "https://fastly.jsdelivr.net/gh/StarrDream/StellarMeshBridge@main/prompts/threejs_modeling_prompt.md",
        True,
    ),
]


@dataclass
class PromptLoadResult:
    prompt_text: str
    raw_markdown: str
    source_path: Path | None
    source_label: str


def get_external_prompt_path() -> Path:
    """Editable external `.md` path next to the executable (or repo root in dev)."""
    return get_app_dir() / PROMPT_DIRNAME / PROMPT_FILENAME


def get_bundled_prompt_path() -> Path:
    """Fallback `.md` path bundled inside PyInstaller `_MEIPASS` or source tree."""
    return get_resource_path(PROMPT_REL_PATH)


def extract_prompt_body(md_text: str) -> str:
    """
    Extract the copy-ready prompt body from a Markdown document.
    If the main prompt is wrapped inside a fenced code block (e.g. ```text ... ```),
    returns its inner text; otherwise returns the full trimmed Markdown content.
    """
    normalized = md_text.replace("\r\n", "\n").strip()
    if not normalized:
        return ""
    match = re.search(
        r"```(?:text|markdown|md|prompt)?[ \t]*\n(.*)\n```",
        normalized,
        re.DOTALL,
    )
    if match:
        inner = match.group(1).strip()
        if inner and len(inner) >= len(normalized) * 0.5:
            return inner
    return normalized


def load_threejs_prompt() -> PromptLoadResult:
    """
    Dynamically load the Three.js modeling prompt from disk (no stale cache).
    Priority:
      1. External `<app_dir>/prompts/threejs_modeling_prompt.md`
      2. Bundled `<_MEIPASS>/prompts/threejs_modeling_prompt.md`
    """
    external_path = get_external_prompt_path()
    bundled_path = get_bundled_prompt_path()

    candidates: list[tuple[Path, str]] = [(external_path, "外部本地文档")]
    if bundled_path.resolve() != external_path.resolve():
        candidates.append((bundled_path, "内置默认文档"))

    for path, label in candidates:
        if path.is_file():
            try:
                raw = path.read_text(encoding="utf-8")
                body = extract_prompt_body(raw)
                if body:
                    return PromptLoadResult(
                        prompt_text=body,
                        raw_markdown=raw,
                        source_path=path,
                        source_label=f"{label}: {path}",
                    )
            except Exception:
                continue

    fallback_msg = (
        f"未找到提示词文档：{external_path}\n"
        "请点击「从 GitHub 更新规范」自动拉取最新 prompts/threejs_modeling_prompt.md，"
        "或手动将规范 .md 文件放置到该路径。"
    )
    return PromptLoadResult(
        prompt_text=fallback_msg,
        raw_markdown=fallback_msg,
        source_path=None,
        source_label="未找到文档",
    )


def get_threejs_prompt() -> str:
    """Return the latest copy-ready Three.js modeling specification prompt."""
    return load_threejs_prompt().prompt_text


def ensure_external_prompt_file() -> Path:
    """
    Ensure `<app_dir>/prompts/threejs_modeling_prompt.md` exists on disk so users
    can edit it directly without rebuilding the software.
    """
    ext_path = get_external_prompt_path()
    if ext_path.is_file():
        return ext_path

    ext_path.parent.mkdir(parents=True, exist_ok=True)
    bundled_path = get_bundled_prompt_path()
    if bundled_path.is_file() and bundled_path.resolve() != ext_path.resolve():
        ext_path.write_text(bundled_path.read_text(encoding="utf-8"), encoding="utf-8")
    else:
        ext_path.write_text("# Three.js 建模规范提示词\n", encoding="utf-8")
    return ext_path


def sync_prompt_from_remote(timeout: int = 12) -> tuple[Path, str, PromptLoadResult]:
    """
    Download the latest `prompts/threejs_modeling_prompt.md` from GitHub (or CDN mirror)
    and save it atomically to `<app_dir>/prompts/threejs_modeling_prompt.md`.
    Returns `(saved_path, source_name, reloaded_prompt_result)`.
    """
    errors: list[str] = []
    for label, url, direct in PROMPT_REMOTE_SOURCES:
        try:
            opener = (
                urllib.request.build_opener(urllib.request.ProxyHandler({}))
                if direct
                else urllib.request.build_opener()
            )
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Cache-Control": "no-cache",
                },
            )
            with opener.open(req, timeout=timeout) as resp:
                raw_bytes = resp.read()
            text = raw_bytes.decode("utf-8")
            stripped = text.strip()
            if len(stripped) < 100 or stripped.lower().startswith("<!doctype html"):
                raise RuntimeError("返回内容不是有效的 Markdown 提示词文档")

            ext_path = get_external_prompt_path()
            ext_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = ext_path.with_suffix(".md.tmp")
            tmp_path.write_text(text, encoding="utf-8")
            tmp_path.replace(ext_path)

            loaded = load_threejs_prompt()
            return ext_path, label, loaded
        except Exception as exc:
            errors.append(f"{label}: {exc}")

    detail = "\n".join(f"- {e}" for e in errors)
    raise RuntimeError(f"无法从远程拉取最新提示词文档：\n{detail}")


# Backwards-compatible alias initialized dynamically at import time
THREEJS_MODEL_SPEC_PROMPT = get_threejs_prompt()
