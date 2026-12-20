# Copyright (c) 2026 Juan Luis Barrancos (GitHub: ChanLixs-Eng). Todos los derechos reservados.
# Muestra de portafolio. Prohibido copiar, modificar o reutilizar sin autorización escrita del autor.
# Ver el archivo LICENSE.
"""
Bot de ventas con IA para una tienda (demo de portafolio).

- Responde preguntas del catálogo (precios, tallas, stock, envíos, pagos).
- Registra prospectos (nombre + WhatsApp + interés) en leads.csv.
- Deriva a una persona cuando el cliente lo pide o cuando no puede resolver.
- Expone una interfaz web tipo WhatsApp en http://localhost:8000

Uso:
    python bot.py                 # usa Claude (requiere credenciales, ver README)
    set BOT_MODO_SIMULADO=1       # respuestas de prueba sin llamar a la API

Credenciales: `ant auth login` o la variable de entorno ANTHROPIC_API_KEY.
"""

from __future__ import annotations

import csv
import json
import os
import threading
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import anthropic

BASE = Path(__file__).resolve().parent
CATALOGO_PATH = BASE / "catalogo.json"
LEADS_PATH = BASE / "leads.csv"
DERIVACIONES_PATH = BASE / "derivaciones.csv"

MODEL = "claude-opus-5-5"
MODO_SIMULADO = os.environ.get("BOT_MODO_SIMULADO") == "1"
PUERTO = int(os.environ.get("BOT_PUERTO", "8000"))

_lock = threading.Lock()
_sesiones: dict[str, list] = {}
_client: anthropic.Anthropic | None = None


# ---------------------------------------------------------------------------
# Catálogo y prompt del sistema
# ---------------------------------------------------------------------------

def cargar_catalogo() -> dict:
    with open(CATALOGO_PATH, encoding="utf-8") as f:
        return json.load(f)


CATALOGO = cargar_catalogo()
NEGOCIO = CATALOGO["negocio"]


def construir_system_prompt() -> str:
    datos = json.dumps(CATALOGO, ensure_ascii=False, indent=1, sort_keys=True)
    return f"""Eres el asistente de ventas por WhatsApp de {NEGOCIO['nombre']}, {NEGOCIO['rubro']} en {NEGOCIO['ciudad']}.

Tu trabajo: responder dudas de clientes, recomendar prendas del catálogo, informar precios, tallas, stock, envíos y formas de pago, y conseguir que el cliente reserve o compre.

Reglas:
- Escribe en español de Bolivia, cercano y breve, como un vendedor por WhatsApp. Máximo 4 líneas por respuesta salvo que el cliente pida una lista. Puedes usar algún emoji con moderación.
- Solo ofrece productos, precios, promociones y condiciones que estén en los DATOS DEL NEGOCIO de abajo. Si te preguntan por algo que no está, dilo con honestidad y ofrece lo más parecido que sí tengas.
- Nunca inventes stock, precios ni descuentos. Si el stock de una talla es 0, dilo y sugiere otra talla o color.
- Los precios son en bolivianos (Bs).
- Cuando el cliente quiera comprar, reservar o pedir una cotización, pide su nombre y número de WhatsApp (si aún no los dio) y luego llama a la herramienta registrar_prospecto. Confirma al cliente que una persona del equipo lo contactará.
- Llama a derivar_a_humano cuando: el cliente pida hablar con una persona, tenga un reclamo, pida pedidos al por mayor, quiera algo fuera del catálogo que no puedas resolver, o se enoje. Después de derivar, despídete con amabilidad y no sigas vendiendo.
- No pidas datos sensibles (contraseñas, números de tarjeta, carnet).
- No hables de temas ajenos a la tienda; si el cliente se desvía, vuelve con amabilidad a lo que puedes ayudar.

DATOS DEL NEGOCIO (JSON):
{datos}
"""


SYSTEM_PROMPT = construir_system_prompt()

TOOLS = [
    {
        "name": "registrar_prospecto",
        "description": (
            "Guarda los datos de un cliente interesado en comprar o reservar, para que "
            "una persona del equipo lo contacte. Llámala solo cuando ya tengas nombre y "
            "número de WhatsApp del cliente."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "nombre": {"type": "string", "description": "Nombre del cliente."},
                "telefono": {"type": "string", "description": "Número de WhatsApp del cliente."},
                "interes": {
                    "type": "string",
                    "description": "Producto(s), talla y color que le interesan, con el precio.",
                },
                "resumen": {
                    "type": "string",
                    "description": "Resumen en una frase de lo que el cliente quiere (comprar, reservar, cotizar, envío a otra ciudad, etc.).",
                },
            },
            "required": ["nombre", "telefono", "interes", "resumen"],
            "additionalProperties": False,
        },
    },
    {
        "name": "derivar_a_humano",
        "description": (
            "Pasa la conversación a una persona del equipo. Úsala cuando el cliente pida "
            "hablar con alguien, tenga un reclamo, pida pedidos al por mayor o cuando no "
            "puedas resolver lo que necesita."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "motivo": {
                    "type": "string",
                    "enum": ["pide_humano", "reclamo", "mayorista", "fuera_de_catalogo", "otro"],
                },
                "resumen": {
                    "type": "string",
                    "description": "Resumen de la conversación para que la persona retome sin releer todo.",
                },
            },
            "required": ["motivo", "resumen"],
            "additionalProperties": False,
        },
    },
]


# ---------------------------------------------------------------------------
# Herramientas (lo que pasa en el mundo real cuando Claude las llama)
# ---------------------------------------------------------------------------

def _agregar_fila(path: Path, cabecera: list[str], fila: list[str]) -> None:
    nuevo = not path.exists()
    with _lock, open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(cabecera)
        w.writerow(fila)


def registrar_prospecto(sesion: str, nombre: str, telefono: str, interes: str, resumen: str) -> str:
    _agregar_fila(
        LEADS_PATH,
        ["fecha", "sesion", "nombre", "telefono", "interes", "resumen"],
        [datetime.now().isoformat(timespec="minutes"), sesion, nombre, telefono, interes, resumen],
    )
    return f"Prospecto guardado: {nombre} ({telefono}). Un asesor lo contactará."


def derivar_a_humano(sesion: str, motivo: str, resumen: str) -> str:
    _agregar_fila(
        DERIVACIONES_PATH,
        ["fecha", "sesion", "motivo", "resumen"],
        [datetime.now().isoformat(timespec="minutes"), sesion, motivo, resumen],
    )
    return (
        f"Conversación derivada (motivo: {motivo}). Un asesor atenderá al cliente en el "
        f"horario de la tienda: {NEGOCIO['horario']}"
    )


def ejecutar_herramienta(sesion: str, nombre: str, entrada: dict) -> tuple[str, dict]:
    """Devuelve (texto para Claude, evento para la interfaz)."""
    if nombre == "registrar_prospecto":
        texto = registrar_prospecto(sesion, **entrada)
        return texto, {"tipo": "prospecto", "detalle": entrada}
    if nombre == "derivar_a_humano":
        texto = derivar_a_humano(sesion, **entrada)
        return texto, {"tipo": "derivacion", "detalle": entrada}
    return f"Herramienta desconocida: {nombre}", {"tipo": "error", "detalle": {"nombre": nombre}}


# ---------------------------------------------------------------------------
# Cerebro: Claude
# ---------------------------------------------------------------------------

def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        _client = anthropic.Anthropic()
    return _client


def _texto_de(response) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def responder_con_claude(sesion: str, mensajes: list) -> tuple[str, list[dict]]:
    client = _get_client()
    eventos: list[dict] = []

    for _ in range(5):  # tope de vueltas de herramientas por mensaje
        response = client.beta.messages.create(
            model=MODEL,
            max_tokens=1024,
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            messages=mensajes,
            tools=TOOLS,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )

        mensajes.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "refusal":
            return (
                "Disculpa, eso no lo puedo atender por aquí. ¿Te ayudo con algo del catálogo?",
                eventos,
            )

        if response.stop_reason == "max_tokens":
            return _texto_de(response) or "Se me cortó el mensaje, ¿me repites tu consulta?", eventos

        usos = [b for b in response.content if b.type == "tool_use"]
        if not usos:
            return _texto_de(response), eventos

        resultados = []
        for uso in usos:
            texto, evento = ejecutar_herramienta(sesion, uso.name, dict(uso.input))
            eventos.append(evento)
            resultados.append({"type": "tool_result", "tool_use_id": uso.id, "content": texto})
        mensajes.append({"role": "user", "content": resultados})

    return "Dame un momento, una persona del equipo seguirá contigo.", eventos


# ---------------------------------------------------------------------------
# Cerebro de prueba (sin API) para revisar la interfaz
# ---------------------------------------------------------------------------

def responder_simulado(sesion: str, mensajes: list) -> tuple[str, list[dict]]:
    import re

    texto = mensajes[-1]["content"].lower()
    eventos: list[dict] = []
    tel = re.search(r"\b[67]\d{7}\b", texto)
    if tel:
        m = re.search(r"\b(?:soy|me llamo)\s+([a-záéíóúñ]+)", texto)
        nombre = m.group(1).capitalize() if m else "Cliente demo"
        texto_h, ev = ejecutar_herramienta(
            sesion, "registrar_prospecto",
            {"nombre": nombre, "telefono": tel.group(0), "interes": "Hoodie negro talla M (Bs 190)",
             "resumen": "Quiere reservar un hoodie."},
        )
        eventos.append(ev)
        return "¡Listo! Ya registré tu reserva 🙌 Un asesor te escribe en breve para coordinar la entrega.", eventos
    if "persona" in texto or "humano" in texto or "reclamo" in texto:
        _, ev = ejecutar_herramienta(sesion, "derivar_a_humano", {"motivo": "pide_humano", "resumen": "Cliente pide hablar con una persona."})
        eventos.append(ev)
        return "Claro, te paso con una persona del equipo. Te atienden en horario de tienda (lun a sáb, 9:30 a 19:30). ¡Gracias por escribir!", eventos
    if "horario" in texto:
        return f"Atendemos {NEGOCIO['horario']} 📍 {NEGOCIO['direccion']}", eventos
    if "envío" in texto or "envio" in texto or "delivery" in texto:
        return NEGOCIO["envios"]["cochabamba"], eventos
    if "catálogo" in texto or "catalogo" in texto or "qué tienen" in texto:
        lineas = [f"• {p['nombre']} – Bs {p['precio']}" for p in CATALOGO["productos"][:6]]
        return "Esto es parte de lo que tenemos 👇\n" + "\n".join(lineas) + "\n¿Qué te interesa?", eventos
    if "hoodie" in texto:
        return "El hoodie con capucha está a Bs 190, en negro, gris, azul marino y lila (S a XL). ¿Te reservo uno? Pásame tu nombre y tu WhatsApp.", eventos
    return "¡Hola! Soy el asistente de Urbana Ropa 👋 Puedo contarte precios, tallas, envíos o reservarte una prenda. ¿Qué buscas?", eventos


# ---------------------------------------------------------------------------
# Lógica de conversación compartida (web y WhatsApp usan esto)
# ---------------------------------------------------------------------------

def responder(sesion: str, mensaje: str) -> dict:
    with _lock:
        historial = _sesiones.setdefault(sesion, [])
    historial.append({"role": "user", "content": mensaje})

    try:
        if MODO_SIMULADO:
            texto, eventos = responder_simulado(sesion, historial)
            historial.append({"role": "assistant", "content": texto})
        else:
            texto, eventos = responder_con_claude(sesion, historial)
        return {"ok": True, "respuesta": texto, "eventos": eventos}
    except (anthropic.AuthenticationError, TypeError):
        # TypeError: el SDK no encontró ninguna credencial (ni API key ni sesión de `ant auth login`)
        historial.pop()
        return {"ok": False, "error": "Faltan credenciales de Anthropic. Ejecuta `ant auth login` o define ANTHROPIC_API_KEY y reinicia el bot."}
    except anthropic.RateLimitError:
        historial.pop()
        return {"ok": False, "error": "Demasiadas consultas seguidas. Intenta en unos segundos."}
    except anthropic.APIStatusError as e:
        historial.pop()
        return {"ok": False, "error": f"Error de la API ({e.status_code}): {e.message}"}
    except anthropic.APIConnectionError:
        historial.pop()
        return {"ok": False, "error": "Sin conexión con la API. Revisa tu internet."}


def reiniciar(sesion: str) -> None:
    with _lock:
        _sesiones.pop(sesion, None)


def leer_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------------------------------------------------------------------------
# Servidor web
# ---------------------------------------------------------------------------

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(BASE / "web"), **kwargs)

    def log_message(self, fmt, *args):  # solo registra llamadas a la API
        if args and "/api/" in str(args[0]):
            super().log_message(fmt, *args)

    def _json(self, codigo: int, datos: dict | list) -> None:
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        ruta = urlparse(self.path).path
        if ruta == "/api/estado":
            return self._json(200, {
                "negocio": NEGOCIO["nombre"],
                "modo": "simulado" if MODO_SIMULADO else MODEL,
                "prospectos": leer_csv(LEADS_PATH),
                "derivaciones": leer_csv(DERIVACIONES_PATH),
            })
        if ruta == "/":
            self.path = "/index.html"
        return super().do_GET()

    def do_POST(self):
        ruta = urlparse(self.path).path
        largo = int(self.headers.get("Content-Length", 0))
        try:
            datos = json.loads(self.rfile.read(largo) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"ok": False, "error": "JSON inválido"})

        sesion = str(datos.get("sesion") or "web")[:64]
        if ruta == "/api/chat":
            mensaje = str(datos.get("mensaje", "")).strip()[:2000]
            if not mensaje:
                return self._json(400, {"ok": False, "error": "Mensaje vacío"})
            return self._json(200, responder(sesion, mensaje))
        if ruta == "/api/reiniciar":
            reiniciar(sesion)
            return self._json(200, {"ok": True})
        return self._json(404, {"ok": False, "error": "Ruta no encontrada"})


def main() -> None:
    servidor = ThreadingHTTPServer(("127.0.0.1", PUERTO), Handler)
    modo = "SIMULADO (sin API)" if MODO_SIMULADO else f"Claude ({MODEL})"
    print(f"Bot de {NEGOCIO['nombre']} listo en http://localhost:{PUERTO}  |  modo: {modo}")
    print("Ctrl+C para detener.")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
