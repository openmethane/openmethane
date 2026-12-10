"""Domain files: the definition every run starts from.

The format is specified in `docs/reference/domain-format.md`.
"""

from openmethane.domain.format import (
    DOMAIN_FORMAT_VERSION,
    DomainFormatError,
    check_domain_format,
    open_domain,
)
from openmethane.domain.writer import (
    DomainError,
    LandWater,
    ParentDomain,
    create_domain,
    write_domain,
)

__all__ = [
    "DOMAIN_FORMAT_VERSION",
    "DomainError",
    "DomainFormatError",
    "LandWater",
    "ParentDomain",
    "check_domain_format",
    "create_domain",
    "open_domain",
    "write_domain",
]
