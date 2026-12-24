from collections.abc import Callable

from pydantic_core import PydanticCustomError


def validate_field[**P, T](
    message_key: str, check: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs
) -> T:
    """只替换校验错误的词条键，保留中文回退模板和 ctx 中的翻译参数。"""
    try:
        return check(*args, **kwargs)
    except PydanticCustomError as error:
        raise PydanticCustomError(message_key, error.message_template, error.context) from error
