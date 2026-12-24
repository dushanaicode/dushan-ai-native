from datetime import date
from typing import Annotated

from pydantic import BeforeValidator, Field, TypeAdapter

# 自然日只接受完整的公历日期字符串，避免 Pydantic 把整数秒转成日期。
_date_text = TypeAdapter(Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")])
CalendarDate = Annotated[
    date, BeforeValidator(_date_text.validate_python), Field(ge=date(1000, 1, 1))
]
