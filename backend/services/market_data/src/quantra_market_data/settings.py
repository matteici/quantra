"""Service-local settings layered on top of `quantra_common.settings`.

`quantra_common.Settings` carries the cross-service config (DSNs, pool
sizes, log level, request-id header). The MD service adds one field that
only it consumes: the listen port for the uvicorn entry point.
"""

from __future__ import annotations

from functools import lru_cache

from pydantic import Field

from quantra_common.settings import Settings


class MdServiceSettings(Settings):
    """Settings for the MD read service.

    Inherits the shared base, then layers in service-local fields. Pydantic
    Settings reads env vars case-insensitively, so ``MD_SERVICE_PORT`` is
    honoured in both lower and upper case.
    """

    md_service_port: int = Field(
        default=8082,
        ge=1,
        le=65535,
        description=(
            "Port uvicorn binds when the service is launched as "
            "``python -m quantra_market_data``. Matches the legacy PORT env var."
        ),
    )

    allowed_hosts: str = Field(
        default="",
        description=(
            "Comma-separated host names the service may be addressed as, besides "
            "IP addresses, ``localhost`` and single-label names such as "
            "``market_data`` (env ``ALLOWED_HOSTS``, the same variable the API "
            "reads). Requests for any other dotted host name are refused (403 "
            "``host_not_allowed``), which blocks DNS-rebinding pages. ``*`` "
            "disables the check."
        ),
    )
    dev_cors_origins: str = Field(
        default="",
        description=(
            "DEV-ONLY: comma-separated origins allowed to read this service "
            "cross-origin (env ``DEV_CORS_ORIGINS``). Empty (the default) installs "
            "no CORS middleware: the portal reaches the service through its own "
            "origin (nginx ``/_md/``), so no browser needs cross-origin access. "
            "Never ``*``: that would let any web page read the catalogue."
        ),
    )

    def allowed_host_names(self) -> list[str]:
        return [h.strip() for h in self.allowed_hosts.split(",") if h.strip()]

    def cors_allow_origins(self) -> list[str]:
        return [
            o.strip() for o in self.dev_cors_origins.split(",") if o.strip() and o.strip() != "*"
        ]


@lru_cache(maxsize=1)
def get_md_settings() -> MdServiceSettings:
    """Process-wide cached service settings instance."""

    return MdServiceSettings()
