import contextlib
from email.message import Message
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import unittest
from urllib.error import HTTPError
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "notifications/aviso_dev.py"
SPEC = importlib.util.spec_from_file_location("aviso_dev", SCRIPT)
aviso = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aviso)


class AvisoDevTests(unittest.TestCase):
    def setUp(self):
        self.url = "https://dev.example.test/avisos"
        self.release = {
            "id": 42, "tag_name": "1.2.3", "published_at": "2026-01-01", "draft": False,
            "prerelease": False, "assets": [{
                "name": "BDIdentityVerification-1.2.3.xcframework.zip",
                "state": "uploaded", "digest": "sha256:" + "b" * 64,
            }],
        }
        self.ref = {"object": {"type": "commit", "sha": "a" * 40}}
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {
            "DEV_URL": self.url, "GITHUB_REPOSITORY": aviso.REPO,
            "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REF": "refs/heads/main",
            "GITHUB_RUN_ID": "25", "GITHUB_RUN_ATTEMPT": "2", "RELEASE_VERSION": "1.2.3",
            "CANDIDATE_BRANCH": "", "ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.test/?id=1",
            "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "solicitud",
        }, clear=True))
        self.stack.enter_context(patch.object(aviso, "DEV_SHA256", hashlib.sha256(self.url.encode()).hexdigest()))
        self.github = self.stack.enter_context(patch.object(aviso, "github", side_effect=[self.release, self.ref]))
        self.http = self.stack.enter_context(patch.object(aviso, "solicitud"))
        self.salida = self.stack.enter_context(contextlib.redirect_stdout(io.StringIO()))

    def test_comprobacion_envia_solo_un_cuerpo_vacio(self):
        os.environ["GITHUB_REF"] = "refs/heads/prueba"
        self.http.side_effect = [
            (401, {"msg": "GitHub OIDC identity required"}),
            (200, {"value": "identidad"}), (422, {"detail": [{"loc": ["body", "schema_version"]}]}),
        ]
        aviso.ejecutar(False)
        self.assertEqual(self.http.call_count, 3)
        self.assertEqual(self.http.call_args_list[0].args, (self.url, None, {}))
        self.assertEqual(self.http.call_args_list[1].args, (
            "https://example.test/?id=1&audience=https%3A%2F%2Fdev.example.test%2Favisos", "solicitud",
        ))
        self.http.assert_called_with(self.url, "identidad", {})

    def test_envio_usa_tag_y_paquete_de_la_version_final(self):
        self.github.side_effect = [self.release, {"object": {"type": "tag", "sha": "c" * 40}}, self.ref]
        self.http.side_effect = [
            (200, {"value": "identidad"}), (202, {"release_id": "id", "duplicate": False, "queued_recipients": 1}),
        ]
        aviso.ejecutar(True)
        self.http.assert_called_with(self.url, "identidad", {
            "schema_version": 1, "distribution_key": "native-ios-legacy",
            "version": "1.2.3", "tag": "1.2.3", "source_commit": "a" * 40,
            "github_release_id": "42", "artifact_sha256": "b" * 64,
            "workflow_run_id": "25", "workflow_run_attempt": "2",
        })
        self.assertIn("en cola", self.salida.getvalue())
        self.assertNotIn("identidad", self.salida.getvalue())

    def test_no_hay_envio_ante_destino_contexto_o_version_incorrectos(self):
        for clave, valor in [
            ("DEV_URL", "https://otro.example.test"), ("GITHUB_REPOSITORY", "otro/repo"),
            ("GITHUB_EVENT_NAME", "push"), ("GITHUB_REF", "refs/heads/prueba"),
            ("CANDIDATE_BRANCH", "release/1.2.3-rc.1"), ("RELEASE_VERSION", "1.2.3-rc.1"),
            ("RELEASE_VERSION", "v1.2.3"), ("RELEASE_VERSION", "01.2.3"),
        ]:
            with self.subTest(clave=clave), patch.dict(os.environ, {clave: valor}), self.assertRaises(SystemExit):
                aviso.ejecutar(True)
        self.github.assert_not_called()
        self.http.assert_not_called()

    def test_rechaza_borrador_preliminar_o_paquete_sin_suma(self):
        for cambio in [{"draft": True}, {"prerelease": True}, {"published_at": None}, {"assets": []}]:
            self.github.side_effect = [dict(self.release, **cambio), self.ref]
            with self.subTest(cambio=cambio), self.assertRaises(SystemExit):
                aviso.ejecutar(True)
        self.http.assert_not_called()

    def test_no_reintenta_envio_ni_imprime_respuesta_ante_error(self):
        self.http.side_effect = [(200, {"value": "identidad"}), (403, {"msg": "privado"})]
        with self.assertRaises(SystemExit):
            aviso.ejecutar(True)
        self.assertEqual(self.http.call_count, 2)
        self.assertNotIn("privado", self.salida.getvalue())

    def test_duplicado_no_se_anuncia_como_nuevo(self):
        self.http.side_effect = [
            (200, {"value": "identidad"}), (202, {"release_id": "id", "duplicate": True, "queued_recipients": 1}),
        ]
        aviso.ejecutar(True)
        self.assertIn("ya existía", self.salida.getvalue())
        self.assertNotIn("en cola", self.salida.getvalue())

    def test_un_error_de_validacion_distinto_no_confirma_la_prueba(self):
        self.http.side_effect = [
            (401, {"msg": "GitHub OIDC identity required"}),
            (200, {"value": "identidad"}), (422, {"detail": []}),
        ]
        with self.assertRaises(SystemExit):
            aviso.ejecutar(False)

    def test_si_no_se_reconoce_el_servicio_no_se_pide_el_token(self):
        self.http.return_value = (403, {})
        with self.assertRaises(SystemExit):
            aviso.ejecutar(False)
        self.http.assert_called_once_with(self.url, None, {})


class TransporteTests(unittest.TestCase):
    def test_control_sin_credenciales_identificable_y_sin_registrar_html(self):
        cabeceras = Message()
        cabeceras["Content-Type"] = "text/html"
        cabeceras["cf-ray"] = "privado"
        error = HTTPError("https://example.test", 403, "Forbidden", cabeceras, io.BytesIO(b"<p>privado</p>"))
        with patch.dict(os.environ, GITHUB_RUN_ID="25", GITHUB_RUN_ATTEMPT="2"), \
                patch.object(aviso.urllib.request, "build_opener") as abrir, \
                contextlib.redirect_stdout(io.StringIO()) as salida:
            abrir.return_value.open.side_effect = error
            self.assertEqual(aviso.solicitud(error.url, None, {}), (403, {}))
            peticion = abrir.return_value.open.call_args.args[0]
            self.assertEqual(peticion.get_header("X-request-id"), "gh-25-2")
            self.assertFalse(peticion.has_header("Authorization"))
            self.assertEqual(peticion.data, b"{}")
            self.assertNotIn("privado", salida.getvalue())
            self.assertIsInstance(abrir.call_args.args[0], aviso.SinRedireccion)
