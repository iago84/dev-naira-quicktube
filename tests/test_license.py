"""Tests de integración de licencia para QuickTube / NairaDL.

Prueban:
- Instanciación de LicenseClient
- get_machine_id() estable
- verify_token_offline rechaza tokens mal formados / caducados
- La clave pública del servidor de licencias es válida (se obtiene un token
  real de /activate y se verifica offline).
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import datetime, timezone, timedelta

# Asegura que naira_license (SDK copiado) sea importable
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from naira_license.client import (
    DEFAULT_SERVICE_URL,
    LicenseClient,
    LicenseError,
    get_machine_id,
    verify_token_offline,
)

# Clave pública del servidor de licencias (dev).
PUBLIC_KEY = os.environ.get(
    "NAIRA_LICENSE_PUBLIC_KEY",
    "p_4KMgnq4SmrbU5K_zO6I3YJ5Q4yTIUV6evG9wWX590",
)


class TestLicenseClientInstantiation(unittest.TestCase):
    def test_client_creates(self):
        client = LicenseClient(
            product="naira-quicktube",
            app_version="0.0.1",
            public_key=PUBLIC_KEY,
        )
        self.assertEqual(client.product, "naira-quicktube")
        self.assertEqual(client.app_version, "0.0.1")
        self.assertEqual(client.public_key, PUBLIC_KEY)


class TestMachineId(unittest.TestCase):
    def test_machine_id_is_stable(self):
        mid1 = get_machine_id()
        mid2 = get_machine_id()
        self.assertEqual(mid1, mid2)
        self.assertEqual(len(mid1), 64)  # SHA-256 hex


class TestVerifyTokenOfflineRejectsBadTokens(unittest.TestCase):
    def test_malformed_token_rejected(self):
        with self.assertRaises(LicenseError):
            verify_token_offline("no-es-un-token", PUBLIC_KEY)

    def test_wrong_parts_rejected(self):
        with self.assertRaises(LicenseError):
            verify_token_offline("a.b", PUBLIC_KEY)

    def test_expired_token_rejected(self):
        # Construye un token con firma inválida pero cuerpo con exp pasado
        import base64
        import json as _json

        def b64u(data: bytes) -> str:
            return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")

        header = b64u(b'{"alg":"Ed25519","typ":"JWT"}')
        payload = b64u(
            _json.dumps(
                {
                    "lic": "TEST-EXPIRED",
                    "prd": "naira-quicktube",
                    "exp": int((datetime.now(timezone.utc) - timedelta(days=1)).timestamp()),
                }
            ).encode()
        )
        signing_input = f"{header}.{payload}".encode("ascii")
        # Firma falsa de 64 bytes
        fake_sig = b64u(b"0" * 64)
        token = f"{header}.{payload}.{fake_sig}"
        with self.assertRaises(LicenseError):
            verify_token_offline(token, PUBLIC_KEY)


class TestRealTokenFromServer(unittest.TestCase):
    """Obtiene un token real de /activate y lo verifica offline.

    Requiere que el servidor de licencias esté corriendo en localhost:8057
    y que exista una licencia de prueba para el producto naira-quicktube.
    """

    server_available = False
    token = None

    @classmethod
    def setUpClass(cls):
        import urllib.request
        import urllib.error

        try:
            body = json.dumps(
                {
                    "license_key": "TEST-NAIRAQL-0001",
                    "product": "naira-quicktube",
                    "machine_id": get_machine_id(),
                    "app_version": "0.0.1",
                    "platform": "win",
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{DEFAULT_SERVICE_URL}/api/v1/activate",
                data=body,
                method="POST",
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                cls.token = data.get("token")
                cls.server_available = True
        except (urllib.error.URLError, ConnectionRefusedError, OSError, KeyError, ValueError):
            cls.server_available = False
            cls.token = None

    def test_real_token_verifies_offline(self):
        if not self.server_available:
            self.skipTest("Servidor de licencias no disponible o sin clave de prueba")
        self.assertIsNotNone(self.token)
        self.assertEqual(self.token.count("."), 2)
        payload = verify_token_offline(self.token, PUBLIC_KEY)
        self.assertEqual(payload["prd"], "naira-quicktube")
        self.assertTrue(payload["exp"] > 0)


if __name__ == "__main__":
    unittest.main()
