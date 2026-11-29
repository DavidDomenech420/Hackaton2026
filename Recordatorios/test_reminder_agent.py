from datetime import datetime, timedelta
from ReminderAgent import ReminderAgent


class FakeBrainAPI:
    def __init__(self, fail_create=False, fail_cancel=False):
        self.fail_create = fail_create
        self.fail_cancel = fail_cancel
        self.created = []
        self.cancelled_ids = []
        self._counter = 1

    def create_reminder(self, text, scheduled_at, tone="tono1", metadata=None):
        if self.fail_create:
            raise RuntimeError("Error simulado de red en create_reminder")
        rid = f"rem_{self._counter}"
        self._counter += 1
        item = {
            "reminder_id": rid,
            "device_id": "raton_test",
            "text": text,
            "scheduled_at": scheduled_at,
            "status": "active",
            "shown_at": None,
            "dismissed_at": None,
            "tone": tone,
        }
        self.created.append(item)
        return {"reminder": item}

    def list_reminders(self, include_closed=False, limit=10):
        items = [
            r for r in self.created
            if include_closed or r["status"] == "active"
        ][:limit]
        return {"count": len(items), "reminders": items}

    def cancel_reminder(self, reminder_id):
        if self.fail_cancel:
            raise RuntimeError("Error simulado de red en cancel_reminder")
        for r in self.created:
            if str(r["reminder_id"]) == str(reminder_id):
                r["status"] = "cancelled"
                self.cancelled_ids.append(str(reminder_id))
                return {"updated": True, "reminder": r}
        return {"updated": False, "reminder": None}

    def get_callable_map(self):
        return {
            "create_reminder": self.create_reminder,
            "list_reminders": self.list_reminders,
            "cancel_reminder": self.cancel_reminder,
        }


def run_turn(brain, user_text, prev_state, llm_proposal):
    agent = ReminderAgent(
        payload={"user_text": user_text, "previous_state": prev_state},
        brain_api=brain.get_callable_map(),
    )
    agent.set_llm_response(llm_proposal)
    agent.validateResponse()
    agent.processResponse()
    return agent.build_result()


def test_creacion_y_correccion():
    brain = FakeBrainAPI()
    future_date = (datetime.now() + timedelta(days=2)).strftime("%d-%m-%Y")
    future_iso_prefix = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d")

    # 1. Confirmación inicial + normalización de tono inválido
    res1 = run_turn(
        brain,
        "Recuérdame revisar silo 1",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CONFIRM",
                "Validado": "No",
                "Reminder": {
                    "ReminderId": "",
                    "Texto": "Revisar silo 1",
                    "Fecha": future_date,
                    "Hora": "08:00",
                    "Tono": "tono9",
                },
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert res1["agent_state"]["ModelParms"]["Estado"] == "REM_CONFIRM"
    assert res1["agent_state"]["ModelParms"]["Reminder"]["Tono"] == "tono1"
    assert res1["delete_conversation"] is False
    assert len(brain.created) == 0

    # 2. Corrección de hora en REM_CONFIRM
    res2 = run_turn(
        brain,
        "Mejor a las 09:30",
        res1["agent_state"],
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CONFIRM",
                "Validado": "No",
                "Reminder": {
                    "ReminderId": "",
                    "Texto": "Revisar silo 1",
                    "Fecha": future_date,
                    "Hora": "09:30",
                    "Tono": "tono1",
                },
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert "09:30" in res2["reply"]
    assert res2["delete_conversation"] is False

    # 3. Confirmación final -> REM_CREATE
    res3 = run_turn(
        brain,
        "Sí, créalo",
        res2["agent_state"],
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CREATE",
                "Validado": "No",
                "Reminder": res2["agent_state"]["ModelParms"]["Reminder"].copy(),
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert len(brain.created) == 1
    assert brain.created[0]["scheduled_at"] == f"{future_iso_prefix} 09:30"
    assert res3["delete_conversation"] is True


def test_alarma_sin_texto_y_natural():
    brain = FakeBrainAPI()
    future_date = (datetime.now() + timedelta(days=2)).strftime("%d-%m-%Y")

    # Alarma sin texto ("")
    res_alarm = run_turn(
        brain,
        "Pon alarma sin texto",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CONFIRM",
                "Validado": "No",
                "Reminder": {
                    "ReminderId": "",
                    "Texto": "",
                    "Fecha": future_date,
                    "Hora": "11:00",
                    "Tono": "tono2",
                },
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert "Alarma sin texto" in res_alarm["reply"]

    res_alarm_create = run_turn(
        brain,
        "Confirmo",
        res_alarm["agent_state"],
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CREATE",
                "Validado": "No",
                "Reminder": res_alarm["agent_state"]["ModelParms"]["Reminder"].copy(),
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert brain.created[-1]["text"] == ""
    assert brain.created[-1]["tone"] == "tono2"
    assert res_alarm_create["delete_conversation"] is True

    # Expresión natural relativa ("en 10 minutos")
    res_rel = run_turn(
        brain,
        "Avísame en 10 minutos",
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
                    "Hora": "en 10 minutos",
                    "Tono": None,  # prueba tono None -> tono1
                },
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert res_rel["agent_state"]["ModelParms"]["Validado"] == "Si"
    assert res_rel["agent_state"]["ModelParms"]["Reminder"]["Tono"] == "tono1"


def test_fecha_pasada_y_salida():
    brain = FakeBrainAPI()
    past_date = (datetime.now() - timedelta(days=1)).strftime("%d-%m-%Y")

    res_past = run_turn(
        brain,
        "Ayer",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CONFIRM",
                "Validado": "No",
                "Reminder": {
                    "ReminderId": "",
                    "Texto": "Prueba pasada",
                    "Fecha": past_date,
                    "Hora": "10:00",
                    "Tono": "tono1",
                },
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert res_past["agent_state"]["ModelParms"]["Estado"] == "REM_CAPTURE"
    assert res_past["agent_state"]["ModelParms"]["Validado"] == "No"
    assert res_past["delete_conversation"] is False
    assert len(brain.created) == 0

    res_exit = run_turn(
        brain,
        "Salir",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_EXIT",
                "Validado": "No",
                "Reminder": {
                    "ReminderId": "",
                    "Texto": "",
                    "Fecha": "",
                    "Hora": "",
                    "Tono": "tono1",
                },
            },
            "Message_text": "Saliendo",
            "Message_voice": "Saliendo",
        },
    )
    assert res_exit["delete_conversation"] is True


def test_cancelaciones():
    # Caso A: Cancelación sin recordatorios activos
    brain_empty = FakeBrainAPI()
    res_none = run_turn(
        brain_empty,
        "Cancela mi recordatorio",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CANCEL",
                "Validado": "No",
                "Reminder": {"ReminderId": "", "Texto": "", "Fecha": "", "Hora": "", "Tono": "tono1"},
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert "No he encontrado" in res_none["reply"]
    assert res_none["delete_conversation"] is False

    # Caso B: Múltiples recordatorios ambiguos -> pide aclaración
    brain_multi = FakeBrainAPI()
    brain_multi.create_reminder("Revisar silo 1", "2027-08-20 08:00", "tono1")
    brain_multi.create_reminder("Revisar silo 2", "2027-08-20 09:00", "tono1")

    res_ambiguous = run_turn(
        brain_multi,
        "Cancela el de revisar silo",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CANCEL",
                "Validado": "No",
                "Reminder": {"ReminderId": "", "Texto": "revisar silo", "Fecha": "", "Hora": "", "Tono": "tono1"},
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert "Hay varios recordatorios" in res_ambiguous["reply"]
    assert len(brain_multi.cancelled_ids) == 0
    assert res_ambiguous["delete_conversation"] is False

    # Caso C: Desambiguación en el siguiente turno -> cancela el correcto
    res_specific = run_turn(
        brain_multi,
        "El del silo 2",
        res_ambiguous["agent_state"],
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CANCEL",
                "Validado": "No",
                "Reminder": {"ReminderId": "", "Texto": "silo 2", "Fecha": "", "Hora": "", "Tono": "tono1"},
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert brain_multi.cancelled_ids == ["rem_2"]
    assert res_specific["delete_conversation"] is True

    # Caso D: Error de red en cancel_reminder -> no cierra conversación ni da éxito
    brain_fail = FakeBrainAPI(fail_cancel=True)
    brain_fail.create_reminder("Llamar veterinario", "2027-08-20 12:00", "tono1")

    res_fail = run_turn(
        brain_fail,
        "Cancela llamar veterinario",
        None,
        {
            "ModelName": "Recordatorios",
            "ModelParms": {
                "Estado": "REM_CANCEL",
                "Validado": "No",
                "Reminder": {"ReminderId": "", "Texto": "Llamar veterinario", "Fecha": "", "Hora": "", "Tono": "tono1"},
            },
            "Message_text": "",
            "Message_voice": "",
        },
    )
    assert "Error al cancelar" in res_fail["reply"]
    assert res_fail["delete_conversation"] is False


def test_consulta_listado():
    brain = FakeBrainAPI()
    brain.create_reminder("Vacunar terneros", "2027-01-15 10:00", "tono1")

    res_info = run_turn(
        brain,
        "¿Qué recordatorios tengo?",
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
    )
    assert "Vacunar terneros" in res_info["reply"]
    assert res_info["delete_conversation"] is False


def main():
    test_creacion_y_correccion()
    test_alarma_sin_texto_y_natural()
    test_fecha_pasada_y_salida()
    test_cancelaciones()
    test_consulta_listado()
    print("Todas las pruebas locales han pasado correctamente.")


if __name__ == "__main__":
    main()