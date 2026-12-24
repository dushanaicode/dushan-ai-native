from pathlib import Path

import pytest
from starlette.requests import HTTPConnection

from fixtures.config_factory import ConfigFactory
from framework.common.exception import GlobalErrorCodeConstants
from framework.common.exception.registry.error_code_registry import ErrorCodeRegistry
from framework.starter_ai.public import AiErrorCodes
from framework.starter_i18n.config.i18n_options import I18nOptions
from framework.starter_i18n.starter.i18n_starter import I18nStarter
from framework.starter_web.public import RequestContext
from module_ai.definitions.constants.error_code_constants import ErrorCodeConstants as Errors
from module_ai.framework.chat.error_text import ErrorText
from module_product.definitions.constants.error_code_constants import (
    ErrorCodeConstants as ProductErrors,
)


@pytest.fixture(scope="session")
def translations():
    options = ConfigFactory.build(
        I18nOptions,
        "i18n",
        resource_roots=[
            dict(path="framework/starter_ai/definitions/i18n", scope="starter_ai", required=True),
            *(
                dict(path=f"module_{area}/definitions/i18n", scope=area, required=True)
                for area in ("ai", "system", "product")
            ),
        ],
    )
    return I18nStarter.initialize(
        options, base_dir=Path(__file__).resolve().parents[2] / "dushan-backend"
    )


@pytest.fixture
def error_texts(translations):
    errors = ErrorText()
    errors.translator = translations
    errors.codes = ErrorCodeRegistry(
        [AiErrorCodes, GlobalErrorCodeConstants, Errors, ProductErrors]
    )
    conn = HTTPConnection({"type": "http", "headers": [(b"accept-language", b"zh-CN")]})
    with RequestContext.bind(conn, "f" * 32, "127.0.0.1"):
        yield errors
