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
            "Message_text": "Hola. Dime qué recordatorio quieres crear, consultar o cancelar.",
            "Message_voice": "Hola. Dime qué recordatorio quieres crear, consultar o cancelar.",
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

    # Verifica que self.chatGPTResponse, Model_parms, Estado y Reminder existan y tengan los tipos de diccionario o cadena esperados. Finalmente devuelve esa tupla verificada y lista para usarse.
    def _ensure_valid_structure(self):
        if not isinstance(self.chatGPTResponse, dict):  # Si no es un diccionario
            self.chatGPTResponse = self.build_default_state()

        self.chatGPTResponse["ModelName"] = self.AGENT_NAME  # Forzamos el ModelName para que no dependa de lo que devuelva el LLM.

        # Model_parms -> guarda el estado interno de la conversación con el agente
        model_parms = self.chatGPTResponse.get("ModelParms")  # Hacemos el .get por si acaso no existe, para no lanzar KeyError
        if not isinstance(model_parms, dict):
            model_parms = {}
            self.chatGPTResponse["ModelParms"] = model_parms

        estado = str(model_parms.get("Estado") or "REM_WAITING_REQUEST").strip()  # Obtenemos el estado. Si devuelve None, se usa REM_WAITING_REQUEST.

        # Si el estado no está en la lista permitida
        if estado not in self.VALID_STATES:
            estado = "REM_CAPTURE"

        # Extraemos reminder; si no es válido creamos uno default (vacío)
        reminder = model_parms.get("Reminder")
        if not isinstance(reminder, dict):
            reminder = self.build_default_reminder()
            model_parms["Reminder"] = reminder

        return model_parms, estado, reminder

    def _normalize_reminder_fields(self, reminder):
        # Convierte (en caso de None) a "", para pasarlo por el .strip()
        reminder["ReminderId"] = str(reminder.get("ReminderId") or "").strip()
        reminder["Texto"] = str(reminder.get("Texto") or "").strip()
        reminder["Fecha"] = str(reminder.get("Fecha") or "").strip()
        reminder["Hora"] = str(reminder.get("Hora") or "").strip()
        reminder["Tono"] = self._normalizeTone(reminder.get("Tono"))

    # Descripción: Marca Validado como "No" y devuelve el estado a REM_CAPTURE cuando falla la validación del recordatorio, asignando un mensaje claro para pantalla y voz según el motivo concreto del fallo.
    def _handle_validation_error(self, model_parms, reason):
        # Verificación manual del validado del LLM, mira los posibles casos de error
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "REM_CAPTURE"

        # Elección del mensaje por pantalla y voz
        if reason == "past_datetime":
            self.set_message(
                "Esa fecha y hora ya han pasado. Dime otra fecha u hora válida.",  # Pantalla
                "Esa fecha y hora ya han pasado. Dime otra.",  # Voz
            )
        elif reason == "missing_date":
            self.set_message("¿Qué fecha quieres para el recordatorio?", "¿Qué fecha quieres?")
        elif reason == "missing_time":
            self.set_message("¿A qué hora quieres el recordatorio?", "¿A qué hora?")
        elif reason == "missing_datetime":
            self.set_message("Indícame la fecha y la hora del recordatorio.", "Indícame la fecha y la hora.")
        else:
            self.set_message(
                "La fecha o la hora son inválidas. Indícalas de nuevo.",
                "Fecha u hora no válidas. Dímelas de nuevo.",
            )

    # Descripción: Valida el tono del recordatorio y consulta el estado del turno anterior para verificar que sea REM_CONFIRM. Si aún no había la confirmación previa (REM_CONFIRM) se muestra un resumen y se pide a continuación la confirmación.
    def _resolve_creation_or_confirm(self, model_parms, reminder, estado, validation_result):
        # Aplicamos el tono normalizado devuelto por validateReminder (o el actual si no viene).
        normalized = validation_result.get("reminder") or reminder
        reminder.update(normalized)
        model_parms["Validado"] = "Si"

        # Consultamos el estado del turno anterior de forma segura para exigir confirmación previa.
        prev_model_parms = (
            self.prevState.get("ModelParms") if isinstance(self.prevState, dict) else {}
        )
        prev_estado = (
            prev_model_parms.get("Estado") if isinstance(prev_model_parms, dict) else ""
        )

        # Solo permitimos pasar a REM_CREATE si el turno anterior ya estaba en REM_CONFIRM.
        if estado == "REM_CREATE" and prev_estado == "REM_CONFIRM":
            model_parms["Estado"] = "REM_CREATE"
            self.set_message("Creando recordatorio...", "Creando recordatorio.")
        else:
            # Si aún no había confirmación previa válida, mostramos resumen y pedimos confirmar.
            model_parms["Estado"] = "REM_CONFIRM"
            desc = reminder["Texto"] if reminder["Texto"] else "Alarma sin texto"

            resumen = (
                f"Confirmas: {desc} el {reminder['Fecha']} "
                f"a las {reminder['Hora']} ({reminder['Tono']})?"
            )
            self.set_message(resumen, resumen)

    # Descripción: intenta crear el recordatorio. Mira si conviene cerrar la conversación con el agente. Contiene un catch en caso de que no se haya podido crear, con un mensaje de error correspondiente.
    def _execute_create_flow(self, model_parms, reminder):
        try:
            # Llamada al helper de Brain con createReminder(), obtiene resultado
            creado = self.createReminder(reminder)
            self.set_message("Recordatorio creado.", "Recordatorio creado.")
            # En caso de que corresponda finalizar conversación tras crear:
            if self.should_end_conversation_after_create(creado):
                self.end_conversation()
        except Exception as e:  # Como un catch exception e en Java
            if self.logger:
                self.logger.error(f"Error creando recordatorio: {e}")
            # En este caso, revertimos la validación y devolvemos el flujo a REM_CAPTURE
            model_parms["Estado"] = "REM_CAPTURE"
            model_parms["Validado"] = "No"

            self.set_message(
                "No se pudo crear el recordatorio. Inténtalo de nuevo.",
                "Error al crear el recordatorio.",
            )

    # Descripción: coordina la revisión de la estructura y los campos del recordatorio y delega a validateReminder() junto con los helpers anteriores para decidir si toca pedir datos, confirmar o crear.
    def validateResponse(self):
        model_parms, estado, reminder = self._ensure_valid_structure()
        self._normalize_reminder_fields(reminder)

        # En estados de salida, espera inicial, consulta o cancelación no se valida la creación
        if estado in {"REM_EXIT", "REM_WAITING_REQUEST", "REM_INFO_LIST", "REM_CANCEL"}:
            model_parms["Validado"] = "No"
            model_parms["Estado"] = estado

            self.set_message(
                self.chatGPTResponse.get("Message_text"),
                self.chatGPTResponse.get("Message_voice"),
            )
            return

        # Delega en validateReminder() la comprobación de fecha, hora, futuro y tono.
        validation_result = self.validateReminder(reminder)
        if not validation_result.get("valid"):
            if isinstance(validation_result.get("reminder"), dict):
                reminder.update(validation_result["reminder"])
            self._handle_validation_error(
                model_parms,
                validation_result.get("reason") or validation_result.get("error", ""),
            )
            return

        self._resolve_creation_or_confirm(model_parms, reminder, estado, validation_result)

    # Descripción: Lee el estado y la validación resultantes del turno para cerrar la conversación en REM_EXIT, delegar en los manejadores opcionales de consulta o cancelación, o lanzar la creación real cuando el estado es REM_CREATE y está validado.
    def processResponse(self):
        model_parms = self.chatGPTResponse.get("ModelParms", {})
        estado = model_parms.get("Estado")
        validado = model_parms.get("Validado")
        reminder = model_parms.get("Reminder", {})

        # Cierre explícito del agente cuando el usuario quiere salir.
        if estado == "REM_EXIT":
            self.set_message("Saliendo de recordatorios.", "Saliendo.")
            self.end_conversation()
            return

        # Estados opcionales de consulta y cancelación.
        if estado == "REM_INFO_LIST":
            self.handle_info_state()
            return

        if estado == "REM_CANCEL":
            self.handle_cancel_state()
            return

        # Doble comprobación antes de crear: estado REM_CREATE y Validado == "Si".
        if estado == "REM_CREATE" and validado == "Si":
            self._execute_create_flow(model_parms, reminder)

    # Funciones auxiliares para el validateReminder

    def _normalizeTone(self, tone):
        if isinstance(tone, str):
            cleaned = tone.strip().lower()
            if cleaned in self.VALID_TONES:
                return cleaned
        return "tono1"

    def _normalize_natural_datetime(self, fecha_str, hora_str, now):
        """
        Resuelve expresiones naturales básicas a partir de `now`.
        Devuelve (fecha_str_normalizada, hora_str_normalizada).
        """
        f = (fecha_str or "").strip().lower()
        h = (hora_str or "").strip().lower()

        # Expresiones relativas (p.ej. "en 10 minutos", "en 3 horas") en fecha u hora.
        for candidato in (f, h):
            if not candidato:
                continue
            rel_match = re.fullmatch(
                r"(?:en\s+)?(\d+)\s*(minuto|minutos|min|hora|horas)",
                candidato,
            )
            if rel_match:
                amount = int(rel_match.group(1))
                unit = rel_match.group(2)
                delta = (
                    timedelta(minutes=amount)
                    if unit.startswith("min")
                    else timedelta(hours=amount)
                )
                target = now + delta
                return target.strftime("%d-%m-%Y"), target.strftime("%H:%M")

        # Normalización de fecha.
        if f in {"hoy"}:
            f = now.strftime("%d-%m-%Y")
        elif f in {"mañana", "manana"}:
            f = (now + timedelta(days=1)).strftime("%d-%m-%Y")
        elif f in {"pasado mañana", "pasado manana"}:
            f = (now + timedelta(days=2)).strftime("%d-%m-%Y")

        # Normalización de hora y franjas del día.
        if h in {"mediodía", "mediodia", "a mediodia", "a mediodía"}:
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

        # Normalización hora
        if h_clean in {"mediodía", "mediodia"}:
            h_clean = "12:00"
        elif h_clean in {"esta tarde", "por la tarde", "tarde"}:
            if not f:
                f = now.strftime("%d-%m-%Y")
            h_clean = "17:00"
        elif h_clean in {"esta mañana", "por la mañana", "esta manana", "por la manana"}:
            if not f:
                f = now.strftime("%d-%m-%Y")
            h_clean = "09:00"
        elif h_clean in {"esta noche", "por la noche", "noche"}:
            if not f:
                f = now.strftime("%d-%m-%Y")
            h_clean = "21:00"
        elif re.fullmatch(r"\d{1,2}", h_clean):
            # Si viene solo la hora como "9" o "18", convertir a "09:00" / "18:00"
            hour_num = int(h_clean)
            if 0 <= hour_num <= 23:
                h_clean = f"{hour_num:02d}:00"

        return (
            (fecha_str or "").strip() if not f else f,
            (hora_str or "").strip() if not h_clean else h_clean,
        )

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
        cleaned = hora_str.strip().lower().replace("h", ":")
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

        data = reminder if isinstance(reminder, dict) else {}
        now = datetime.now()

        reminder_id = str(data.get("ReminderId") or "").strip()
        raw_text = data.get("Texto")
        texto = raw_text.strip() if isinstance(raw_text, str) else ""
        tono = self._normalizeTone(data.get("Tono"))

        fecha_raw, hora_raw = self._normalize_natural_datetime(
            data.get("Fecha"), data.get("Hora"), now
        )

        normalized = {
            "ReminderId": reminder_id,
            "Texto": texto,
            "Fecha": fecha_raw,
            "Hora": hora_raw,
            "Tono": tono,
        }

        if not fecha_raw and not hora_raw:
            return {
                "valid": False,
                "reason": "missing_datetime",
                "error": "Faltan la fecha y la hora.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        if not fecha_raw:
            return {
                "valid": False,
                "reason": "missing_date",
                "error": "Falta la fecha.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        if not hora_raw:
            return {
                "valid": False,
                "reason": "missing_time",
                "error": "Falta la hora.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        parsed_date = self._parse_date(fecha_raw)
        if parsed_date is None:
            return {
                "valid": False,
                "reason": "invalid_datetime",
                "error": "La fecha no es válida.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        parsed_time = self._parse_time(hora_raw)
        if parsed_time is None:
            return {
                "valid": False,
                "reason": "invalid_datetime",
                "error": "La hora no es válida.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        scheduled_dt = datetime.combine(parsed_date, parsed_time)
        if scheduled_dt <= now:
            return {
                "valid": False,
                "reason": "past_datetime",
                "error": "La fecha y hora deben estar en el futuro.",
                "reminder": normalized,
                "scheduled_dt": None,
                "scheduled_at": None,
            }

        normalized["Fecha"] = parsed_date.strftime("%d-%m-%Y")
        normalized["Hora"] = parsed_time.strftime("%H:%M")

        return {
            "valid": True,
            "reason": None,
            "error": None,
            "reminder": normalized,
            "scheduled_dt": scheduled_dt,
            "scheduled_at": scheduled_dt.strftime("%Y-%m-%d %H:%M"),
        }
    
# Descripción: consulta los recordatoris activos en Brain y prepara un resumen breve para el reloj.
    def handle_info_state(self):
        # Obtenemos ModelParms de forma segura, y si no existe, se usa un diccionario vacío

        model_parms = self.chatGPTResponse.get("ModelParms")
        if not isinstance(model_parms, dict):
            model_parms = {}
            self.chatGPTResponse["ModelParms"] = model_parms

        # Dejamos validado en "NO" y volvemos a REM_CAPTURE, dejando listo al agente para que, tras leer los recordatorios, el usuario pueda pedir crear, cancelar o salir en el siguiente mensaje. 

        model_parms["Validado"] = "No"
        model_parms["Estado"] = "REM_WAITING_REQUEST"


        try: 
            # Llamada al helper de Brian para listar los recordatorios no cerrados (límite corto para el reloj. Al pasar include_closed=False pides sólo los pendientes, y el limit=5 acota la salida para no saturar la pantalla pequeña del reloj.
            resultado = self.brain_api["list_reminders"](include_closed=False, limit=5)
            # Extraemos la lista "reminders" solo si resultado es un dict; si no, lista vacía [].
            recordatorios = resultado.get("reminders") if isinstance(resultado, dict) else []
            if not isinstance(recordatorios, list):
                recordatorios = []

            # Si no hay recordatorios activos, avisamos brevemente en pantalla y voz.
            if not recordatorios:
                self.set_message(
                    "No tienes recordatorios pendientes.",
                    "No tienes recordatorios pendientes.",
                )
                return
            # Construimos líneas cortas: cada elemento suele traer `text` y `scheduled_at`.
            partes = []
            for item in recordatorios:
                if not isinstance(item, dict):
                    continue
                # Texto descriptivo de la alarma, con .strip() limpia espacios; si el recordatorio no tiene texto, usamos "Alarma".
                texto = (item.get("text") or "").strip() or "Alarma"
                # (item.get("scheduled_at") or "") evita NoneType al hacer .strip().
                fecha_hora = str(item.get("scheduled_at") or "").strip()
                if fecha_hora:
                    partes.append(f"{texto} ({fecha_hora})")
                else:
                    partes.append(texto)

            # Unimos los elementos con " | " para leerlos/verlos de forma compacta en el reloj.
            resumen = "Recordatorios: " + " | ".join(partes)
            self.set_message(resumen, resumen)

        # Capturamos cualquier fallo de red o de la API de Brain para no romper la petición. Si falla la conexión o el endpoint lanza una excepción que se registra en self.logger. 
        except Exception as e:
            if self.logger:
                self.logger.error(f"Error consultando recordatorios: {e}")
            self.set_message(
                "No he podido consultar los recordatorios.",
                "Error al consultar los recordatorios.",
            )

    
    def createReminder(self, reminder):
        # 1. Convertir Fecha + Hora al formato final esperado por brain:
        #    YYYY-MM-DD HH:MM
        # 2. Llamar a brain_api["create_reminder"](...)
        validation = self.validateReminder(reminder)
        if not validation.get("valid") or not validation.get("scheduled_at"):
            reason = validation.get("error") or "Datos de recordatorio no válidos"
            raise ValueError(reason)

        normalized = validation["reminder"]
        scheduled_at = validation["scheduled_at"]

        resultado = self.brain_api["create_reminder"](
            text=normalized["Texto"],
            scheduled_at=scheduled_at,
            tone=normalized["Tono"],
        )

        if isinstance(reminder, dict):
            reminder.update(normalized)
            creado = resultado.get("reminder") if isinstance(resultado, dict) else {}
            if isinstance(creado, dict) and creado.get("reminder_id") is not None:
                reminder["ReminderId"] = str(creado["reminder_id"])
        return resultado

    def _find_cancel_target_id(self, reminder):
        explicit_id = str((reminder or {}).get("ReminderId") or "").strip()
        if explicit_id:
            return explicit_id, []

        user_text = (self.userMessageText or "").strip()
        # Si el usuario escribe un identificador o número claro (p. ej. "cancela el 12" o "id rem_5")
        id_match = re.search(r"\bid[:\s-]*([A-Za-z0-9_-]{1,32})\b", user_text, re.IGNORECASE)

        list_fn = (self.brain_api or {}).get("list_reminders")
        if not callable(list_fn):
            return (id_match.group(1) if id_match else None), []

        listing = list_fn(include_closed=False, limit=10) or {}
        reminders = listing.get("reminders") or []
        if not isinstance(reminders, list) or not reminders:
            return None, []

        # Comprobar si coincide con algún reminder_id
        tokens = set(re.findall(r"[a-zA-Z0-9_-]+", user_text.lower()))
        if id_match:
            tokens.add(id_match.group(1).lower())

        for item in reminders:
            if not isinstance(item, dict):
                continue
            rid = str(item.get("reminder_id") or "").strip()
            if rid and rid.lower() in tokens:
                return rid, [item]

        # Si solo hay 1 recordatorio activo y el usuario pide cancelar sin dar más detalle
        if len(reminders) == 1:
            only_item = reminders[0]
            return str(only_item.get("reminder_id") or "").strip(), [only_item]

        # Filtrar por palabras del texto o fecha/hora del recordatorio en curso o mensaje
        query_source = (
            f"{user_text} {(reminder or {}).get('Texto') or ''} "
            f"{(reminder or {}).get('Fecha') or ''} {(reminder or {}).get('Hora') or ''}"
        ).lower()

        stopwords = {
            "cancela", "cancelar", "anula", "anular", "borra", "borrar", "elimina", "eliminar",
            "recordatorio", "recordatorios", "alarma", "alarmas", "aviso", "avisos",
            "el", "la", "los", "las", "del", "de", "para", "por", "con", "uno", "una", "que",
        }
        keywords = [
            w for w in re.findall(r"[a-záéíóúñ0-9:]+", query_source)
            if (len(w) >= 3 or w.isdigit()) and w not in stopwords
        ]

        scored_matches = []
        for item in reminders:
            if not isinstance(item, dict):
                continue
            text_only = (item.get("text") or "").lower()
            full_haystack = (
                f"{text_only} {item.get('scheduled_at') or ''} "
                f"{item.get('reminder_id') or ''}"
            ).lower()
            score = sum(
                (2 if k in text_only else 1)
                for k in keywords
                if k in full_haystack
            )
            if score > 0:
                scored_matches.append((score, item))

        if not scored_matches:
            return None, []

        # Ordenar por mayor número de coincidencias; si hay empate en el máximo, pedir aclaración
        scored_matches.sort(key=lambda x: x[0], reverse=True)
        top_score = scored_matches[0][0]
        top_items = [item for score, item in scored_matches if score == top_score]

        if len(top_items) == 1:
            return str(top_items[0].get("reminder_id") or "").strip(), top_items

        return None, top_items

    # Intenta cancelar un recordatorio existente usando ReminderId o buscando por texto/fecha.
    def handle_cancel_state(self):
        model_parms = self.chatGPTResponse.get("ModelParms")
        if not isinstance(model_parms, dict):
            model_parms = {}
            self.chatGPTResponse["ModelParms"] = model_parms

        # Por defecto, tras intentar cancelar dejamos Validado en "No" y Estado en "REM_CAPTURE".
        model_parms["Validado"] = "No"

        reminder = model_parms.get("Reminder")
        if not isinstance(reminder, dict):
            reminder = {}

        # Limpiamos el posible ID y el texto que el usuario haya indicado para cancelar. Ya que raramente el usuario sabrá el id exacto del reminder, cogemos el texto de la alarma en lowercase para poder buscarlo por descripción. 
        reminder_id = str(reminder.get("ReminderId") or "").strip()
        texto_objetivo = (reminder.get("Texto") or "").strip().lower()

        try:
            # Si no tenemos ReminderId directo pero sí un texto, consultamos los activos para buscarlo.
            if not reminder_id and texto_objetivo:
                listado = self.brain_api["list_reminders"](include_closed=False, limit=10)  # Trae hasta 10 recordatorios no cerrados ni cancelados

                items = listado.get("reminders") if isinstance(listado, dict) else []
                if isinstance(items, list):
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        desc_item = (item.get("text") or "").strip().lower()
                        # Si listado es un diccionario lee su clave "reminders". Si no, usa [] y comprueba isinstance(items, list) antes de iterar.

                        if texto_objetivo in desc_item or desc_item == texto_objetivo:  
                            reminder_id = str(item.get("reminder_id") or "").strip()
                            break

            # Sin reminder_id no podemos llamar a cancel_reminder de forma segura.
            if not reminder_id:
                self.set_message(
                    "Indica qué recordatorio quieres cancelar.",
                    "¿Qué recordatorio quieres cancelar?",
                )
                return

            # Llamamos al endpoint de Brain para cancelar el recordatorio por su ID.
            respuesta = self.brain_api["cancel_reminder"](reminder_id)
            # Verificamos explícitamente `updated is True` para no anunciar éxito si no se actualizó.
            actualizado = bool(isinstance(respuesta, dict) and respuesta.get("updated") is True)

            if actualizado:
                # Limpiamos ReminderId del estado actual si coincidía con el cancelado.
                if str(reminder.get("ReminderId") or "").strip() == reminder_id:
                    reminder["ReminderId"] = ""
                self.set_message(
                    "Recordatorio cancelado.",
                    "Recordatorio cancelado.",
                )
            else:
                self.set_message(
                    "No se ha podido cancelar el recordatorio.",
                    "No se pudo cancelar.",
                )

        except Exception as e:
            if self.logger:
                self.logger.error(f"Error cancelando recordatorio: {e}")
            self.set_message(
                "Error al cancelar el recordatorio.",
                "Error al cancelar el recordatorio.",
            )

    

    def should_end_conversation_after_create(self, created_result):
        return True

    def set_message(self, text, voice_text=None):
        message_text = (text or "").strip() or "Indícame qué necesitas."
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

    # Descripción: recibe cadenas de fecha y hora, limpia los espacios con strip() y prueba una variedad de posibles formatos, devolviendo una fecha universal para el proyecto. Devuelve un error si falta alguno de los campos o si se sale de los formatos establecidos. 
    def _format_scheduled_at(self, fecha_str, hora_str): 
        fecha = (fecha_str or "").strip() # Limpieza de valores antes de convertirlos
        hora = (hora_str or "").strip() # Si es Null, lo conevierte en "". 
        if not fecha or not hora:  # Si la fecha o la hora es "" / null, lanzar un error
            raise ValueError("Fecha y hora son obligatorias.")
        for fmt in (    # Prueba posibles formatos de fecha.  
            "%Y-%m-%d %H:%M",
            "%Y-%m-%d %H:%M:%S",
            "%d-%m-%Y %H:%M",
            "%d-%m-%Y %H:%M:%S",
            "%d/%m/%Y %H:%M",
            "%d/%m/%Y %H:%M:%S",
            "%Y/%m/%d %H:%M",
            "%Y/%m/%d %H:%M:%S",
        ):
            try: 
                dt = datetime.strptime(f"{fecha} {hora}", fmt)
                return dt.strftime("%Y-%m-%d %H:%M") # Data final, vàlida per lectura
            except ValueError:
                continue
        raise ValueError(f"Formato de fecha/hora no soportado: '{fecha}' '{hora}'")
