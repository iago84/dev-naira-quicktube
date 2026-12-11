"""Diálogo de activación de licencia para apps PyQt6 de NAIRA STUDIO.

Integra con `naira_license.LicenseClient` para activar y validar licencias
offline (token Ed25519) y online (/activate, /validate).

Se integra en el punto de entrada (main()) de cada app:
    from license_dialog import ensure_licensed
    if not ensure_licensed(app, product_slug, app_version, public_key):
        sys.exit(1)  # usuario canceló o no hay licencia válida
"""

from __future__ import annotations

import json
import os
import sys
from typing import Optional

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from naira_license.client import (
    DEFAULT_SERVICE_URL,
    LicenseClient,
    LicenseError,
    get_machine_id,
    verify_token_offline,
)


class ActivationWorker(QThread):
    """Ejecuta activate() en segundo plano para no bloquear la UI."""

    finished = pyqtSignal(object)  # LicenseState | LicenseError

    def __init__(self, client: LicenseClient, license_key: str):
        super().__init__()
        self.client = client
        self.license_key = license_key

    def run(self):
        try:
            state = self.client.activate(self.license_key)
            self.finished.emit(state)
        except LicenseError as exc:
            self.finished.emit(exc)


class LicenseDialog(QDialog):
    """Diálogo modal para introducir y activar una clave de licencia."""

    def __init__(self, client: LicenseClient, public_key: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.client = client
        self.public_key = public_key
        self.state = None
        self.setWindowTitle("Activación de licencia")
        self.setModal(True)
        self.setMinimumWidth(420)
        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout(self)

        lbl = QLabel(
            "Introduce tu clave de licencia para activar la aplicación.\n"
            "La activación requiere conexión a internet una sola vez."
        )
        lbl.setWordWrap(True)
        layout.addWidget(lbl)

        grid = QGridLayout()
        grid.addWidget(QLabel("Clave de licencia:"), 0, 0)
        self.key_edit = QLineEdit()
        self.key_edit.setPlaceholderText("XXXX-XXXX-XXXX-XXXX")
        self.key_edit.setMaxLength(23)
        grid.addWidget(self.key_edit, 0, 1)
        layout.addLayout(grid)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color: #c00;")
        layout.addWidget(self.status_lbl)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_btn.setText("Activar")
        self.ok_btn.setEnabled(False)
        self.cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        self.cancel_btn.setText("Salir sin activar")
        buttons.accepted.connect(self._on_activate)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.key_edit.textChanged.connect(self._on_key_changed)

    def _on_key_changed(self, text: str):
        key = text.strip().upper().replace("-", "")
        self.ok_btn.setEnabled(len(key) == 16)

    def _on_activate(self):
        key = self.key_edit.text().strip().upper()
        self.ok_btn.setEnabled(False)
        self.cancel_btn.setEnabled(False)
        self.status_lbl.setText("Activando...")
        QApplication.processEvents()

        worker = ActivationWorker(self.client, key)
        worker.finished.connect(self._on_activation_finished)
        worker.start()

    def _on_activation_finished(self, result):
        self.cancel_btn.setEnabled(True)
        if isinstance(result, LicenseError):
            self.status_lbl.setText(f"Error: {result.message}")
            self.ok_btn.setEnabled(True)
            return
        self.state = result
        if result.valid:
            try:
                payload = verify_token_offline(result.token, self.public_key)
                self.status_lbl.setStyleSheet("color: #080;")
                self.status_lbl.setText("Licencia activada correctamente.")
                QApplication.processEvents()
                self.accept()
            except LicenseError as exc:
                self.status_lbl.setText(f"Token inválido: {exc.message}")
                self.ok_btn.setEnabled(True)
        else:
            self.status_lbl.setText("La licencia no es válida.")
            self.ok_btn.setEnabled(True)


def ensure_licensed(
    app: QApplication,
    product: str,
    app_version: str,
    public_key: str,
    service_url: str = DEFAULT_SERVICE_URL,
    parent: QWidget | None = None,
) -> bool:
    """Garantiza que la app tenga una licencia válida antes de continuar.

    Flujo:
      1. Intenta cargar el token guardado y validarlo offline.
      2. Si es válido, devuelve True.
      3. Si no, muestra LicenseDialog para activar.
      4. Si el usuario activa correctamente, devuelve True.
      5. Si cancela o falla, devuelve False.

    Devuelve True si la app puede continuar, False si debe salir.
    """
    client = LicenseClient(
        product=product,
        service_url=service_url,
        app_version=app_version,
        public_key=public_key,
    )

    # 1. Intentar validar offline con token guardado (patrón Electron:
    #    ~/.naira-license-<product>.json)
    store_path = os.path.join(os.path.expanduser("~"), f".naira-license-{product}.json")
    token = None
    try:
        with open(store_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
            token = data.get("token")
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        token = None

    if token:
        try:
            payload = verify_token_offline(token, public_key)
            # Token válido offline: la app puede continuar
            return True
        except LicenseError:
            # Token caducado o firma inválida: seguir con activación online
            pass

    # 2. Mostrar diálogo de activación
    dlg = LicenseDialog(client, public_key, parent=parent)
    if dlg.exec() == QDialog.DialogCode.Accepted and dlg.state is not None:
        # Guardar token para uso futuro offline
        try:
            token_to_save = dlg.state.token
            if token_to_save:
                with open(store_path, "w", encoding="utf-8") as fh:
                    json.dump({"token": token_to_save}, fh)
        except OSError:
            pass
        return True

    return False
