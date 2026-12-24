import pytest
from PIL import Image

from framework.starter_captcha.provider.local_captcha_provider import LocalCaptchaProvider

pytestmark = pytest.mark.unit


def test_tone_targets_rejects_zero_area_image():
    empty = Image.new("RGB", (0, 0))
    with pytest.raises(ValueError, match="不能为空"):
        LocalCaptchaProvider._tone_targets(empty)


def test_tone_targets_computes_quantiles_for_valid_image():
    image = Image.new("RGB", (16, 16), color=(120, 120, 120))
    low, high = LocalCaptchaProvider._tone_targets(image)
    assert 0.0 <= low < high <= 255.0
