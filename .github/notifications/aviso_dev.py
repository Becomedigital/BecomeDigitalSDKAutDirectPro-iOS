"""Comprueba el acceso a DEV o solicita un aviso de una versión final publicada."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request


REPO = "Becomedigital/BecomeDigitalSDKAutDirectPro-iOS"
# Fijar el destino de la credencial aun si se cambia el secreto del repositorio.
DEV_SHA256 = "2c5f22056f1a01607c75faaa2175e01688d27b5b52d5606af3ff98587898f88a"


def exigir(condicion, mensaje):
    if not condicion:
        raise SystemExit(mensaje)


def github(ruta):
    return json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/{ruta}"], timeout=30,
    ))


def evento(version, run_id, intento):
    exigir(re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version),
           "Indica una versión final X.Y.Z sin prefijo.")
    release = github(f"releases/tags/{version}")
    exigir(release["tag_name"] == version and not release["draft"]
           and not release["prerelease"] and release["published_at"],
           "Se requiere una versión final publicada.")
    ref = github(f"git/ref/tags/{version}")["object"]
    for _ in range(4):
        if ref["type"] != "tag":
            break
        ref = github("git/tags/" + ref["sha"])["object"]
    exigir(ref["type"] == "commit" and re.fullmatch("[a-f0-9]{40}", ref["sha"]),
           "No se pudo resolver el commit de la versión.")
    archivo = f"BDIdentityVerification-{version}.xcframework.zip"
    sumas = [a["digest"] for a in release["assets"] if a["name"] == archivo and a["state"] == "uploaded"]
    exigir(len(sumas) == 1 and re.fullmatch("sha256:[a-f0-9]{64}", sumas[0] or ""),
           "Falta la suma SHA-256 del paquete de distribución.")
    return {
        "schema_version": 1, "distribution_key": "native-ios-legacy",
        "version": version, "tag": version, "source_commit": ref["sha"],
        "github_release_id": str(release["id"]), "artifact_sha256": sumas[0][7:],
        "workflow_run_id": run_id, "workflow_run_attempt": intento,
    }


class SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def solicitud(url, token, datos=None):
    # Nunca reenviar las credenciales a otra URL ni registrar el cuerpo de la respuesta.
    headers = {"Accept": "application/json", "Authorization": "Bearer " + token}
    cuerpo = None
    if datos is not None:
        headers["Content-Type"] = "application/json"
        cuerpo = json.dumps(datos).encode()
    peticion = urllib.request.Request(url, data=cuerpo, headers=headers)
    cliente = urllib.request.build_opener(SinRedireccion())
    try:
        respuesta = cliente.open(peticion, timeout=270 if cuerpo else 20)
    except urllib.error.HTTPError as error:
        respuesta = error
    with respuesta:
        estado = respuesta.status
        try:
            contenido = json.loads(respuesta.read(65536))
        except (ValueError, UnicodeError):
            contenido = {}
    return estado, contenido if isinstance(contenido, dict) else {}


def identidad(destino):
    url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    separador = "&" if "?" in url else "?"
    estado, respuesta = solicitud(url + separador + urllib.parse.urlencode({"audience": destino}),
                                 os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"])
    token = respuesta.get("value")
    exigir(estado == 200 and isinstance(token, str) and token, f"GitHub no emitió la identidad (HTTP {estado}).")
    return token


def ejecutar(enviar):
    destino = os.environ["DEV_URL"]
    exigir(hashlib.sha256(destino.encode()).hexdigest() == DEV_SHA256, "Falta el destino aprobado de DEV.")
    exigir(os.environ["GITHUB_REPOSITORY"] == REPO and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch"
           and not os.environ.get("CANDIDATE_BRANCH"), "El aviso requiere una ejecución manual sin rama candidata.")
    exigir(not enviar or os.environ["GITHUB_REF"] == "refs/heads/main", "El envío requiere main.")
    datos = evento(os.environ["RELEASE_VERSION"], os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_RUN_ATTEMPT"])
    print(f"Versión publicada {datos['version']} · ID {datos['github_release_id']} · commit {datos['source_commit']}")
    estado, respuesta = solicitud(destino, identidad(destino), datos if enviar else {})
    print(f"Respuesta de DEV · HTTP {estado}")
    if not enviar:
        exigir(estado == 422 and any(error.get("loc") == ["body", "schema_version"]
                                     for error in respuesta.get("detail", []) if isinstance(error, dict)),
               "Se esperaba el rechazo del cuerpo vacío después de autenticar la identidad.")
        print("Identidad aceptada y cuerpo vacío rechazado. No se solicitó ningún envío.")
        return
    total, duplicado = respuesta.get("queued_recipients"), respuesta.get("duplicate")
    exigir(estado == 202 and respuesta.get("release_id") and type(duplicado) is bool
           and type(total) is int and total >= 0, "No se confirmó la recepción. Revisar DEV antes de reintentar.")
    print(f"Destinatarios registrados para la versión: {total}.")
    if duplicado:
        print("El aviso ya existía. No se generaron entregas adicionales.")
    elif not total:
        print("::warning::No se encontró ningún destinatario habilitado.")
    else:
        print("Aviso en cola. La entrega se comprueba por separado.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--enviar", action="store_true")
    try:
        ejecutar(parser.parse_args().enviar)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        raise SystemExit("No se completó la consulta. Revisar la configuración y la conectividad.") from None
