# Bot de ventas con IA para WhatsApp (demo de portafolio)

Asistente de ventas para una tienda de ropa ficticia de Cochabamba ("Urbana Ropa").
Responde por chat como un vendedor, solo con la información del catálogo, registra
prospectos y deriva a una persona cuando hace falta. El mismo "cerebro" sirve para la
interfaz web de demostración y para WhatsApp real (Cloud API de Meta).

## Demostración

![Demostración del bot](capturas/demo-bot-urbana-ropa.gif)

| Consulta de catálogo | Reserva y prospecto registrado | Derivación a una persona |
|---|---|---|
| ![Consulta de catálogo](capturas/1-catalogo-y-consulta.jpg) | ![Reserva](capturas/2-reserva-y-prospecto-registrado.jpg) | ![Derivación](capturas/3-derivacion-a-persona.jpg) |

Los datos de la tienda, los productos y los clientes de la demostración son ficticios.

## Qué hace

- Responde precios, tallas, colores, stock, promociones, envíos y formas de pago.
- No inventa: si algo no está en `catalogo.json`, lo dice y ofrece lo más parecido.
- Cuando el cliente quiere comprar o reservar, pide nombre y WhatsApp y lo guarda en `leads.csv`.
- Deriva a una persona (y lo anota en `derivaciones.csv`) si el cliente lo pide, tiene un reclamo,
  quiere pedidos al por mayor o pide algo fuera del catálogo.
- Panel web simple con los prospectos y derivaciones registrados.

## Archivos

| Archivo | Para qué sirve |
|---|---|
| `bot.py` | Servidor web + lógica del bot (llamadas a Claude, herramientas, registro en CSV). |
| `catalogo.json` | Datos del negocio: productos, stock, horario, envíos, pagos, preguntas frecuentes. Es lo único que hay que editar para adaptar el bot a otra tienda. |
| `web/index.html` | Interfaz tipo WhatsApp para la demo y panel del negocio. |
| `whatsapp_webhook.py` | Adaptador para conectar el bot a un número real de WhatsApp Business. |
| `leads.csv` / `derivaciones.csv` | Se crean solos cuando el bot registra un prospecto o deriva una conversación. |

## Cómo correrlo

Requisitos: Python 3.12 o superior.

Desde la carpeta del proyecto:

```powershell
pip install -r requirements.txt
```

Credenciales de Anthropic (una vez):

```powershell
ant auth login
```

o bien define la variable `ANTHROPIC_API_KEY` con una clave creada en la Consola de Anthropic.
Si no tienes cuenta en la Consola, la demo también corre sin IA para ver la interfaz:

```powershell
$env:BOT_MODO_SIMULADO = "1"
```

Arrancar:

```powershell
python bot.py
```

Abre http://localhost:8000 en el navegador.

## Cómo adaptarlo a un cliente real

1. Reemplaza el contenido de `catalogo.json` con los productos y condiciones del negocio.
2. Ajusta el tono o las reglas en `construir_system_prompt()` dentro de `bot.py` si el cliente quiere algo distinto (por ejemplo, responder en otro idioma o pedir dirección de entrega).
3. Si el cliente quiere ver los prospectos en Google Sheets en vez de un CSV, se reemplaza la función `registrar_prospecto` por una escritura a la hoja (vía la API de Google Sheets).

## Conectar a WhatsApp real

1. Crear una app en Meta for Developers y activar el producto WhatsApp.
2. Copiar el token permanente y el ID del número en las variables `WA_TOKEN` y `WA_PHONE_NUMBER_ID`.
3. Elegir una palabra secreta y ponerla en `WA_VERIFY_TOKEN`.
4. Exponer el puerto 8080 con HTTPS (para pruebas: `ngrok http 8080`) y registrar `https://TU-DOMINIO/webhook` como webhook, suscrito al evento `messages`.
5. Correr `python whatsapp_webhook.py` y escribir al número desde cualquier celular.

El webhook contesta 200 a Meta de inmediato y procesa el mensaje después, como pide Meta para evitar reintentos.

## Detalles técnicos

- Modelo: `claude-opus-5-5` por la API de Anthropic (SDK oficial de Python), con esfuerzo bajo para respuestas rápidas y económicas.
- El catálogo va en el prompt del sistema con caché de prompt, así cada mensaje cuesta una fracción.
- Las acciones del bot (registrar prospecto, derivar) son herramientas con esquema estricto: Claude decide cuándo llamarlas y el código las ejecuta, con un tope de vueltas por mensaje.
- El historial de cada conversación se mantiene en memoria por sesión (en producción: base de datos o Redis).
- Se activa la opción de respaldo automático del lado del servidor (`fallbacks`): si el modelo principal declina una consulta, la API la reintenta con un modelo alternativo en la misma llamada.

## Autor y licencia

Desarrollado por **Juan Luis Barrancos** ([GitHub](https://github.com/ChanLixs-Eng) · [LinkedIn](https://www.linkedin.com/in/juan-luis-barrancos-878686290)).

© 2026 Juan Luis Barrancos. Todos los derechos reservados.

Este repositorio es una muestra de portafolio. Puedes ver el código y ejecutarlo para evaluarlo, pero no está permitido copiarlo, modificarlo, redistribuirlo ni usarlo en otros proyectos sin autorización escrita del autor. El detalle está en el archivo [LICENSE](LICENSE).

¿Necesitas un bot como este para tu negocio? Escríbeme por LinkedIn.
