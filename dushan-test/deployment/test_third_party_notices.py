import difflib
import hashlib
import json
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
NOTICES_PATH = REPO_ROOT / "THIRD-PARTY-NOTICES"

# Vue Vben Admin 原许可文件 dushan-frontend/LICENSE 已迁入根 THIRD-PARTY-NOTICES 并删除，
# 此摘要为迁移前原件统一换行为 LF 后的 SHA-256。
MIGRATED_LICENSE_SHA256 = {
    "dushan-frontend/LICENSE": "26bd1c47f2d85139581c82c7b0197785322a11217c762d65f10c04f1567450ee",
}

REQUIRED_SECTIONS = (
    ("Vue Vben Admin", "dushan-frontend/LICENSE"),
    (
        "地区数据",
        "dushan-backend/framework/starter_ip/resources/AREA-LICENSE.txt",
    ),
    (
        "ip2region v3.17.0",
        "dushan-backend/framework/starter_ip/resources/ip2region/v3.17.0/LICENSE.md",
    ),
    (
        "Noto Sans SC 子集字体（DushanCaptcha.ttf）",
        "dushan-backend/framework/starter_captcha/resources/OFL.txt",
    ),
    ("shadcn/ui", "dushan-deskbase/src/kit/ui/LICENSE"),
    ("AI Elements（Vercel）", "dushan-deskbase/src/kit/licenses/ai-elements.LICENSE"),
)

SECTION_HEADING_RE = re.compile(r"^##\s+(?:\d+\.\s*)?(.+?)\s*$", re.MULTILINE)
FENCED_BLOCK_RE = re.compile(r"^[ \t]*```[^\n]*\n([\s\S]*?)^[ \t]*```[ \t]*$", re.MULTILINE)
IN_REPO_SOURCE_RE = re.compile(r"^- 许可原件：`([^`]+)`\s*$", re.MULTILINE)
MIGRATED_SOURCE_RE = re.compile(r"^- 许可原件（已迁入并移除原文件）：`([^`]+)`\s*$", re.MULTILINE)


def _normalize_lf(raw: bytes) -> str:
    text = raw.decode("utf-8")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _parse_sections() -> list[tuple[str, str]]:
    assert NOTICES_PATH.is_file(), f"缺少仓库根目录声明文件：{NOTICES_PATH}"
    content = _normalize_lf(NOTICES_PATH.read_bytes())
    matches = list(SECTION_HEADING_RE.finditer(content))
    sections: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        title = match.group(1)
        start = match.end()
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
        sections.append((title, content[start:end]))
    return sections


def _extract_single_code_block(title: str, body: str) -> str:
    blocks = list(FENCED_BLOCK_RE.finditer(body))
    assert len(blocks) == 1, f"小节「{title}」必须恰好包含一个许可原文代码块，实际 {len(blocks)} 个"
    return blocks[0].group(1)


def _format_diff(expected: str, actual: str, label: str) -> str:
    diff = difflib.unified_diff(
        expected.splitlines(keepends=True),
        actual.splitlines(keepends=True),
        fromfile=f"{label} (source)",
        tofile=f"THIRD-PARTY-NOTICES ({label})",
    )
    return "".join(list(diff)[:80])


@pytest.mark.parametrize(("section_title", "source_rel_path"), REQUIRED_SECTIONS)
def test_required_third_party_license_texts_match_authoritative_sources(
    section_title: str, source_rel_path: str
) -> None:
    sections = dict(_parse_sections())
    assert section_title in sections, f"THIRD-PARTY-NOTICES 缺少小节：{section_title}"
    actual = _extract_single_code_block(section_title, sections[section_title])

    if source_rel_path in MIGRATED_LICENSE_SHA256:
        assert not (REPO_ROOT / source_rel_path).exists(), (
            f"已迁入根声明的上游许可文件不得继续留在子目录：{source_rel_path}"
        )
        actual_sha256 = hashlib.sha256(actual.encode("utf-8")).hexdigest()
        expected_sha256 = MIGRATED_LICENSE_SHA256[source_rel_path]
        assert actual_sha256 == expected_sha256, (
            f"小节「{section_title}」原文 SHA-256 与迁移前原件不符："
            f"实际 {actual_sha256}，期望 {expected_sha256}"
        )
        return

    source_path = REPO_ROOT / source_rel_path
    assert source_path.is_file(), f"缺少本地许可源文件：{source_rel_path}"
    expected = _normalize_lf(source_path.read_bytes())
    assert actual == expected, (
        f"小节「{section_title}」原文与本地源文件 {source_rel_path} 存在差异：\n"
        f"{_format_diff(expected, actual, source_rel_path)}"
    )


def test_area_notices_cover_both_manifest_sources() -> None:
    body = dict(_parse_sections())["地区数据"]
    resources = REPO_ROOT / "dushan-backend/framework/starter_ip/resources"
    sources = json.loads((resources / "area-manifest.json").read_bytes())["sources"]
    for source in sources.values():
        assert source["name"] in body
        assert source["url"] in body
        assert source["license"] in body
    assert sources["cldr"]["code_mappings"]["url"] in body


def test_every_code_block_section_declares_source_path_and_matches_verbatim() -> None:
    sections = _parse_sections()
    checked_sources: dict[str, str] = {}

    for title, body in sections:
        blocks = list(FENCED_BLOCK_RE.finditer(body))
        if not blocks:
            continue
        assert len(blocks) == 1, f"小节「{title}」包含多个代码块，无法唯一核对许可原文"
        actual = blocks[0].group(1)

        in_repo_matches = IN_REPO_SOURCE_RE.findall(body)
        migrated_matches = MIGRATED_SOURCE_RE.findall(body)
        assert len(in_repo_matches) + len(migrated_matches) == 1, (
            f"小节「{title}」必须声明唯一的许可原件路径行（`- 许可原件：`...`` "
            f"或 `- 许可原件（已迁入并移除原文件）：`...``）"
        )

        if migrated_matches:
            rel_path = migrated_matches[0]
            assert rel_path in MIGRATED_LICENSE_SHA256, (
                f"小节「{title}」声明的已迁入原件未登记权威 SHA-256：{rel_path}"
            )
            assert not (REPO_ROOT / rel_path).exists(), f"已迁入原件仍存在于工作区：{rel_path}"
            actual_sha256 = hashlib.sha256(actual.encode("utf-8")).hexdigest()
            assert actual_sha256 == MIGRATED_LICENSE_SHA256[rel_path], (
                f"小节「{title}」原文 SHA-256 校验失败"
            )
            checked_sources[title] = rel_path
            continue

        rel_path = in_repo_matches[0]
        assert ".." not in Path(rel_path).parts, f"非法相对路径：{rel_path}"
        source_path = (REPO_ROOT / rel_path).resolve()
        assert source_path.is_relative_to(REPO_ROOT.resolve()), f"来源路径越出仓库根：{rel_path}"
        assert source_path.is_file(), f"声明的许可原件不存在：{rel_path}"

        expected = _normalize_lf(source_path.read_bytes())
        assert actual == expected, (
            f"小节「{title}」原文与声明原件 {rel_path} 不一致：\n"
            f"{_format_diff(expected, actual, rel_path)}"
        )
        checked_sources[title] = rel_path

    for section_title, source_rel_path in REQUIRED_SECTIONS:
        assert checked_sources.get(section_title) == source_rel_path, (
            f"必收小节「{section_title}」未按预期来源 {source_rel_path} 完成校验"
        )


def test_third_party_notices_records_deskbase_rust_adaptation_path_without_cross_section_shortcuts() -> (
    None
):
    content = _normalize_lf(NOTICES_PATH.read_bytes())
    assert "dushan-deskbase/vendor/tauri-plugin-updater/src/updater.rs" in content
    assert "条款同第 3 节" not in content
