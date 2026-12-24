import hashlib
import json
from importlib.resources import files
from io import BytesIO

import pytest
from PIL import Image

pytestmark = pytest.mark.unit

EXPECTED_FILENAMES = tuple(f"{index:02d}.jpg" for index in range(1, 13))
EXPECTED_SIZE = (320, 160)
RETIRED_BACKGROUND_SHA256 = frozenset(
    {
        "3038a254cc33809d8df651228ade15474b5415798fdd80dfa0f962f3142b194e",
        "086012abfcdc6a143ca040daaa1c7c7d27e14816f7b3a5971b447684000c03af",
        "6e33c1d16ecdc9bc17bf149d220eb4a900437e6f75c79db22e71639c01268319",
        "c6c8c204a35c9e778d2d9bfbb05740887f2b63df412a74f9c72fd1a6cb5cdbc1",
        "03a0f2cfb52d593144a396cbf3cb1ce0d6973d46a4d1c93f237930ec96bc18a8",
        "1f34ad56e85426d38e8e8bed729b292d7b15138c9f74849920d39ae90d042bc7",
        "7139a48fd704626b1c1802d39ce0c08475bb9cc605dc0ee01a9742a5ec874493",
        "68cc19c759cb26bc223fe1122e187d8092cd4372b5ee3d1f6c942af2c62f3bf7",
        "81ca40d61abb1dd24a52f80e8f30f1bea432f8cbf1088e4bf174f9315fe3c2d6",
        "84a43b423eac612288fa7aa38dc895fafb023323ee2510c8a89ce4dc32efdd0c",
        "04406bba96d45f72a734c8614c382f705f2e5a3f991b82d891d4ee1dfcb5e393",
        "4b5a7edfffdf729c3a2cc8c5e393161388b6037e5c8c1f923b734485edd5e9b4",
    }
)


def _load_manifest() -> tuple[object, dict]:
    resource = files("framework.starter_captcha").joinpath("resources")
    manifest = json.loads(resource.joinpath("provenance.json").read_text(encoding="utf-8"))
    return resource, manifest


def test_background_images_match_spec_and_have_no_metadata():
    resource, _ = _load_manifest()
    backgrounds = resource.joinpath("backgrounds")
    actual_names = tuple(sorted(item.name for item in backgrounds.iterdir() if item.is_file()))
    assert actual_names == EXPECTED_FILENAMES

    for name in EXPECTED_FILENAMES:
        raw = backgrounds.joinpath(name).read_bytes()
        assert 5_000 <= len(raw) <= 35_000, f"{name} 体积超出预期范围: {len(raw)}"
        with Image.open(BytesIO(raw)) as image:
            image.load()
            assert image.format == "JPEG", f"{name} 格式必须为 JPEG"
            assert image.mode == "RGB", f"{name} 色彩模式必须为 RGB"
            assert image.size == EXPECTED_SIZE, f"{name} 尺寸不符: {image.size}"
            assert "exif" not in image.info, f"{name} 不得包含 EXIF"
            assert len(image.getexif()) == 0, f"{name} 不得包含 EXIF"
            assert "icc_profile" not in image.info, f"{name} 不得包含 ICC 配置"
            grey_low, grey_high = image.convert("L").getextrema()
            assert grey_high - grey_low >= 150, f"{name} 亮度动态范围过窄: {grey_low}-{grey_high}"
            color_count = image.getcolors(100_000)
            assert color_count is None or len(color_count) > 500, f"{name} 纹理与色彩层次不足"


def test_background_provenance_records_original_procedural_assets_and_digests():
    resource, manifest = _load_manifest()
    background = manifest["background"]

    assert background["author"] == "渡山（Dushan）"
    assert "原创程序生成" in background["method"]
    assert "Pillow" in background["method"]
    assert "固定种子" in background["method"]
    assert "外部" in background["statement"] and "AI" in background["statement"]
    assert background["license"] == "MIT"
    assert background["directory"] == "backgrounds"
    assert background["count"] == 12
    assert tuple(background["size"]) == EXPECTED_SIZE

    files_meta = background["files"]
    assert tuple(sorted(files_meta.keys())) == EXPECTED_FILENAMES

    backgrounds_dir = resource.joinpath(background["directory"])
    total_bytes = 0
    seen_digests: set[str] = set()
    for name in EXPECTED_FILENAMES:
        entry = files_meta[name]
        assert isinstance(entry["seed"], int) and not isinstance(entry["seed"], bool)
        raw = backgrounds_dir.joinpath(name).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        assert digest == entry["sha256"], f"{name} SHA-256 与 provenance.json 不一致"
        assert len(raw) == entry["bytes"], f"{name} 字节数与 provenance.json 不一致"
        assert digest not in seen_digests, f"{name} 摘要与其他背景重复"
        seen_digests.add(digest)
        total_bytes += len(raw)

    assert background["total_bytes"] == total_bytes


def test_retired_background_digests_are_completely_absent():
    resource, _ = _load_manifest()
    raw_manifest = resource.joinpath("provenance.json").read_text(encoding="utf-8")
    for retired in RETIRED_BACKGROUND_SHA256:
        assert retired not in raw_manifest
    assert "上游授权未记录" not in raw_manifest
    assert "DuShan-Vue3-FastAPI" not in raw_manifest

    backgrounds_dir = resource.joinpath("backgrounds")
    for name in EXPECTED_FILENAMES:
        digest = hashlib.sha256(backgrounds_dir.joinpath(name).read_bytes()).hexdigest()
        assert digest not in RETIRED_BACKGROUND_SHA256, f"{name} 仍使用旧背景图"
