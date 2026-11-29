"""
Required packages:
    pip install -r requirements.txt

Run locally:
    python app.py
"""

import logging
from datetime import datetime
from urllib.parse import urljoin

import requests
from flask import Flask, request, jsonify
import json
import os

from PedidoPienso.PedidoPiensoAgent import PedidoPiensoAgent
from PedidoPienso.PedidoPiensoPrompt import PedidoPiensoPrompt
from Recordatorios.ReminderAgent import ReminderAgent
from Recordatorios.ReminderPrompt import ReminderPrompt
from call_LLM import call_llm_json
from config import (
    AUTO_REGISTER_ON_STARTUP,
    BRAIN_BASE_URL,
    BRAIN_TOKEN,
    DEVICE_ID,
    HTTP_TIMEOUT_SECONDS,
    LOCAL_PORT,
    PUBLIC_ENDPOINT_URL,
)

app = Flask(__name__)
from flask_cors import CORS
CORS(app)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("participant_agent")
CHAT_HISTORY = []

PEDIDOS_STORE_FILE = "pedidos_locales.json"


def _load_local_pedidos():
    if not os.path.exists(PEDIDOS_STORE_FILE):
        return []
    try:
        with open(PEDIDOS_STORE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save_local_pedido(record):
    pedidos = _load_local_pedidos()
<<<<<<< HEAD
    pedidos.insert(0, record)  # Los más recientes primero
=======
    pedidos.insert(0, record)  # Los mÃ¡s recientes primero
>>>>>>> julia
    with open(PEDIDOS_STORE_FILE, "w", encoding="utf-8") as f:
        json.dump(pedidos, f, ensure_ascii=False, indent=2)

RECORDATORIOS_STORE_FILE = "recordatorios_locales.json"


def _load_local_reminders():
    if not os.path.exists(RECORDATORIOS_STORE_FILE):
        return []
    try:
        with open(RECORDATORIOS_STORE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def _save_local_reminder(record):
    reminders = _load_local_reminders()
    reminders.insert(0, record)
    with open(RECORDATORIOS_STORE_FILE, "w", encoding="utf-8") as f:
        json.dump(reminders, f, ensure_ascii=False, indent=2)


def _mark_local_reminder_cancelled(reminder_id):
    reminders = _load_local_reminders()
    for item in reminders:
        if str(item.get("reminder_id")) == str(reminder_id):
            item["status"] = "cancelled"
            item["cancelled_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(RECORDATORIOS_STORE_FILE, "w", encoding="utf-8") as f:
        json.dump(reminders, f, ensure_ascii=False, indent=2)

def build_brain_headers():
    return {
        "X-Brain-Participant-Token": BRAIN_TOKEN,
        "X-Brain-Register-Token": BRAIN_TOKEN,
        "X-Device-Id": DEVICE_ID,
        "Content-Type": "application/json",
    }


def brain_get(path, params=None):
    url = urljoin(BRAIN_BASE_URL.rstrip("/") + "/", path.lstrip("/"))
    response = requests.get(
        url,
        params=params or {},
        headers=build_brain_headers(),
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def brain_post(path, payload):
    url = urljoin(BRAIN_BASE_URL.rstrip("/") + "/", path.lstrip("/"))
    response = requests.post(
        url,
        json=payload,
        headers=build_brain_headers(),
        timeout=HTTP_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def register_agent():
    payload = {
        "device_id": DEVICE_ID,
        "endpoint_url": PUBLIC_ENDPOINT_URL,
        "metadata": {
            "local_port": LOCAL_PORT,
        },
    }
    result = brain_post("/register_endpoint", payload)
    logger.info("URL publica registrada en brain | result=%s", result)
    return result


def get_farms(vigente_only=True):
    return brain_get(
        "/participant_api/farms",
        {
            "device_id": DEVICE_ID,
            "vigente_only": 1 if vigente_only else 0,
        },
    )


def get_farm(granja):
    return brain_get(f"/participant_api/farms/{granja}", {"device_id": DEVICE_ID})


def get_farm_lots(granja):
    return brain_get(f"/participant_api/farms/{granja}/lotes", {"device_id": DEVICE_ID})


def get_farm_silos(granja):
    return brain_get(f"/participant_api/farms/{granja}/silos", {"device_id": DEVICE_ID})


def get_farm_program(granja):
    return brain_get(f"/participant_api/farms/{granja}/programa", {"device_id": DEVICE_ID})


def get_piensos():
    return brain_get("/participant_api/piensos", {"device_id": DEVICE_ID})


def create_pedido(granja, fecha_pedido, lote_granja, lines, metadata=None, observaciones=""):
    payload = {
        "device_id": DEVICE_ID,
        "granja": granja,
        "fecha_pedido": fecha_pedido,
        "lote_granja": lote_granja,
        "lines": lines,
        "observaciones": observaciones or "",
        "metadata": metadata or {},
    }
    response_data = brain_post("/participant_api/pedidos", payload)

    # Guardamos copia local para que React pueda listarlos
    pedido_info = response_data.get("pedido", {})
    _save_local_pedido({
        "pedido_id": pedido_info.get("pedido_id", f"LOCAL-{int(datetime.now().timestamp())}"),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "granja": granja,
        "fecha_pedido": fecha_pedido,
        "lote_granja": lote_granja,
        "kilos_totales": pedido_info.get("kilos_totales", sum(float(l.get("kilos", 0)) for l in lines)),
        "lines": lines,
        "observaciones": observaciones or "",
    })

    return response_data


def list_pedidos(limit=20):
    pedidos = _load_local_pedidos()[:limit]
    return {
        "count": len(pedidos),
        "pedidos": pedidos,
    }


def create_reminder(text, scheduled_at, tone="tono1", metadata=None):
    payload = {
        "device_id": DEVICE_ID,
        "text": text,
        "scheduled_at": scheduled_at,
        "tone": tone,
        "metadata": metadata or {},
    }
    response_data = brain_post("/participant_api/reminders", payload)

    reminder_info = response_data.get("reminder", {})
    _save_local_reminder({
        "reminder_id": reminder_info.get("reminder_id", f"REM-{int(datetime.now().timestamp())}"),
        "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "text": text,
        "scheduled_at": scheduled_at,
        "tone": tone,
        "status": reminder_info.get("status", "active"),
    })

    return response_data


def cancel_reminder(reminder_id):
    payload = {
        "device_id": DEVICE_ID,
        "reminder_id": reminder_id,
    }
    response_data = brain_post("/participant_api/reminders/cancel", payload)
    _mark_local_reminder_cancelled(reminder_id)
    return response_data


def list_reminders(include_closed=False, limit=10):
    reminders = _load_local_reminders()
    if not include_closed:
        reminders = [r for r in reminders if r.get("status") == "active"]
    reminders = reminders[:limit]
    return {
        "count": len(reminders),
        "reminders": reminders,
    }

def cancel_reminder(reminder_id):
    payload = {
        "device_id": DEVICE_ID,
        "reminder_id": reminder_id,
    }
    return brain_post("/participant_api/reminders/cancel", payload)


def build_pedido_pienso_brain_api():
    return {
        "get_farms": get_farms,
        "get_farm": get_farm,
        "get_farm_lots": get_farm_lots,
        "get_farm_silos": get_farm_silos,
        "get_farm_program": get_farm_program,
        "get_piensos": get_piensos,
        "create_pedido": create_pedido,
    }


def build_recordatorios_brain_api():
    return {
        "list_reminders": list_reminders,
        "create_reminder": create_reminder,
        "cancel_reminder": cancel_reminder,
    }


def run_llm_agent(agent, prompt_text):
    if not agent.userMessageText:
        return {
            "reply": "No he recibido texto del usuario.",
            "voice_reply": "No he recibido texto del usuario.",
            "delete_conversation": False,
            "agent_state": agent.prevState,
        }

    current_datetime_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    prompt_with_current_time = (
        f"Fecha y hora actual: {current_datetime_text}\n\n"
        f"{prompt_text}"
    )

    llm_response = call_llm_json(
        brain_base_url=BRAIN_BASE_URL,
        brain_token=BRAIN_TOKEN,
        device_id=DEVICE_ID,
        prompt_text=prompt_with_current_time,
        previous_state=agent.prevState,
        user_text=agent.userMessageText,
        timeout_seconds=HTTP_TIMEOUT_SECONDS,
        logger=logger,
    )
    agent.set_llm_response(llm_response)
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


def handle_pedido_pienso(payload):
    agent = PedidoPiensoAgent(
        payload=payload,
        brain_api=build_pedido_pienso_brain_api(),
        logger=logger,
    )
    return run_llm_agent(agent, PedidoPiensoPrompt)


def handle_recordatorios(payload):
    agent = ReminderAgent(
        payload=payload,
        brain_api=build_recordatorios_brain_api(),
        logger=logger,
    )
    return run_llm_agent(agent, ReminderPrompt)


def handle_generic_agent(selected_agent):
    reply = (
        f"El agente {selected_agent or 'desconocido'} no esta implementado en este backend del grupo."
    )
    return {
        "reply": reply,
        "voice_reply": reply,
        "delete_conversation": True,
        "agent_state": {
            "ModelName": selected_agent or "UnknownAgent",
            "ModelParms": {},
            "Message_text": reply,
            "Message_voice": reply,
        },
    }


def handle_agent_request(payload):
    user_text = (payload.get("user_text") or "").strip()
    selected_agent = (payload.get("selected_agent") or "").strip()
    if not user_text:
        return {"reply": "No he recibido texto del usuario."}
    if not selected_agent:
        return {"reply": "No he recibido selected_agent desde brain."}

    # Guardamos lo que dice el usuario en el reloj (evitando duplicar si viene del simulador web)
    if payload.get("device_id") != "web_simulator":
        CHAT_HISTORY.append({
            "from": "user",
            "text": user_text,
            "agent": selected_agent,
            "time": datetime.now().strftime("%H:%M:%S")
        })

    if selected_agent == "PedidoPienso":
        result = handle_pedido_pienso(payload)
    elif selected_agent == "Recordatorios":
        result = handle_recordatorios(payload)
    else:
        result = handle_generic_agent(selected_agent)

    # Guardamos la respuesta del agente
    if payload.get("device_id") != "web_simulator":
        CHAT_HISTORY.append({
            "from": "bot",
            "text": result.get("reply", ""),
            "agent": selected_agent,
            "state": result.get("agent_state", {}).get("ModelParms", {}).get("Estado", ""),
            "time": datetime.now().strftime("%H:%M:%S")
        })

    return result


@app.route("/health", methods=["GET"])
def health():
    return jsonify(
        {
            "ok": True,
            "device_id": DEVICE_ID,
            "public_endpoint_url": PUBLIC_ENDPOINT_URL,
            "implemented_agents": ["PedidoPienso", "Recordatorios"],
        }
    ), 200

@app.after_request
def add_cors_headers(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    return response


@app.route("/api/pedidos", methods=["GET"])
def api_get_pedidos():
    try:
        limit = request.args.get("limit", default=20, type=int)
        result = list_pedidos(limit=limit)
        return jsonify(result), 200
    except Exception as error:
        logger.exception("Error al obtener la lista de pedidos desde Brain")
        return jsonify({"error": str(error), "pedidos": []}), 500


@app.route("/api/recordatorios", methods=["GET"])
def api_get_recordatorios():
    try:
        include_closed = request.args.get("include_closed", default=1, type=int) == 1
        limit = request.args.get("limit", default=20, type=int)
        result = list_reminders(include_closed=include_closed, limit=limit)
        return jsonify(result), 200
    except Exception as error:
        logger.exception("Error al obtener la lista de recordatorios desde Brain")
        return jsonify({"error": str(error), "reminders": []}), 500

@app.route("/api/farms", methods=["GET"])
def api_get_farms():
    try:
        data = get_farms(vigente_only=False)
        return jsonify({"ok": True, "farms": data.get("farms", [])}), 200
    except Exception as error:
        logger.exception("Error al obtener granjas desde Brain")
        return jsonify({"ok": False, "error": str(error), "farms": []}), 500


@app.route("/api/farms/<granja_id>/detalle", methods=["GET"])
def api_get_farm_detalle(granja_id):
    try:
        silos = get_farm_silos(granja_id).get("silos", [])
        program = get_farm_program(granja_id).get("program", {})
        lots = get_farm_lots(granja_id).get("lots", [])
        return jsonify({
            "ok": True,
            "silos": silos,
            "program": program,
            "lots": lots,
        }), 200
    except Exception as error:
        logger.exception("Error al obtener detalle de granja")
        return jsonify({"ok": False, "error": str(error)}), 500

@app.route("/api/chat", methods=["GET"])
def api_get_chat():
    return jsonify({"ok": True, "messages": CHAT_HISTORY[-50:]}), 200

@app.route("/register", methods=["POST"])
def register():
    try:
        result = register_agent()
        return jsonify(result), 200
    except Exception as error:
        logger.exception("No se pudo registrar el agente")
        return jsonify({"error": str(error)}), 500


@app.route("/agent", methods=["POST"])
def agent():
    try:
        payload = request.get_json(silent=True) or {}
        logger.info("Peticion recibida en /agent | payload=%s", payload)
        result = handle_agent_request(payload)

        reply = (result.get("reply") or "").strip()
        if not reply:
            return jsonify({"reply": "El agente no devolvio respuesta valida."}), 200

        return jsonify(result), 200
    except Exception as error:
        logger.exception("Error interno del agente del participante")
        return jsonify({"reply": f"Error interno del agente: {error}"}), 500


if __name__ == "__main__":
    logger.info(
        "Iniciando agente participante | device_id=%s | port=%s | endpoint=%s",
        DEVICE_ID,
        LOCAL_PORT,
        PUBLIC_ENDPOINT_URL,
    )

    if AUTO_REGISTER_ON_STARTUP:
        try:
            register_agent()
        except Exception:
            logger.exception("Fallo el auto-registro al arrancar")

    app.run(host="0.0.0.0", port=LOCAL_PORT, debug=False, use_reloader=False)