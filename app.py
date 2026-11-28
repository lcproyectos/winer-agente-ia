import os, re, base64, requests
from flask import Flask, request
from groq import Groq

app = Flask(__name__)

GROQ_API_KEY = (os.environ.get("GROQ_API_KEY") or "").strip()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
WHATSAPP_TOKEN = (os.environ.get("WHATSAPP_TOKEN") or "").strip()
WHATSAPP_PHONE_ID = (os.environ.get("WHATSAPP_PHONE_ID") or "").strip()
VERIFY_TOKEN = (os.environ.get("VERIFY_TOKEN") or "winer2026").strip()
SHEETS_URL = (os.environ.get("SHEETS_URL") or "").strip()

GH_API = "".join(["https://", "api.", "github", ".com/repos/lcproyectos/winer-agente-ia/git/trees/main"])
DRIVE_URL = "".join(["https://", "drive.", "google", ".com/file/d/1oJeL_M9UJk9HdAJyICChiSfZTlWcZJi6/view?usp=sharing"])

PROMPT_SISTEMA = """Eres el Asesor Oficial de WINER (ERYAP Grup, certificado IFT Rosenheim Alemania, ISO 9001). Responde en español cercano, con viñetas (•) y emojis moderados. PROHIBIDO usar tablas con barras (|).
CATÁLOGO WINER (16 págs):
• Serie ER 80 (80mm, Pág 4): Marco ER 8001, Hoja ER 8003, vidrios 24-50mm.
• Serie ER 70 Super (70mm, Pág 5): Marco ER 7010, Hoja ER 7013, junquillos 4-38mm.
• Serie ER 60 (60mm, Págs 6-7): Marco ER 6001/6018, Hoja ER 6004/6020.
• Sürme-Sliding (Corredera, Págs 8-9): Rieles dobles/triples con opción mosquitero.
• Slide-Tech (Corredera Aislada, Págs 11-13): Marco 150mm (S-1039), Hoja 77mm (S-1040), ahorro 50% climatización.
• 12 Colores (Pág 14): Blanco, Beige, Plata, Gris Carbón, Gris Antracita, Negro, Negro Jet, Visón, Roble Antiguo, Roble Dorado, Nogal, Caoba.
PRECIOS REFERENCIALES (+ IVA por m² Termopanel): Corredera $145.000 | Slide-Tech $195.000 | Proyectante $185.000 | Oscilobatiente $210.000 | Puerta Terraza $230.000 | Foliado color +20% | Cristal Antiruido +25%.
CATÁLOGO/FOTOS: NUNCA digas "no puedo adjuntar archivos". Si piden fotos, modelos, colores o catálogo PDF, di: "Aquí tienes nuestro Catálogo Técnico Oficial WINER adjunto en este chat" e indica la página, terminando con: [ENVIAR_CATALOGO]
ROLES: 1) Cotizador: pide apertura, medidas (cm/m) y color; mínimo 1 m² por ventana; aclara que el valor es referencial sujeto a rectificación en obra. Si dan Nombre y Comuna para visita, termina con: [GUARDAR_CRM|Nombre|Comuna|Detalle|Monto] 2) B2B (+10 ventanas): pide Nombre, Empresa, Correo y Teléfono. 3) Postventa: consulta base de pedidos por Orden (WIN-101) o RUT. 4) Modo Taller: responde con códigos exactos."""

groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
historial_chats = {}
pdf_cache = None

def obtener_pdf_bytes():
    global pdf_cache
    if pdf_cache:
        return pdf_cache
    try:
        r = requests.get(GH_API, timeout=10)
        if r.status_code == 200:
            for item in r.json().get("tree", []):
                if item.get("path", "").lower().endswith(".pdf"):
                    b = requests.get(item.get("url"), timeout=20)
                    if b.status_code == 200:
                        pdf_cache = base64.b64decode(b.json().get("content", ""))
                        return pdf_cache
    except Exception as e:
        print("Error PDF:", e)
    return None

def consultar_pedidos_sheets():
    if not SHEETS_URL:
        return ""
    try:
        r = requests.get(SHEETS_URL, timeout=5)
        if r.status_code == 200:
            return f"\nPEDIDOS: {r.text}"
    except Exception:
        pass
    return ""

def guardar_lead_sheets(canal, contacto, datos_str):
    if not SHEETS_URL:
        return
    try:
        it = iter(datos_str.split("|"))
        next(it, None)
        payload = {
            "canal": canal,
            "nombre": next(it, "Cliente").strip(),
            "contacto": contacto,
            "comuna": next(it, "Por definir").strip(),
            "detalle": next(it, "").strip(),
            "monto": next(it, "0").strip(),
            "estado": "Visita Rectificación Agendada"
        }
        requests.post(SHEETS_URL, json=payload, timeout=5)
    except Exception:
        pass

def generar_respuesta_ia(mensajes_sistema, historial):
    if groq_client:
        try:
            mods = [m.id for m in groq_client.models.list().data if ("llama" in m.id.lower() or "qwen" in m.id.lower()) and "guard" not in m.id.lower()]
            chat = groq_client.chat.completions.create(
                messages=[{"role": "system", "content": mensajes_sistema}] + historial,
                model=next(iter(mods), "llama-3.1-8b-instant"),
                temperature=0.4,
                max_tokens=700
            )
            return next(iter(chat.choices)).message.content
        except Exception as e:
            print("Error Groq:", e)
    if GEMINI_API_KEY:
        try:
            conv = "\n".join([f"{m['role']}: {m['content']}" for m in historial])
            url = "https://generativelanguage" + "://"
            res = requests.post(url, params={"key": GEMINI_API_KEY}, json={"system_instruction": {"parts": [{"text": mensajes_sistema}]}, "contents": [{"parts": [{"text": conv}]}]}, timeout=12)
            if res.status_code == 200:
                cand = next(iter(res.json().get("candidates", [])))
                return next(iter(cand.get("content", {}).get("parts", []))).get("text", "")
        except Exception as e:
            print("Error Gemini:", e)
    return "¡Hola! 👋 Bienvenido a Winer. ¿En qué medidas o modelos de ventanas PVC te puedo ayudar hoy?"

def procesar_ia(user_id, canal, mensaje_usuario):
    historial_chats.setdefault(user_id, []).append({"role": "user", "content": mensaje_usuario})
    historial_chats[user_id] = historial_chats[user_id][-8:]
    info = consultar_pedidos_sheets() if any(p in mensaje_usuario.lower() for p in ["pedido", "orden", "rut", "win-", "estado", "entrega"]) else ""
    resp = generar_respuesta_ia(PROMPT_SISTEMA + info, historial_chats[user_id])
    historial_chats[user_id].append({"role": "assistant", "content": resp})
    crm = re.search(r"\[GUARDAR_CRM\|(.*?)\]", resp)
    if crm:
        guardar_lead_sheets(canal, user_id, "GUARDAR_CRM|" + crm.group(1))
        resp = re.sub(r"\[GUARDAR_CRM\|.*?\]", "", resp).strip()
    claves = ["catalogo", "catálogo", "pdf", "documento", "foto", "fotos", "imagen", "imagenes", "muestrame", "muéstrame", "colores"]
    enviar_pdf = any(p in mensaje_usuario.lower() for p in claves) or ("[ENVIAR_CATALOGO]" in resp)
    resp = resp.replace("[ENVIAR_CATALOGO]", "").strip()
    return resp, enviar_pdf

@app.route("/telegram", methods=["POST"])
def webhook_telegram():
    try:
        data = request.json or {}
        if "message" in data and "text" in data["message"]:
            cid = str(data["message"]["chat"]["id"])
            resp, pdf = procesar_ia(cid, "Telegram", data["message"]["text"])
            requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", json={"chat_id": cid, "text": resp})
            if pdf:
                b = obtener_pdf_bytes()
                if b:
                    requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendDocument", data={"chat_id": cid, "caption": "📘 Catálogo Oficial WINER (16 Págs)"}, files={"document": ("Catalogo_Winer_PVC.pdf", b, "application/pdf")})
                else:
                    requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", json={"chat_id": cid, "text": f"📄 Descarga nuestro Catálogo Oficial aquí: {DRIVE_URL}"})
    except Exception as e:
        print("Error TG:", e)
    return "OK", 200

@app.route("/whatsapp", methods=["GET", "POST"])
def webhook_whatsapp():
    if request.method == "GET":
        return request.args.get("hub.challenge") if request.args.get("hub.verify_token") == VERIFY_TOKEN else ("Token inválido", 403)
    try:
        data = request.json or {}
        val = next(iter(next(iter(data.get("entry", []))).get("changes", []))).get("value", {})
        if "messages" in val:
            msg = next(iter(val["messages"]))
            tel = msg["from"]
            if msg["type"] == "text":
                resp, pdf = procesar_ia(tel, "WhatsApp", msg["text"]["body"])
                hdr = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
                url_wa = f"https://facebook.com{WHATSAPP_PHONE_ID}/messages"
                requests.post(url_wa, headers={**hdr, "Content-Type": "application/json"}, json={"messaging_product": "whatsapp", "to": tel, "type": "text", "text": {"body": resp}})
                if pdf:
                    b = obtener_pdf_bytes()
                    if b:
                        m = requests.post(f"https://facebook.com{WHATSAPP_PHONE_ID}/media", headers=hdr, data={"messaging_product": "whatsapp"}, files={"file": ("Catalogo_Winer_PVC.pdf", b, "application/pdf")}).json().get("id")
                        if m:
                            requests.post(url_wa, headers={**hdr, "Content-Type": "application/json"}, json={"messaging_product": "whatsapp", "to": tel, "type": "document", "document": {"id": m, "filename": "Catalogo_Winer_PVC.pdf", "caption": "📘 Catálogo Oficial WINER"}})
                    else:
                        requests.post(url_wa, headers={**hdr, "Content-Type": "application/json"}, json={"messaging_product": "whatsapp", "to": tel, "type": "text", "text": {"body": f"📄 Catálogo Oficial WINER: {DRIVE_URL}"}})
    except Exception as e:
        print("Error WA:", e)
    return "OK", 200

WAHA_URL = (os.environ.get("WAHA_URL") or "").strip().rstrip("/")
WAHA_KEY = (os.environ.get("WAHA_KEY") or "winer2026").strip()

@app.route("/waha", methods=["POST"])
def webhook_waha():
    try:
        data = request.json or {}
        if data.get("event") != "message":
            return "OK", 200
        payload = data.get("payload") or {}
        if payload.get("fromMe"):
            return "OK", 200
        chat_id = str(payload.get("from") or "")
        texto = str(payload.get("body") or "").strip()
        if not chat_id or not texto or "@g.us" in chat_id:
            return "OK", 200

        resp, pdf = procesar_ia(chat_id, "WhatsApp", texto)
        hdr = {"X-Api-Key": WAHA_KEY, "Content-Type": "application/json"}
        requests.post(f"{WAHA_URL}/api/sendText", headers=hdr, json={
            "session": "default", "chatId": chat_id, "text": resp
        }, timeout=10)
        if pdf:
            requests.post(f"{WAHA_URL}/api/sendFile", headers=hdr, json={
                "session": "default",
                "chatId": chat_id,
                "caption": "📘 Catálogo Oficial de Sistemas de PVC Winer (16 Págs)",
                "file": {
                    "mimetype": "application/pdf",
                    "filename": "Catalogo_Winer_PVC.pdf",
                    "url": "https://githubusercontent.com"
                }
            }, timeout=20)
    except Exception as e:
        print("Error WAHA:", e)
    return "OK", 200

WAHA_URL = (os.environ.get("WAHA_URL") or "").strip().rstrip("/")
WAHA_KEY = (os.environ.get("WAHA_KEY") or "winer2026").strip()

@app.route("/waha", methods=["POST"])
def webhook_waha():
    try:
        data = request.json or {}
        if data.get("event") != "message":
            return "OK", 200
        payload = data.get("payload") or {}
        if payload.get("fromMe"):
            return "OK", 200
        chat_id = str(payload.get("from") or "")
        texto = str(payload.get("body") or "").strip()
        if not chat_id or not texto or "@g.us" in chat_id:
            return "OK", 200

        resp, pdf = procesar_ia(chat_id, "WhatsApp", texto)
        hdr = {"X-Api-Key": WAHA_KEY, "Content-Type": "application/json"}
        requests.post(f"{WAHA_URL}/api/sendText", headers=hdr, json={
            "session": "default", "chatId": chat_id, "text": resp
        }, timeout=10)
        if pdf:
            b = obtener_pdf_bytes()
            if b:
                b64_pdf = base64.b64encode(b).decode("utf-8")
                requests.post(f"{WAHA_URL}/api/sendFile", headers=hdr, json={
                    "session": "default",
                    "chatId": chat_id,
                    "caption": "📘 Catálogo Oficial de Sistemas de PVC Winer (16 Págs)",
                    "file": {
                        "mimetype": "application/pdf",
                        "filename": "Catalogo_Winer_PVC.pdf",
                        "data": b64_pdf
                    }
                }, timeout=20)
            else:
                requests.post(f"{WAHA_URL}/api/sendText", headers=hdr, json={
                    "session": "default", "chatId": chat_id, "text": f"📄 Descarga nuestro Catálogo Oficial aquí: {DRIVE_URL}"
                }, timeout=10)
    except Exception as e:
        print("Error WAHA:", e)
    return "OK", 200

@app.route("/", methods=["GET"])
def home():
    return "Agente IA Winer Activo 24/7", 200

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
