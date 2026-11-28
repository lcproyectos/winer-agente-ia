import os
import re
import base64
import requests
from flask import Flask, request
from groq import Groq
from conocimiento import PROMPT_SISTEMA

app = Flask(__name__)

GROQ_API_KEY = (os.environ.get("GROQ_API_KEY") or "").strip()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
WHATSAPP_TOKEN = (os.environ.get("WHATSAPP_TOKEN") or "").strip()
WHATSAPP_PHONE_ID = (os.environ.get("WHATSAPP_PHONE_ID") or "").strip()
VERIFY_TOKEN = (os.environ.get("VERIFY_TOKEN") or "winer2026").strip()
SHEETS_URL = (os.environ.get("SHEETS_URL") or "").strip()

REPO_TREE_API = "https://github.com"

groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
historial_chats = {}
pdf_cache = None

def obtener_pdf_bytes():
    global pdf_cache
    if pdf_cache:
        return pdf_cache
    try:
        tree_res = requests.get(REPO_TREE_API, timeout=10)
        if tree_res.status_code == 200:
            for item in tree_res.json().get("tree", []):
                if item.get("path", "").lower().endswith(".pdf"):
                    blob_url = item.get("url")
                    blob_res = requests.get(blob_url, timeout=20)
                    if blob_res.status_code == 200:
                        contenido_b64 = blob_res.json().get("content", "")
                        pdf_cache = base64.b64decode(contenido_b64)
                        return pdf_cache
    except Exception as e:
        print("Error obteniendo PDF:", e)
    return None

def consultar_pedidos_sheets():
    if not SHEETS_URL:
        return ""
    try:
        r = requests.get(SHEETS_URL, timeout=5)
        if r.status_code == 200:
            return f"\nBASE DE DATOS ACTUAL DE PEDIDOS (Orden, RUT, Cliente, Estado, Fecha): {r.text}"
    except Exception:
        pass
    return ""

def guardar_lead_sheets(canal, contacto, datos_str):
    if not SHEETS_URL:
        return
    try:
        it = iter(datos_str.split("|"))
        next(it, None)
        nombre = next(it, "Cliente").strip()
        comuna = next(it, "Por definir").strip()
        detalle = next(it, "").strip()
        monto = next(it, "0").strip()
        payload = {
            "canal": canal,
            "nombre": nombre,
            "contacto": contacto,
            "comuna": comuna,
            "detalle": detalle,
            "monto": monto,
            "estado": "Visita Rectificación Agendada"
        }
        requests.post(SHEETS_URL, json=payload, timeout=5)
    except Exception:
        pass

def generar_respuesta_ia(mensajes_sistema, historial):
    if groq_client:
        try:
            modelos_groq = [
                m.id for m in groq_client.models.list().data
                if ("llama" in m.id.lower() or "qwen" in m.id.lower()) and "guard" not in m.id.lower()
            ]
            modelo_elegido = next(iter(modelos_groq), "llama-3.1-8b-instant")
            mensajes = [{"role": "system", "content": mensajes_sistema}] + historial
            chat = groq_client.chat.completions.create(
                messages=mensajes,
                model=modelo_elegido,
                temperature=0.4,
                max_tokens=700
            )
            primera = next(iter(chat.choices))
            return primera.message.content
        except Exception as e:
            print("Error Groq:", e)

    if GEMINI_API_KEY:
        try:
            conversacion = "\n".join([f"{m['role']}: {m['content']}" for m in historial])
            host = "generativelanguage" + ".googleapis.com"
            endpoint = f"https://{host}/v1beta/models/gemini-2.5-flash:generateContent"
            res = requests.post(
                endpoint,
                params={"key": GEMINI_API_KEY},
                json={
                    "system_instruction": {"parts": [{"text": mensajes_sistema}]},
                    "contents": [{"parts": [{"text": conversacion}]}]
                },
                timeout=12
            )
            if res.status_code == 200:
                datos = res.json()
                cand = next(iter(datos.get("candidates", [])))
                parte = next(iter(cand.get("content", {}).get("parts", [])))
                return parte.get("text", "")
        except Exception as e:
            print("Error Gemini:", e)

    return "Hola! Bienvenido a Winer. En qué medidas o modelos de ventanas PVC te puedo ayudar hoy?"

def procesar_ia(user_id, canal, mensaje_usuario):
    if user_id not in historial_chats:
        historial_chats[user_id] = []
    
    historial_chats[user_id].append({"role": "user", "content": mensaje_usuario})
    if len(historial_chats[user_id]) > 8:
        historial_chats[user_id] = historial_chats[user_id][-8:]

    info_pedidos = ""
    if any(p in mensaje_usuario.lower() for p in ["pedido", "orden", "rut", "win-", "estado", "entrega"]):
        info_pedidos = consultar_pedidos_sheets()

    respuesta = generar_respuesta_ia(PROMPT_SISTEMA + info_pedidos, historial_chats[user_id])
    historial_chats[user_id].append({"role": "assistant", "content": respuesta})

    crm_match = re.search(r"\[GUARDAR_CRM\|(.*?)\]", respuesta)
    if crm_match:
        guardar_lead_sheets(canal, user_id, "GUARDAR_CRM|" + crm_match.group(1))
        respuesta = re.sub(r"\[GUARDAR_CRM\|.*?\]", "", respuesta).strip()

    palabras_clave_pdf = ["catalogo", "catálogo", "pdf", "documento", "foto", "fotos", "imagen", "imagenes", "imágenes", "muestrame", "muéstrame", "ver modelos", "colores"]
    pidio_visual = any(p in mensaje_usuario.lower() for p in palabras_clave_pdf)
    enviar_pdf = pidio_visual or ("[ENVIAR_CATALOGO]" in respuesta)
    respuesta = respuesta.replace("[ENVIAR_CATALOGO]", "").strip()

    return respuesta, enviar_pdf

@app.route("/telegram", methods=["POST"])
def webhook_telegram():
    try:
        data = request.json or {}
        if "message" in data and "text" in data["message"]:
            chat_id = str(data["message"]["chat"]["id"])
            texto = data["message"]["text"]
            respuesta, enviar_pdf = procesar_ia(chat_id, "Telegram", texto)
            
            requests.post(f"https://telegram.org{TELEGRAM_TOKEN}/sendMessage", json={
                "chat_id": chat_id, "text": respuesta
            })
            if enviar_pdf:
                pdf_bytes = obtener_pdf_bytes()
                if pdf_bytes:
                    requests.post(
                        f"https://telegram.org{TELEGRAM_TOKEN}/sendDocument",
                        data={"chat_id": chat_id, "caption": "📘 Catálogo Oficial de Sistemas de PVC Winer (16 Páginas)"},
                        files={"document": ("Catalogo_Winer_PVC.pdf", pdf_bytes, "application/pdf")}
                    )
    except Exception as e:
        print("Error general Telegram:", e)
    return "OK", 200

@app.route("/whatsapp", methods=["GET", "POST"])
def webhook_whatsapp():
    if request.method == "GET":
        if request.args.get("hub.verify_token") == VERIFY_TOKEN:
            return request.args.get("hub.challenge")
        return "Token inválido", 403

    data = request.json or {}
    try:
        entry = next(iter(data.get("entry", [])))
        change = next(iter(entry.get("changes", [])))
        value = change.get("value", {})
        if "messages" in value:
            msg = next(iter(value["messages"]))
            telefono = msg["from"]
            if msg["type"] == "text":
                texto = msg["text"]["body"]
                respuesta, enviar_pdf = procesar_ia(telefono, "WhatsApp", texto)
                
                headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}"}
                url_wa = f"https://facebook.com{WHATSAPP_PHONE_ID}/messages"
                
                requests.post(url_wa, headers={**headers, "Content-Type": "application/json"}, json={
                    "messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": respuesta}
                })
                if enviar_pdf:
                    pdf_bytes = obtener_pdf_bytes()
                    if pdf_bytes:
                        media_res = requests.post(
                            f"https://facebook.com{WHATSAPP_PHONE_ID}/media",
                            headers=headers,
                            data={"messaging_product": "whatsapp"},
                            files={"file": ("Catalogo_Winer_PVC.pdf", pdf_bytes, "application/pdf")}
                        )
                        media_id = media_res.json().get("id")
                        if media_id:
                            requests.post(url_wa, headers={**headers, "Content-Type": "application/json"}, json={
                                "messaging_product": "whatsapp",
                                "to": telefono,
                                "type": "document",
                                "document": {
                                    "id": media_id,
                                    "filename": "Catalogo_Winer_PVC.pdf",
                                    "caption": "📘 Catálogo Oficial de Sistemas de PVC Winer (16 Páginas)"
                                }
                            })
    except Exception as e:
        print("Error WhatsApp:", e)
    return "OK", 200

@app.route("/", methods=["GET"])
def home():
    return "Agente IA Winer Activo 24/7 (Groq + Gemini)", 200

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
