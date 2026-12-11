"""Sistema de actualizacion del servicio de licencias NAIRA (cliente PyQt6).

Dos modos:
  - "inapp"  : descarga el instalador, verifica sha256 y lo lanza.
  - "notify" : aviso "Actualizacion disponible" con enlace de descarga.

Contrato: GET /api/v1/releases/latest  (ver DOCS/ACTUALIZACIONES.md).
El nucleo (compare_versions / fetch_latest / UpdateInfo) no depende de Qt; las
partes de interfaz solo se activan si PyQt6 esta presente.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import tempfile
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

DEFAULT_SERVICE_URL = "https://license.naira-studio.com"

TEXTS = {
    "es": {
        "title": "Actualización disponible",
        "required_title": "Actualización necesaria",
        "locked": "Hay una versión nueva, pero tu plan de actualizaciones ha caducado. Renueva para instalarla.",
        "later": "Más tarde",
        "download": "Descargar",
        "update_now": "Actualizar ahora",
    },
    "en": {
        "title": "Update available",
        "required_title": "Update required",
        "locked": "A newer version exists, but your update plan has expired. Renew to install it.",
        "later": "Later",
        "download": "Download",
        "update_now": "Update now",
    },
}


def compare_versions(a: str, b: str) -> int:
    """Compara dos versiones semver. Devuelve -1, 0 o 1."""

    def parts(v: str):
        core = v.split("+")[0].split("-")[0]
        out = []
        for n in core.split("."):
            try:
                out.append(int(n))
            except ValueError:
                out.append(0)
        while len(out) < 3:
            out.append(0)
        return out[:3]

    pa, pb = parts(a), parts(b)
    for x, y in zip(pa, pb):
        if x > y:
            return 1
        if x < y:
            return -1
    ra, rb = "-" in a, "-" in b
    if ra and not rb:
        return -1
    if rb and not ra:
        return 1
    if a == b:
        return 0
    return -1 if a < b else 1


def current_platform() -> str:
    system = platform.system()
    if system == "Windows":
        return "win"
    if system == "Darwin":
        return "mac"
    return "linux"


@dataclass
class UpdateInfo:
    state: str  # up-to-date | available | available-locked | required | error
    current: str
    data: dict = field(default_factory=dict)
    error: str | None = None

    @property
    def latest_version(self) -> str | None:
        return (self.data.get("latest") or {}).get("version")

    @property
    def changelog(self) -> str:
        return (self.data.get("latest") or {}).get("changelog_md", "")

    def artifact(self, plat: str | None = None):
        arts = (self.data.get("latest") or {}).get("artifacts", []) or []
        plat = plat or current_platform()
        for a in arts:
            if a.get("platform") == plat:
                return a
        return arts[0] if arts else None


def fetch_latest(
    service_url: str,
    product: str,
    current: str,
    channel: str = "stable",
    plat: str | None = None,
    arch: str | None = None,
    token: str | None = None,
    timeout: float = 8.0,
) -> dict:
    """Consulta el servicio y devuelve el JSON. Lanza en error de red."""
    query = urllib.parse.urlencode(
        {
            "product": product,
            "channel": channel,
            "platform": plat or current_platform(),
            "arch": arch or platform.machine(),
            "current": current,
        }
    )
    url = f"{service_url.rstrip('/')}/api/v1/releases/latest?{query}"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        req.add_header("X-License-Token", token)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def decide(data: dict) -> str:
    """Traduce la respuesta del servicio al estado logico."""
    latest = data.get("latest") or {}
    if not latest or not data.get("update_available"):
        return "up-to-date"
    if data.get("update_required") or latest.get("mandatory"):
        return "required"
    if data.get("entitled") is False:
        return "available-locked"
    return "available"


class UpdateChecker:
    """Comprueba actualizaciones. API por callbacks (integrable en Qt sin bloqueos)."""

    def __init__(
        self,
        product: str,
        current_version: str,
        mode: str = "notify",
        service_url: str = DEFAULT_SERVICE_URL,
        channel: str = "stable",
        get_license_token=None,
        locale: str = "es",
    ) -> None:
        self.product = product
        self.current_version = current_version
        self.mode = mode if mode in ("inapp", "notify") else "notify"
        self.service_url = service_url
        self.channel = channel
        self.get_license_token = get_license_token or (lambda: None)
        self.locale = locale if locale in TEXTS else "es"

    def check(self) -> UpdateInfo:
        """Comprobacion sincrona. Nunca lanza: en error devuelve state='error'."""
        token = None
        try:
            token = self.get_license_token()
        except Exception:
            token = None
        try:
            data = fetch_latest(
                self.service_url,
                self.product,
                self.current_version,
                self.channel,
                token=token,
            )
        except Exception as exc:  # noqa: BLE001 - degradacion graceful
            return UpdateInfo("error", self.current_version, error=str(exc))
        return UpdateInfo(decide(data), self.current_version, data=data)

    def check_async(self, callback, error=None) -> threading.Thread:
        """Ejecuta check() en un hilo y llama callback(UpdateInfo) al terminar."""

        def worker():
            info = self.check()
            if info.state == "error" and error is not None:
                error(info)
            else:
                callback(info)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        return thread

    def download_and_verify(self, artifact: dict, dest_dir: str | None = None) -> str:
        """Descarga un artefacto y verifica su sha256. Devuelve la ruta local."""
        url = artifact["url"]
        dest_dir = dest_dir or tempfile.gettempdir()
        filename = os.path.basename(urllib.parse.urlparse(url).path) or "update.bin"
        dest = os.path.join(dest_dir, filename)
        digest = hashlib.sha256()
        with urllib.request.urlopen(url, timeout=60) as resp, open(dest, "wb") as fh:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                digest.update(chunk)
                fh.write(chunk)
        expected = artifact.get("sha256")
        if expected and digest.hexdigest().lower() != str(expected).lower():
            os.remove(dest)
            raise ValueError("sha256 no coincide: descarga abortada")
        return dest


def show_update_dialog(parent, info: UpdateInfo, locale: str = "es"):
    """Muestra el dialogo/banner de actualizacion (requiere PyQt6). Devuelve el artefacto elegido o None."""
    from PyQt6.QtWidgets import QMessageBox  # import local: solo si hay Qt

    t = TEXTS.get(locale, TEXTS["es"])
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning if info.state == "required" else QMessageBox.Icon.Information)
    box.setWindowTitle(t["required_title"] if info.state == "required" else t["title"])
    box.setText(f"{info.current}  →  {info.latest_version}")
    box.setInformativeText((info.changelog or "") + ("\n\n" + t["locked"] if info.state == "available-locked" else ""))

    art = info.artifact()
    if info.state == "available-locked":
        box.setStandardButtons(QMessageBox.StandardButton.Close)
        box.button(QMessageBox.StandardButton.Close).setText(t["later"])
        box.exec()
        return None

    if info.state == "required":
        primary = box.addButton(t["update_now"], QMessageBox.ButtonRole.AcceptRole)
        box.addButton(t["later"], QMessageBox.ButtonRole.RejectRole)
    else:
        primary = box.addButton(t["download"], QMessageBox.ButtonRole.AcceptRole)
        box.addButton(t["later"], QMessageBox.ButtonRole.RejectRole)

    box.exec()
    if box.clickedButton() is primary:
        return art
    return None
