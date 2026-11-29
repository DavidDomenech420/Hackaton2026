from datetime import datetime, timedelta
from ReminderAgent_4 import ReminderAgent  # Cambia a ReminderAgent si tu archivo se llama así


class FakeBrain:
    def __init__(self):
        self.reminders = []
        self._next_id = 1

    def create_reminder(self, text, scheduled_at, tone="tono1", metadata=None):
        rid = str(self._next_id)
        self._next_id += 1
        item = {
            "reminder_id": rid,
            "device_id": "dev-test",
            "text": text,
            "scheduled_at": scheduled_at,
            "status": "scheduled",
            "tone": tone,
        }
        self.reminders.append(item)
        return {"reminder": item}

    def list_reminders(self, include_closed=False, limit=10):
        activos = [r for r in self.reminders if r["status"] != "cancelled"]
        return {"count": len(activos[:limit]), "reminders": activos[:limit]}

    def cancel_reminder(self, reminder_id):
        for r in self.reminders:
            if str(r["reminder_id"]) == str(reminder_id):
                r["status"] = "cancelled"
                return {"updated": True, "reminder": r}
        return {"updated": False, "reminder": None}


def run_turn(user_text, prev_state, llm_json, brain_api):
    agent = ReminderAgent(
        payload={"user_text": user_text, "previous_state": prev_state},
        brain_api=brain_api.api,
    )
    agent.set_llm_response(llm_json)
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


class BrainWrapper:
    def __init__(self):
        self.fb = FakeBrain()
        self.api = {
            "create_reminder": self.fb.create_reminder,
            "list_reminders": self.fb.list_reminders,
            "cancel_reminder": self.fb.cancel_reminder,
        }


brain = BrainWrapper()
futuro = (datetime.now() + timedelta(days=1)).strftime("%d-%m-%Y")
pasado = (datetime.now() - timedelta(days=1)).strftime("%d-%m-%Y")

# 1. Flujo completo: pedir -> confirmar -> crear (con tono inválido -> tono1)
res1 = run_turn(
    "Recuérdame revisar el silo mañana a las 09:00 con tono9",
    None,
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_CONFIRM",
            "Validado": "No",
            "Reminder": {
                "ReminderId": "",
                "Texto": "Revisar el silo",
                "Fecha": futuro,
                "Hora": "09:00",
                "Tono": "tono9",
            },
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert res1["agent_state"]["ModelParms"]["Estado"] == "REM_CONFIRM"
assert res1["agent_state"]["ModelParms"]["Reminder"]["Tono"] == "tono1"

res2 = run_turn(
    "Sí, créalo",
    res1["agent_state"],
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_CREATE",
            "Validado": "No",
            "Reminder": res1["agent_state"]["ModelParms"]["Reminder"].copy(),
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert res2["reply"] == "Recordatorio creado."
assert res2["delete_conversation"] is True
assert brain.fb.reminders[0]["scheduled_at"].endswith("09:00")

# 2. Expresión relativa ("en 10 minutos") sin texto (alarma)
res3 = run_turn(
    "Pon una alarma en 10 minutos",
    None,
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_CONFIRM",
            "Validado": "No",
            "Reminder": {
                "ReminderId": "",
                "Texto": "",
                "Fecha": "en 10 minutos",
                "Hora": "",
                "Tono": "tono1",
            },
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert res3["agent_state"]["ModelParms"]["Estado"] == "REM_CONFIRM"

# 3. Fecha en el pasado -> debe rechazar y volver a REM_CAPTURE
res4 = run_turn(
    "Ayer a las 10:00",
    None,
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_CONFIRM",
            "Validado": "No",
            "Reminder": {
                "ReminderId": "",
                "Texto": "Pasado",
                "Fecha": pasado,
                "Hora": "10:00",
                "Tono": "tono1",
            },
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert res4["agent_state"]["ModelParms"]["Estado"] == "REM_CAPTURE"
assert res4["agent_state"]["ModelParms"]["Validado"] == "No"

# 4. Consultar recordatorios (REM_INFO_LIST)
res5 = run_turn(
    "Qué recordatorios tengo",
    None,
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_INFO_LIST",
            "Validado": "No",
            "Reminder": {"ReminderId": "", "Texto": "", "Fecha": "", "Hora": "", "Tono": "tono1"},
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert "Revisar el silo" in res5["reply"]

# 5. Cancelar por texto (REM_CANCEL)
res6 = run_turn(
    "Cancela el de revisar el silo",
    None,
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_CANCEL",
            "Validado": "No",
            "Reminder": {"ReminderId": "", "Texto": "revisar el silo", "Fecha": "", "Hora": "", "Tono": "tono1"},
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert res6["reply"] == "Recordatorio cancelado."

# 6. Salir (REM_EXIT)
res7 = run_turn(
    "Salir",
    None,
    {
        "ModelName": "Recordatorios",
        "ModelParms": {
            "Estado": "REM_EXIT",
            "Validado": "No",
            "Reminder": {"ReminderId": "", "Texto": "", "Fecha": "", "Hora": "", "Tono": "tono1"},
        },
        "Message_text": "",
        "Message_voice": "",
    },
    brain,
)
assert res7["delete_conversation"] is True

print("Todas las pruebas locales han pasado sin rezar a nadie.")