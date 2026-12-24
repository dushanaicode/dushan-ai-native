from typing import Annotated

from pydantic import Field, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
ImageUrl = Annotated[str, Field(min_length=1, max_length=255)]
Quantity = Annotated[int, Field(strict=True, ge=0, le=2147483647)]
Price = Annotated[int, Field(strict=True, ge=0, le=9_999_999_999)]
Switch = Annotated[int, Field(strict=True, ge=0, le=1)]
