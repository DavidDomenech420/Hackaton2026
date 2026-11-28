import datetime


class PedidoPiensoAgent:
    AGENT_NAME = "PedidoPienso"
    EXIT_STATES = {"PP_EXIT"}
    INFO_STATES = {
        "PP_INFO_FARMS",
        "PP_INFO_SILOS",
        "PP_INFO_PROGRAM",
        "PP_INFO_PEDIDO",
    }
    VALID_STATES = {
        "PP_WAITING_REQUEST",
        "PP_CAPTURE",
        "PP_CONFIRM",
        "PP_CREATE",
        "PP_INFO_FARMS",
        "PP_INFO_SILOS",
        "PP_INFO_PROGRAM",
        "PP_INFO_PEDIDO",
        "PP_EXIT",
    }

    def __init__(self, payload, brain_api, logger=None):
        self.payload = payload or {}
        self.brain_api = brain_api
        self.logger = logger

        self.userMessageText = (self.payload.get("user_text") or "").strip()
        self.prevState = self.load_previous_state()
        self.chatGPTResponse = self.prevState
        self.delete_conversation_requested = False

    def run(self):
        raise NotImplementedError("app.py debe orquestar el flujo del agente.")

    def end_conversation(self):
        """Solicita a Brain que elimine el contexto al terminar esta respuesta."""
        self.delete_conversation_requested = True

    def build_default_pedido(self):
        return {
            "Granja": "",
            "FechaPedido": "",
            "LoteGranja": "",
            "Lineas": [],
            "Observaciones": "",
        }

    def build_default_state(self):
        return {
            "ModelName": self.AGENT_NAME,
            "ModelParms": {
                "Pedido": [],
                "Estado": "PP_WAITING_REQUEST",
                "Validado": "No",
            },
            "Message_text": "Hola. Indicame que quieres hacer con el pedido de pienso.",
            "Message_voice": "Hola. Indicame que quieres hacer con el pedido de pienso.",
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
        pass
    
    def processResponse(self):
        model_parms = self.chatGPTResponse.get("ModelParms", {})
        estado = model_parms.get("Estado")
        validado = model_parms.get("Validado")
        pedidos = model_parms.get("Pedido") or []
        
        # Salida explicita del agente
        if estado in self.EXIT_STATES:
            if not (self.chatGPTResponse.get("Message_text", "").strip()):
                self.set_message("Saliendo del assistente de pedido de pienso", "Saliendo")
            self.end_conversation()
        
        # Creacion real del pedido si se ha completado validatePedido
        if estado == "PP_CREATE":
            if validado != "Si" or not pedidos:
                model_parms["Estado"] = "PP_CAPTURE"
                model_parms["Validado"] = "No"
                self.set_message(
                    "El pedido aun no es valido para registrarse. Revisa los datos.",
                    "El pedido aun no es valido."
                )
                return

            pedido = pedidos[0]
            try:
                resultado = self.createPedido(pedido)
                pedido_creado = resultado.get("pedido", {})
                pedido_id = pedido_creado.get("pedido_id", "")
                kilos_totales = pedido_creado.get("kilos_totales", "")

                texto_ok = f"Pedido {pedido_id} registrado ({kilos_totales} kg) para granja {pedido['Granja']}."
                voz_ok = f"Pedido {pedido_id} creado."
                self.set_message(texto_ok, voz_ok)

                if self.should_end_conversation_after_create(resultado):
                    self.end_conversation()

            except Exception as e:
                if self.logger:
                    self.logger.error(f"Error al crear pedido en Brain: {e}")
                # Degradamos a PP_CONFIRM sin marcar éxito si Brain falla
                model_parms["Estado"] = "PP_CONFIRM"
                self.set_message(
                    "Hubo un error al guardar el pedido. ¿Quieres que lo intente de nuevo?",
                    "Error al guardar el pedido. ¿Reintento?"
                )
            return
        
        # Para los demas estados no es necesario ejecutar ninguna accion.
        

    def validatePedido(self, pedido):

        # TODO participantes:
        # 1. Validar granja con brain_api["get_farm"](...)
        # 2. Validar lotes con brain_api["get_farm_lots"](...)
        # 3. Validar silos con brain_api["get_farm_silos"](...)
        # 4. Validar programa con brain_api["get_farm_program"](...)
        # 5. Validar piensos con brain_api["get_piensos"](...)
        # 6. Validar una sola granja y maximo 27000 kg por pedido
        raise NotImplementedError(
            "Implementa validatePedido para validar los datos del pedido."
        )
        

    def handle_info_state(self, estado):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "PP_CAPTURE"

        # TODO participantes:
        # Implementar aqui las consultas informativas opcionales:
        # - PP_INFO_FARMS
        # - PP_INFO_SILOS
        # - PP_INFO_PROGRAM
        # - PP_INFO_PEDIDO
        self.set_message(
            f"Consulta informativa {estado} no implementada todavia."
        )

    def createPedido(self, pedido):
        # TODO participantes:
        # 1. Convertir el pedido a la estructura lines esperada por brain
        # 2. Llamar a brain_api["create_pedido"](...)
        lines = []
        for linea in pedido.get("Lineas", []):
            pienso = str(linea.get("Pienso", "")).strip()
            for lineaPienso in linea.get("LineasPienso", []):
                lines.append({
                    "pienso": pienso,
                    "kilos": float(lineaPienso["Kilos"]),
                    "silo": str(lineaPienso["Silo"])
                })
        
        fecha = str(pedido.get("FechaPedido", "")).strip()
        if not fecha:
            fecha = datetime.now().strftime("%Y%m%d")
        
        return self.brain_api["create_pedido"](
            granja=str(pedido["Granja"]).strip(),
            fecha_pedido=fecha,
            lote_granja=str(pedido["LoteGranja"]).strip(),
            lines=lines,
            observaciones=str(pedido.get("Observaciones", "")).strip()
        )

    def should_end_conversation_after_create(self, created_result):
        # TODO participantes:
        # Devuelve True si quieres cerrar el agente al crear pedido.
        # Devuelve False si quieres seguir dentro del agente.
        return True


    def set_message(self, message_text, message_voice=None):
        self.chatGPTResponse["Message_text"] = message_text
        self.chatGPTResponse["Message_voice"] = message_voice or message_text

    def build_result(self):
        reply_text = (self.chatGPTResponse.get("Message_text") or "").strip()
        reply_voice = (self.chatGPTResponse.get("Message_voice") or reply_text).strip()
        return {
            "reply": reply_text or "No tengo una respuesta valida ahora mismo.",
            "voice_reply": reply_voice or reply_text,
            "delete_conversation": self.delete_conversation_requested,
            "agent_state": self.chatGPTResponse,
        }
