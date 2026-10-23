from datetime import datetime
from typing import Annotated

from pydantic import ConfigDict, Field, StringConstraints

# Every request model: unknown fields rejected, no silent str→int/bool coercion.
STRICT_INPUT = ConfigDict(extra="forbid", strict=True)

# JSON can only carry datetimes and enums as strings, so these opt out of strict mode.
JsonDatetime = Annotated[datetime, Field(strict=False)]

# Extensions end up in Asterisk dialplan targets; digits only rules out injection.
Extension = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,15}$")]
DepartmentKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,49}$")]
Hostname = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9](?:[A-Za-z0-9.\-:]{0,253}[A-Za-z0-9])?$")]
Subdomain = Annotated[str, StringConstraints(pattern=r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")]
Port = Annotated[int, Field(ge=1, le=65535)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
