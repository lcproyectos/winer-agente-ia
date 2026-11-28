import os
import re
import requests
from flask import Flask, request
from groq import Groq
from google import genai
from google.genai import types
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
gemini_client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None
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
        payload = {
            "canal": canal,
            "nombre": partes[1].strip() if len(partes) > 1 else "Cliente",
            "contacto": contacto,
            "comuna": partes[2].strip() if len(partes) > 2 else "Por definir",
            "detalle": partes[3].strip() if len(partes) > 3 else "",
            "monto": partes[4].strip() if len(partes) > 4 else "0",
            "estado": "Visita Rectificación Agendada"
        }
        requests.post(SHEETS_URL, json=payload, timeout=5)
    except Exception:
        pass

def generar_respuesta_ia(mensajes_sistema, historial):
    # Intento 1: Groq (Principal)
    if groq_client:
        try:
            mensajes = [{"role": "system", "content": mensajes_sistema}] + historial
            chat = groq_client.chat.completions.create(
                messages=mensajes,
                model="llama-3.3-70b-versatile",
                temperature=0.4,
                max_tokens=700
            )
            return chat.choices[0].message.content
        except Exception:
            pass

    # Intento 2: Google Gemini (Respaldo automático)
    if gemini_client:
        try:
            conversacion = "\n".join([f"{m['role']}: {m['content']}" for m in historial])
            res = gemini_client.models.generate_content(
                model="gemini-2.5-flash",
                contents=conversacion,
                config=types.GenerateContentConfig(
                    system_instruction=mensajes_sistema,
                    temperature=0.4,
                    max_output_tokens=700
                )
            )
            return res.text
        except Exception:
            pass

    return "Hola, en este momento nuestro sistema está recibiendo muchas consultas. Por favor indícanos tu nombre y teléfono para que un asesor de Winer te contacte a la brevedad."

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
    data = request.json
    if "message" in data and "text" in data["message"]:
        chat_id = str(data["message"]["chat"]["id"])
        texto = data["message"]["text"]
        respuesta, foto_url = procesar_ia(chat_id, "Telegram", texto)
        
        requests.post(f"https://telegram.org{TELEGRAM_TOKEN}/sendMessage", json={
            "chat_id": chat_id, "text": respuesta
        })
        if foto_url:
            requests.post(f"https://telegram.org{TELEGRAM_TOKEN}/sendPhoto", json={
                "chat_id": chat_id, "photo": foto_url
            })
    return "OK", 200

@app.route("/whatsapp", methods=["GET", "POST"])
def webhook_whatsapp():
    if request.method == "GET":
        if request.args.get("hub.verify_token") == VERIFY_TOKEN:
            return request.args.get("hub.challenge")
        return "Token inválido", 403

    data = request.json
    try:
        entry = data["entry"][0]["changes"][0]["value"]
        if "messages" in entry:
            msg = entry["messages"][0]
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
    except Exception:
        pass
    return "OK", 200

@app.route("/", methods=["GET"])
def home():
    return "Agente IA Winer Activo 24/7 (Groq + Gemini)", 200

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
