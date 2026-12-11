"""Cliente de licencias (Python / PyQt6) para el servicio NAIRA.

- Activacion online una vez -> token firmado que la app valida OFFLINE.
- La clave publica Ed25519 viene embebida (o se pide a `/public-key`).

Contrato: DOCS/ARQUITECTURA.md §5-§6. Ver tambien DOCS/ACTUALIZACIONES.md.
"""

from __future__ import annotations

import base64
import hashlib
import json
import platform
import urllib.error
import urllib.request
from dataclasses import dataclass, field

DEFAULT_SERVICE_URL = "https://license.naira-studio.com"


class LicenseError(Exception):
    """Error devuelto por el servicio (con codigo)."""

    def __init__(self, code: str, message: str, status: int = 0):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status = status


@dataclass
class LicenseState:
    valid: bool
    token: str | None = None
    entitlements: list = field(default_factory=list)
    reason: str = "ok"
    update: dict | None = None

    def has_feature(self, product: str, feature: str) -> bool:
        for ent in self.entitlements:
            if ent.get("product") == product and feature in (ent.get("features") or []):
                return True
        return False


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def get_machine_id() -> str:
    """Hash estable de identificadores de hardware (no se envian datos crudos)."""
    parts = [platform.node(), platform.machine(), platform.system(), str(platform.processor())]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def verify_token_offline(token: str, public_key_b64: str, now_ts: int | None = None) -> dict:
    """Verifica firma Ed25519 y caducidad. Devuelve el payload. Lanza LicenseError."""
    import time

    from nacl.exceptions import BadSignatureError
    from nacl.signing import VerifyKey

    parts = (token or "").split(".")
    if len(parts) != 3:
        raise LicenseError("token_malformed", "Token mal formado.")
    signing_input = f"{parts[0]}.{parts[1]}"
    try:
        VerifyKey(_b64d(public_key_b64)).verify(signing_input.encode("ascii"), _b64d(parts[2]))
    except BadSignatureError as exc:
        raise LicenseError("bad_signature", "Firma invalida.") from exc
    payload = json.loads(_b64d(parts[1]))
    if payload.get("exp") and now_ts and int(payload["exp"]) < int(now_ts):
        raise LicenseError("token_expired", "Token caducado.")
    return payload


class LicenseClient:
    """Cliente sincrono. Las apps Qt pueden envolverlo en un QThread."""

    def __init__(
        self,
        product: str,
        service_url: str = DEFAULT_SERVICE_URL,
        machine_id: str | None = None,
        app_version: str = "0.0.0",
        public_key: str | None = None,
        timeout: float = 8.0,
    ) -> None:
        self.product = product
        self.service_url = service_url.rstrip("/")
        self.machine_id = machine_id or get_machine_id()
        self.app_version = app_version
        self.public_key = public_key
        self.timeout = timeout

    # --- HTTP ---------------------------------------------------------------
    def _post(self, path: str, payload: dict, token: str | None = None) -> dict:
        url = f"{self.service_url}/api/v1/{path.lstrip('/')}"
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Accept", "application/json")
        if token:
            req.add_header("X-License-Token", token)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            try:
                body = json.loads(exc.read().decode("utf-8"))
                err = body.get("error", {})
                raise LicenseError(err.get("code", "http_error"), err.get("message", ""), exc.code) from exc
            except (ValueError, KeyError):
                raise LicenseError("http_error", f"HTTP {exc.code}", exc.code) from exc

    def fetch_public_key(self) -> str:
        if self.public_key:
            return self.public_key
        url = f"{self.service_url}/api/v1/public-key"
        with urllib.request.urlopen(url, timeout=self.timeout) as resp:
            self.public_key = json.loads(resp.read().decode("utf-8"))["public_key"]
        return self.public_key

    # --- API ----------------------------------------------------------------
    def activate(self, license_key: str) -> LicenseState:
        body = self._post(
            "activate",
            {
                "license_key": license_key,
                "product": self.product,
                "machine_id": self.machine_id,
                "app_version": self.app_version,
                "platform": self._platform(),
                "os": platform.system(),
            },
        )
        return LicenseState(valid=True, token=body.get("token"), entitlements=body.get("entitlements", []))

    def validate(self, token: str | None = None, license_key: str | None = None) -> LicenseState:
        payload = {"machine_id": self.machine_id, "app_version": self.app_version}
        if token:
            payload["token"] = token
        elif license_key:
            payload["license_key"] = license_key
        else:
            raise LicenseError("missing_fields", "Se requiere token o license_key.")
        body = self._post("validate", payload, token=token)
        return LicenseState(
            valid=bool(body.get("valid")),
            token=token,
            entitlements=body.get("entitlements", []),
            reason=body.get("reason", "ok"),
            update=body.get("update"),
        )

    def deactivate(self, license_key: str) -> bool:
        body = self._post("deactivate", {"license_key": license_key, "machine_id": self.machine_id})
        return bool(body.get("deactivated"))

    def entitlements(self, token: str | None = None) -> list:
        return self.validate(token=token).entitlements

    def check_updates(self, current_version: str, channel: str = "stable") -> dict:
        from urllib.parse import urlencode

        query = urlencode(
            {
                "product": self.product,
                "channel": channel,
                "platform": self._platform(),
                "arch": platform.machine(),
                "current": current_version,
            }
        )
        url = f"{self.service_url}/api/v1/releases/latest?{query}"
        with urllib.request.urlopen(url, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    @staticmethod
    def _platform() -> str:
        system = platform.system()
        if system == "Windows":
            return "win"
        if system == "Darwin":
            return "mac"
        return "linux"
