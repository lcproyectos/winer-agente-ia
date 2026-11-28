import os
import re
import requests
from flask import Flask, request
from groq import Groq
from conocimiento import PROMPT_SISTEMA, FOTOS_WINER

app = Flask(__name__)

GROQ_API_KEY = os.environ.get("GROQ_API_KEY")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
WHATSAPP_TOKEN = os.environ.get("WHATSAPP_TOKEN")
WHATSAPP_PHONE_ID = os.environ.get("WHATSAPP_PHONE_ID")
VERIFY_TOKEN = os.environ.get("VERIFY_TOKEN", "winer2026")
SHEETS_URL = os.environ.get("SHEETS_URL")

groq_client = Groq(api_key=GROQ_API_KEY) if GROQ_API_KEY else None
historial_chats = {}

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
        partes = datos_str.split("|")
        nombre = partes.strip() if len(partes) > 1 else "Cliente"
        comuna = partes.strip() if len(partes) > 2 else "Por definir"
        detalle = partes.strip() if len(partes) > 3 else ""
        monto = partes.strip() if len(partes) > 4 else "0"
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
            mensajes = [{"role": "system", "content": mensajes_sistema}] + historial
            chat = groq_client.chat.completions.create(
                messages=mensajes,
                model="llama-3.1-8b-instant",
                temperature=0.4,
                max_tokens=700
            )
            primera_opcion = next(iter(chat.choices))
            return primera_opcion.message.content
        except Exception as e:
            print("Error Groq:", e)

    if GEMINI_API_KEY:
        try:
            conversacion = "\n".join([f"{m['role']}: {m['content']}" for m in historial])
            base_gemini = "https://googleapis.com"
            res = requests.post(
                base_gemini,
                params={"key": GEMINI_API_KEY},
                json={
                    "system_instruction": {"parts": [{"text": mensajes_sistema}]},
                    "contents": [{"parts": [{"text": conversacion}]}]
                },
                timeout=10
            )
            if res.status_code == 200:
                datos = res.json()
                candidato = next(iter(datos.get("candidates", [])))
                parte = next(iter(candidato.get("content", {}).get("parts", [])))
                return parte.get("text", "")
            else:
                print("Error Gemini HTTP:", res.text)
        except Exception as e:
            print("Error Gemini:", e)

    return "¡Hola! 👋 Bienvenido a **Winer**, especialistas en ventanas y puertas de PVC termoacústicas. ¿En qué medidas o modelos te puedo ayudar hoy?"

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

    foto_url = None
    foto_match = re.search(r"\[FOTO:(ER80|ER70|SLIDE|COLORES)\]", respuesta)
    if foto_match:
        clave = foto_match.group(1)
        foto_url = FOTOS_WINER.get(clave)
        respuesta = re.sub(r"\[FOTO:.*?\]", "", respuesta).strip()

    return respuesta, foto_url

@app.route("/telegram", methods=["POST"])
def webhook_telegram():
    data = request.json or {}
    if "message" in data and "text" in data["message"]:
        chat_id = str(data["message"]["chat"]["id"])
        texto = data["message"]["text"]
        respuesta, foto_url = procesar_ia(chat_id, "Telegram", texto)
        
        requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", json={
            "chat_id": chat_id, "text": respuesta
        })
        if foto_url:
            requests.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto", json={
                "chat_id": chat_id, "photo": foto_url
            })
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
                respuesta, foto_url = procesar_ia(telefono, "WhatsApp", texto)
                
                headers = {"Authorization": f"Bearer {WHATSAPP_TOKEN}", "Content-Type": "application/json"}
                url_wa = f"https://facebook.com{WHATSAPP_PHONE_ID}/messages"
                
                requests.post(url_wa, headers=headers, json={
                    "messaging_product": "whatsapp", "to": telefono, "type": "text", "text": {"body": respuesta}
                })
                if foto_url:
                    requests.post(url_wa, headers=headers, json={
                        "messaging_product": "whatsapp", "to": telefono, "type": "image", "image": {"link": foto_url}
                    })
    except Exception as e:
        print("Error WhatsApp:", e)
    return "OK", 200

@app.route("/", methods=["GET"])
def home():
    return "Agente IA Winer Activo 24/7 (Groq + Gemini)", 200

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
