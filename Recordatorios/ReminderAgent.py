from datetime import datetime, timedelta
import re
class ReminderAgent:
    AGENT_NAME = "Recordatorios"
    EXIT_STATES = {"REM_EXIT"}
    INFO_STATES = {"REM_INFO_LIST"}
    VALID_STATES = {
        "REM_WAITING_REQUEST",
        "REM_CAPTURE",
        "REM_CONFIRM",
        "REM_CREATE",
        "REM_INFO_LIST",
        "REM_CANCEL",
        "REM_EXIT",
    }
    VALID_TONES = {"tono1", "tono2", "tono3"}

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = self.prevState
        self.delete_conversation_requested = False

    def end_conversation(self):
        """Solicita a Brain que elimine el contexto al terminar esta respuesta."""
        self.delete_conversation_requested = True

    def build_default_reminder(self):
        return {
            "ReminderId": "",
            "Texto": "",
            "Fecha": "",
            "Hora": "",
            "Tono": "tono1",
        }

    def build_default_state(self):
        return {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {
                "Estado": "REM_WAITING_REQUEST",
                "Validado": "No",
                "Reminder": self.build_default_reminder(),
            },
            "Message_text": "Hola. Dime que recordatorio quieres crear o consultar.",
            "Message_voice": "Hola. Dime que recordatorio quieres crear o consultar.",
        }

    def load_previous_state(self):
        previous_state = self.payload.get("previous_state")
        if not isinstance(previous_state, dict):
            return self.build_default_state()

        if str(previous_state.get("ModelName") or "").strip() != self.AGENT_NAME:
            return self.build_default_state()

        return previous_state

    def set_llm_response(self, llm_response):
        self.chatGPTResponse = llm_response

    def validateResponse(self):
        raise NotImplementedError(
            "Implementa validateResponse para validar datos y estados."
        )

    def processResponse(self):
        raise NotImplementedError(
            "Implementa processResponse para procesar datos."
        )

    #Funciones auxiliares para el validateReminder

    def _normalizeTone(self, tone):
        if (isinstance(tone, str)):
            cleaned = tone.strip().lower()
            if (cleaned in self.VALID_TONES):
                return cleaned
            return "tono1"

    def _normalize_natural_datetime(self, fecha_str, hora_str, now):
        """
        Resuelve expresiones naturales básicas a partir de `now`.
        Devuelve (fecha_str_normalizada, hora_str_normalizada).
        """
        f = (fecha_str or "").strip().lower()
        h = (hora_str or "").strip().lower()

        # Expresiones relativas (p.ej. "en 10 minutos", "en 3 horas")
        rel_match = re.fullmatch(r"(?:en\s+)?(\d+)\s*(minuto|minutos|min|hora|horas)", f if f else h,)
        if rel_match:
            amount = int(rel_match.group(1))
            unit = rel_match.group(2)
            delta = timedelta(minutes=amount) if unit.startswith("min") else timedelta(hours=amount)
            target = now + delta
            return target.strftime("%d-%m-%Y"), target.strftime("%H:%M")
        
        # Normalizacion de fecha
        if f in {"hoy"}:
            f = now.strftime("%d-%m-%Y")
        elif f in {"mañana", "manana"}:
            f = (now + timedelta(days=1)).strftime("%d-%m-%Y")
        elif f in {"pasado mañana", "pasado manana"}:
            f = (now + timedelta(days=2)).strftime("%d-%m-%Y")

        # Normalizacion hora
        if h in {"mediodía", "mediodia", "a mediodía", "a mediodía"}:
            h = "12:00"
        elif h in {"esta tarde", "por la tarde", "tarde"} and not f:
            f = now.strftime("%d-%m-%Y")
            h = "17:00"
        elif h in {"esta mañana", "por la mañana", "esta manana", "por la manana"} and not f:
            f = now.strftime("%d-%m-%Y")
            h = "09:00"
        elif h in ("esta noche", "por la noche", "noche") and not f:
            f = now.strftime("%d-%m-%Y")
            h = "21:00"

        return (fecha_str or "").strip() if not f else f, (hora_str or "").strip() if not h else h

    def _parse_date(self, fecha_str):
        if not fecha_str:
            return None
        for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d"):
            try:
                return datetime.strptime(fecha_str.strip(), fmt).date()
            except ValueError:
                continue
        return None

    def _parse_time(self, hora_str):
        if not hora_str:
            return None
        cleaned = hora_str.strip.lower().replace("h", ":")
        for fmt in ("%H:%M", "%H:%M:%S"):
            try:
                return datetime.strptime(cleaned, fmt).time()
            except ValueError:
                continue
        return None


    def validateReminder(self, reminder):
        # TODO participantes:
        # 1. Validar que la fecha tenga formato correcto.
        # 2. Validar que la hora tenga formato correcto.
        # 3. Validar que el recordatorio quede en el futuro.
        # 4. Ajustar y normalizar el tono si hace falta.
        # 5. Permitir consulta o cancelacion por criterios mas naturales.
        # 6. Ajustar mensajes pensando en la pantalla pequena del reloj.
        
        data = reminder if (isinstance(reminder, dict)) else {}
        now = datetime.now()

        reminder_id = str(data.get("RemindeId") or "").strip()
        raw_text = data.get("Texto")
        texto = raw_text.strip() if isinstance(raw_text, str) else ""
        tono = self._normalize_tone(data.get("Tono"))

        fecha_raw, hora_raw = self._normalize_natural_datetime(data.get("Fecha"), data.get("Hora"), now)

        normalized = {
            "ReminderId": reminder_id,
            "Texto": texto,
            "Fecha": fecha_raw,
            "Tono": tono,
        }

        if not fecha_raw and not hora_raw:
            return {
                "valid": False,
                "error": "Faltan la fecha y la hora.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        if not fecha_raw:
            return {
                "valid": False,
                "error": "Falta la fecha.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        if not hora_raw:
            return {
                "valid": False,
                "error": "Falta la hora.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        parsed_date = self._parse_date(fecha_raw)
        if parsed_date is None:
            return {
                "valid": False,
                "error": "La fecha no es válida.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        parsed_time = self._parse_time(hora_raw)
        if parsed_time is None:
            return {
                "valid": False,
                "error": "La hora no es válida.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        scheduled_dt = datetime.combine(parsed_date, parsed_time)
        if scheduled_dt <= now:
            return {
                "valid": False,
                "error": "La fecha y hora deben estar en el futuro.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        # Guardamos la fecha en formato estable y la preparamos para Brain
        normalized["Fecha"] = parsed_date.strftime("%d-%m-%Y")
        normalized["Hora"] = parsed_time.strftime("%H:%M")

        return {
            "valid": True,
            "error": None,
            "reminder": normalized,
            "scheduled_dt": scheduled_dt,
            "scheduled_at": scheduled_dt.strftime("%Y-%m-%d %H:%M"),
        }
    

    def handle_info_state(self):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "REM_CAPTURE"

        # TODO participantes:
        # Implementar aqui la consulta opcional de recordatorios existentes.
        # Podeis apoyaros en brain_api["list_reminders"](...).
        self.set_message(
            "Consulta de recordatorios no implementada todavia."
        )

    def createReminder(self, reminder):
        # TODO participantes:
        # 1. Convertir Fecha + Hora al formato final esperado por brain:
        #    YYYY-MM-DD HH:MM
        # 2. Llamar a brain_api["create_reminder"](...)
        validation = self.validateReminder(reminder)
        if not validation.get("valid") or not validation.get("scheduled_at"):
            reason = validation.get("error") or "Datos de recordatorio no válidos"
            raise ValueError(reason)

        normalized = validation["reminder"]
        scheduled_at = validation["scheduled_at"]

        return self.brain_api["create_reminder"](
            text=normalized["Texto"],
            scheduled_at=scheduled_at,
            tone=normalized["Tono"],
        )
        

    def handle_cancel_state(self):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "REM_CAPTURE"

        # TODO participantes:
        # Implementar aqui la cancelacion opcional de recordatorios.
        # Podeis apoyaros en brain_api["cancel_reminder"](...).
        self.set_message(
            "Cancelacion de recordatorios no implementada todavia."
        )

    def should_end_conversation_after_create(self, created_result):
        return True

    def set_message(self, text, voice_text=None):
        message_text = (text or "").strip() or "Indicame que necesitas."
        message_voice = (voice_text or message_text).strip() or message_text
        self.chatGPTResponse["Message_text"] = message_text
        self.chatGPTResponse["Message_voice"] = message_voice

    def build_result(self):
        reply = (self.chatGPTResponse.get("Message_text") or "").strip()
        voice_reply = (self.chatGPTResponse.get("Message_voice") or reply).strip() or reply
        return {
            "reply": reply,
            "voice_reply": voice_reply,
            "delete_conversation": self.delete_conversation_requested,
            "agent_state": self.chatGPTResponse,
        }
