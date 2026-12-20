# Copyright (c) 2026 Juan Luis Barrancos (GitHub: ChanLixs-Eng). Todos los derechos reservados.
# Muestra de portafolio. Prohibido copiar, modificar o reutilizar sin autorización escrita del autor.
# Ver el archivo LICENSE.
"""
Adaptador para WhatsApp Cloud API (Meta). Usa el mismo cerebro que bot.py.

Flujo:
  1. Meta envía cada mensaje del cliente a POST /webhook.
  2. Este servidor llama a responder(numero, texto) de bot.py.
  3. La respuesta se envía de vuelta por la Graph API.

Variables de entorno necesarias (las da Meta for Developers > WhatsApp > API Setup):
  WA_TOKEN            token de acceso permanente del sistema
  WA_PHONE_NUMBER_ID  ID del número de teléfono de WhatsApp Business
  WA_VERIFY_TOKEN     palabra secreta que tú eliges y pegas en la configuración del webhook

Para pruebas locales expón el puerto con `ngrok http 8080` y registra la URL
https://xxxx.ngrok.app/webhook en Meta. En producción, cualquier VPS con HTTPS.

Uso:
    python whatsapp_webhook.py
"""

from __future__ import annotations

import json
import os
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import bot

WA_TOKEN = os.environ.get("WA_TOKEN", "")
WA_PHONE_NUMBER_ID = os.environ.get("WA_PHONE_NUMBER_ID", "")
WA_VERIFY_TOKEN = os.environ.get("WA_VERIFY_TOKEN", "cambia-esta-clave")
PUERTO = int(os.environ.get("WA_PUERTO", "8080"))
GRAPH_URL = "https://graph.facebook.com/v21.0"


def enviar_whatsapp(numero: str, texto: str) -> None:
    cuerpo = json.dumps({
        "messaging_product": "whatsapp",
        "to": numero,
        "type": "text",
        "text": {"body": texto[:4096]},
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{GRAPH_URL}/{WA_PHONE_NUMBER_ID}/messages",
        data=cuerpo,
        headers={"Authorization": f"Bearer {WA_TOKEN}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        r.read()


def extraer_mensajes(payload: dict) -> list[tuple[str, str]]:
    """Devuelve [(numero, texto)] de un payload de Meta; ignora estados de entrega."""
    salida = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            valor = change.get("value", {})
            for msg in valor.get("messages", []):
                if msg.get("type") == "text":
                    salida.append((msg["from"], msg["text"]["body"]))
                else:
                    salida.append((msg["from"], "[El cliente envió un archivo o audio que no puedo leer]"))
    return salida


class Handler(BaseHTTPRequestHandler):
    def _responder(self, codigo: int, texto: str = "") -> None:
        cuerpo = texto.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):  # verificación del webhook por parte de Meta
        url = urlparse(self.path)
        if url.path != "/webhook":
            return self._responder(404)
        q = parse_qs(url.query)
        if q.get("hub.mode") == ["subscribe"] and q.get("hub.verify_token") == [WA_VERIFY_TOKEN]:
            return self._responder(200, q.get("hub.challenge", [""])[0])
        return self._responder(403, "token de verificación incorrecto")

    def do_POST(self):
        if urlparse(self.path).path != "/webhook":
            return self._responder(404)
        largo = int(self.headers.get("Content-Length", 0))
        try:
            payload = json.loads(self.rfile.read(largo) or b"{}")
        except json.JSONDecodeError:
            return self._responder(400)

        # Meta reintenta si no respondemos rápido: contestamos 200 primero y procesamos después.
        self._responder(200)
        for numero, texto in extraer_mensajes(payload):
            resultado = bot.responder(numero, texto)
            respuesta = resultado["respuesta"] if resultado["ok"] else "Disculpa, tuve un problema técnico. Un asesor te escribirá pronto."
            try:
                enviar_whatsapp(numero, respuesta)
            except Exception as e:  # noqa: BLE001 - no queremos tumbar el webhook
                print(f"[error al enviar a {numero}] {e}")


def main() -> None:
    faltan = [n for n, v in [("WA_TOKEN", WA_TOKEN), ("WA_PHONE_NUMBER_ID", WA_PHONE_NUMBER_ID)] if not v]
    if faltan:
        print("Faltan variables de entorno:", ", ".join(faltan))
        print("Sigue README.md > Conectar a WhatsApp real.")
        return
    print(f"Webhook de WhatsApp escuchando en http://0.0.0.0:{PUERTO}/webhook")
    ThreadingHTTPServer(("0.0.0.0", PUERTO), Handler).serve_forever()


if __name__ == "__main__":
    main()
