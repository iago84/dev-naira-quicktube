"""naira_license — SDK cliente del servicio de licencias NAIRA STUDIO.

Expone el cliente de licencias y el sistema de actualizaciones.
"""

from .client import (
    DEFAULT_SERVICE_URL,
    LicenseClient,
    LicenseError,
    LicenseState,
    get_machine_id,
    verify_token_offline,
)
from .updater import (
    UpdateChecker,
    UpdateInfo,
    compare_versions,
    current_platform,
    decide,
    fetch_latest,
    show_update_dialog,
)

__all__ = [
    "DEFAULT_SERVICE_URL",
    "LicenseClient",
    "LicenseError",
    "LicenseState",
    "get_machine_id",
    "verify_token_offline",
    "UpdateChecker",
    "UpdateInfo",
    "compare_versions",
    "current_platform",
    "decide",
    "fetch_latest",
    "show_update_dialog",
]
