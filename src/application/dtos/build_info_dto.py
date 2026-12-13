"""src/application/dtos/build_info_dto.py."""

from pydantic import BaseModel, ConfigDict


class BuildInfoResponseDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = "1.0.0"
    status: str = "ok"
    codigo_fuente: str
    commit: str | None = None
    rama: str | None = None
