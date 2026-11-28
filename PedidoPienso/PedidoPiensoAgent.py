import calendar
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo  # Estàndard a Python 3.9+ per a zones horàries (Europe/Madrid)
from difflib import SequenceMatcher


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
        # primer de tot, anem a assegurar-nos de que el JSON que ha retornat el model d'IA és un diccionari i té totes les claus que espero.
        # si el model s'ha deixat alguna clau o ha retornat Null, el codi no peti.
        # en Python, hem de cridar a self sempre. És com "this" a Java, però a Python s'expressa explícitament.
        # dict és com un HashMap de Java. Parelles clau-valor per a representar objectes JSON.
        if not isinstance(self.chatGPTResponse, dict):
            self.chatGPTResponse  = self.build_default_state() # el build_default_state() serveix per cridar un altre mètode de la mateixa classe.

        # Per si de cas, posarem el nom del model un altre cop, ja que la IA es pot inventar coses que no volem...
        self.chatGPTResponse["ModelName"] = self.AGENT_NAME

        # Ara anem a comprovar si ModelParams és un diccionari
        model_parms = self.chatGPTResponse.get("ModelParms")
        if not isinstance(model_parms, dict):
            model_parms = {}
            self.chatGPTResponse["ModelParms"] = model_parms

        estado = str(model_parms.get("Estado") or "").strip()
        if estado not in self.VALID_STATES:
            estado = "PP_CAPTURE"
        model_parms["Estado"] = estado

        # Per defecte sempre marquem Validado com a "No" fins que ho comprovem nosaltres
        model_parms["Validado"] = "No"

        # Comprovem que Pedido sigui una llista (ArrayList en Java)
        pedidos = model_parms.get("Pedido")
        if not isinstance(pedidos, list):
            pedidos = []
            model_parms["Pedido"] = pedidos

        # Assegurem que hi hagi un missatge de text i de veu mínims
        msg_text = str(self.chatGPTResponse.get("Message_text") or "").strip()
        msg_voice = str(self.chatGPTResponse.get("Message_voice") or msg_text).strip()
        self.set_message(msg_text or "¿En que puedo ayudarte con el pedido?", msg_voice)

        # 2. si està en sortida o esperant petició
        if estado in self.EXIT_STATES or estado == "PP_WAITING_REQUEST":
            return

        # Si és una consulta informativa opcional
        if estado in self.INFO_STATES:
            self.handle_info_state(estado)
            return

        # 3. VALIDACIÓ DE NEGOCI
        # Si no hi ha cap comanda encara dins la llista, seguim capturant dades
        if len(pedidos) == 0:
            model_parms["Estado"] = "PP_CAPTURE"
            return

        pedido = pedidos[0]
        # Si l'element 0 no és un diccionari, el reiniciem
        if not isinstance(pedido, dict):
            pedido = self.build_default_pedido()
            pedidos[0] = pedido

        # Cridem al nostre mètode de validació (Fase 2)
        es_valido, mensaje_error = self.validatePedido(pedido)

        if not es_valido:
            # Si falla alguna regla, tornem a captura i avisem l'usuari
            model_parms["Estado"] = "PP_CAPTURE"
            model_parms["Validado"] = "No"
            self.set_message(mensaje_error, mensaje_error)
            return

        # Si passa el 100% de les regles!
        model_parms["Validado"] = "Si"

        # Mirem quin era l'estat abans d'aquest missatge
        estado_previo = self.prevState.get("ModelParms", {}).get("Estado", "")

        # Només passem a PP_CREATE si ABANS ja estàvem a PP_CONFIRM i el LLM ha detectat que l'usuari confirma
        if estado_previo == "PP_CONFIRM" and estado == "PP_CREATE":
            model_parms["Estado"] = "PP_CREATE"
        else:
            # Si no havia confirmat encara, passem a PP_CONFIRM i fem resum
            model_parms["Estado"] = "PP_CONFIRM"
            resumen = self._construir_resumen(pedido)
            self.set_message(
                f"{resumen} ¿Confirmas el pedido?",
                "Revisa el resumen y dime si confirmas el pedido."
            )

    def _construir_resumen(self, pedido):
        # Funció auxiliar per muntar un text curtet per a la pantalla del rellotge
        granja = pedido.get("Granja", "")
        lote = pedido.get("LoteGranja", "")
        partes = []
        for linea in pedido.get("Lineas", []):
            pienso = linea.get("Pienso", "")
            for lp in linea.get("LineasPienso", []):
                kilos = lp.get("Kilos", "")
                silo = lp.get("Silo", "")
                partes.append(f"{kilos}kg de {pienso} en silo {silo}")
        detalle = ", ".join(partes)
        return f"Granja {granja} (lote {lote}): {detalle}."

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

    # Funcions addiccionals per a validate_pedido(...):

    # buscar_mejor_coincidencia és per passar de petits errors que tingui la IA als codis que necessita la lògica per a funcionar. Es fa a partir d'una llibreria, anomenada difflib. Així, no ens hem d'instal·lar jellyfish.
    def _buscar_mejor_coincidencia(self, texto_usuario, candidatos, clave_codigo, clave_nombre):
        """Helper para hacer matching de granja o pienso contra el catalogo oficial."""
        consulta = str(texto_usuario or "").strip().lower()
        if not consulta:
            return None, []

        # 1. Comprovació exacta per codi (ex: "0009" o "CC-31")
        for item in candidatos:
            if str(item.get(clave_codigo, "")).strip().lower() == consulta:
                return item, []

        # 2. Cerca per similitud combinant codi + nom
        puntuados = []
        for item in candidatos:
            cod = str(item.get(clave_codigo, "")).strip()
            nom = str(item.get(clave_nombre, "")).strip()
            etiqueta = f"{cod} {nom}".lower()
            score = SequenceMatcher(None, consulta, etiqueta).ratio()
            if consulta in etiqueta:
                score = max(score, 0.85)
            if score >= 0.55:
                puntuados.append((score, item))

        puntuados.sort(key=lambda x: x[0], reverse=True)

        if len(puntuados) == 0:
            return None, []
        if len(puntuados) > 1 and (puntuados[0][0] - puntuados[1][0]) < 0.12:
            # Hi ha diversos candidats molt semblants -> demanem aclariment
            return None, [x[1] for x in puntuados[:3]]

        return puntuados[0][1], []

    def validatePedido(self, pedido):
            # 1. VALIDAR I RESOLRE GRANJA
            granja_raw = str(pedido.get("Granja") or "").strip() # treu de pedido el que ha escrit la IA al camp granja (granja està dins de pedido.)
            # si ha retornat None, ho converteix en text buit per a que no peti
            if not granja_raw: # Un String buit ("") es considera False (isEmpty())
                return False, "¿Para que granja quieres hacer el pedido?"

            # es demana tota la llista de granges a la BBDD (Brain)
            granjas_resp = self.brain_api["get_farms"](vigente_only=False) # cridem a la funció get_farms per a que retorni totes les granges, tant actives com inactives.
            todas_granjas = granjas_resp.get("farms", []) # com que l'API retorna un JSON, ens quedem només amb la llista de granges.

            # ara hem de buscar quina granja coincideix. A Python, un mètode pot retornar +1 cosa, separada per comes.
            granja_obj, empates = self._buscar_mejor_coincidencia(
                granja_raw, todas_granjas, "Granja", "Nombre"
            )
            # llista buida és com posar [] en Python.
            if empates:
                opciones = ", ".join([f"{g['Granja']} ({g['Nombre']})" for g in empates])
                return False, f"He encontrado varias granjas parecidas: {opciones}. ¿Cual eliges?"
            if not granja_obj:
                return False, f"No encuentro ninguna granja llamada '{granja_raw}'. Dime el codigo o nombre correcto."

            # Comprovar que estigui vigent
            if granja_obj.get("Vigente") is not True:
                return False, f"La granja {granja_obj['Granja']} ({granja_obj['Nombre']}) no esta vigente."

            # Guardem el codi oficial normalitzat
            granja_id = granja_obj["Granja"]
            pedido["Granja"] = granja_id

            # 2. VALIDAR LOT ACTIU
            lotes_resp = self.brain_api["get_farm_lots"](granja_id)
            lotes_activos = [l for l in lotes_resp.get("lots", []) if l.get("Estado") is True]

            if len(lotes_activos) == 0:
                return False, f"La granja {granja_id} no tiene ningun lote activo."
            elif len(lotes_activos) == 1:
                pedido["LoteGranja"] = lotes_activos[0]["Lote"]
            else:
                # Si hi ha més d'un lot actiu, l'usuari n'ha d'escollir un
                lote_actual = str(pedido.get("LoteGranja") or "").strip()
                codigos_lotes = [l["Lote"] for l in lotes_activos]
                if lote_actual not in codigos_lotes:
                    lista_txt = ", ".join(codigos_lotes)
                    return False, f"La granja tiene varios lotes activos ({lista_txt}). ¿Para cual es el pedido?"

            # 3. VALIDAR SILOS I CAPACITATS + 4. RANG GLOBAL DE QUILOS (5000 - 27000)
            lineas = pedido.get("Lineas")
            if not isinstance(lineas, list) or len(lineas) == 0:
                return False, "¿Que pienso? ¿Cuantos kilos y en que silo quieres pedir?"

            silos_resp = self.brain_api["get_farm_silos"](granja_id)
            # Creem un mapa {silo_id: capacidad} per consultar-ho ràpid
            capacidad_silos = {
                str(s["Silo"]): float(s["Capacidad"]) for s in silos_resp.get("silos", [])
            }

            kilos_por_silo = {}
            total_kilos = 0.0

            for linea in lineas:
                if not str(linea.get("Pienso") or "").strip():
                    return False, "¿Que tipo de pienso quieres pedir?"
                lineas_pienso = linea.get("LineasPienso")
                if not isinstance(lineas_pienso, list) or len(lineas_pienso) == 0:
                    return False, f"Indica los kilos y el silo para el pienso {linea['Pienso']}."

                for lp in lineas_pienso:
                    silo_str = str(lp.get("Silo") or "").strip()
                    # Netegem per si la IA posa "silo 2" en lloc de "2"
                    silo_id = "".join([c for c in silo_str if c.isdigit()])
                    if not silo_id or silo_id not in capacidad_silos:
                        disponibles = ", ".join(capacidad_silos.keys())
                        return False, f"El silo '{silo_str}' no existe en esta granja. Silos disponibles: {disponibles}."

                    try:
                        kilos = float(lp.get("Kilos") or 0)
                    except ValueError:
                        kilos = 0.0

                    if kilos <= 0:
                        return False, f"Los kilos para el silo {silo_id} deben ser mayores que 0."

                    lp["Silo"] = silo_id
                    lp["Kilos"] = kilos

                    kilos_por_silo[silo_id] = kilos_por_silo.get(silo_id, 0.0) + kilos
                    total_kilos += kilos

                    if kilos_por_silo[silo_id] > capacidad_silos[silo_id]:
                        cap = int(capacidad_silos[silo_id])
                        return False, f"El silo {silo_id} tiene capacidad maxima de {cap} kg y estas pidiendo {int(kilos_por_silo[silo_id])} kg."

            if total_kilos < 5000 or total_kilos > 27000:
                return False, f"El pedido total es de {int(total_kilos)} kg y debe estar entre 5000 y 27000 kg."

            # 5. MATCHING DE PINSOS I PROGRAMA DEL CIRCUIT (MADRES vs ENGORDE)
            piensos_resp = self.brain_api["get_piensos"]()
            catalogo_piensos = piensos_resp.get("piensos", [])

            # Sumem quants quilos s'estan demanant de cada codi oficial de pinso
            kilos_por_pienso = {}
            for linea in lineas:
                pienso_raw = str(linea.get("Pienso") or "").strip()
                pienso_obj, empates_p = self._buscar_mejor_coincidencia(
                    pienso_raw, catalogo_piensos, "Pienso", "Descripcion"
                )
                if empates_p:
                    opciones = ", ".join([f"{p['Pienso']} ({p['Descripcion']})" for p in empates_p])
                    return False, f"Hay varios piensos parecidos: {opciones}. ¿Cual quieres?"
                if not pienso_obj:
                    return False, f"No encuentro el pienso '{pienso_raw}' en el catalogo."

                pienso_id = pienso_obj["Pienso"]
                linea["Pienso"] = pienso_id  # Normalitzem al codi oficial

                suma_linea = sum(float(lp["Kilos"]) for lp in linea["LineasPienso"])
                kilos_por_pienso[pienso_id] = kilos_por_pienso.get(pienso_id, 0.0) + suma_linea

            # Consultem el programa de la granja
            program_resp = self.brain_api["get_farm_program"](granja_id)
            program = program_resp.get("program", {})
            program_type = str(program.get("program_type") or "").strip().upper()
            rows = program.get("rows", [])

            if program_type == "MADRES":
                # Regla MADRES: per cada línia, la parella (Silo, Pienso) ha d'existir al programa
                permitidos = {(int(r["Silo"]), str(r["Pienso"]).strip()) for r in rows}
                for linea in lineas:
                    p_id = linea["Pienso"]
                    for lp in linea["LineasPienso"]:
                        s_id = int(lp["Silo"])
                        if (s_id, p_id) not in permitidos:
                            return False, f"El pienso {p_id} no esta permitido en el silo {s_id} para esta granja de madres."

            elif program_type == "ENGORDE":
                if not rows:
                    return False, f"La granja {granja_id} no tiene filas de programa de engorde."

                # Ordenem les etapes de menor a major i busquem l'etapa actual
                rows_ordenadas = sorted(rows, key=lambda r: int(r["Etapa"]))
                max_etapa = max(int(r["Etapa"]) for r in rows_ordenadas)

                # Etapa actual = la més alta amb Real > 0 (si totes són 0, etapa 1)
                etapas_con_consumo = [int(r["Etapa"]) for r in rows_ordenadas if float(r.get("Real") or 0) > 0]
                etapa_actual = max(etapas_con_consumo) if etapas_con_consumo else 1

                # Creem un mapa d'etapa -> fila del programa i mapa de pienso_id -> info del catàleg
                fila_por_etapa = {int(r["Etapa"]): r for r in rows_ordenadas}
                info_catalogo = {p["Pienso"]: p for p in catalogo_piensos}

                # Agrupem els quilos demanats per etapa
                kilos_por_etapa = {}
                for p_id, kg in kilos_por_pienso.items():
                    p_info = info_catalogo.get(p_id, {})
                    etapa_p = p_info.get("Etapa")

                    # Si Etapa és None, és un pinso de MADRES i no val per ENGORDE
                    if etapa_p is None:
                        return False, f"El pienso {p_id} no pertenece al circuito de engorde."

                    etapa_p = int(etapa_p)

                    # Només permetem l'etapa actual o la següent (mai anteriors ni salts de +2)
                    if etapa_p not in (etapa_actual, etapa_actual + 1):
                        return False, f"El pienso {p_id} (etapa {etapa_p}) no corresponde a la etapa actual ({etapa_actual})."

                    # Regla obligatòria: a l'última etapa NO es permet pinso medicat
                    if etapa_p == max_etapa and p_info.get("Medicado") is True:
                        return False, f"El pienso {p_id} es medicado y no esta permitido en la ultima etapa ({max_etapa})."

                    # Comprovem que el pinso sigui el que toca al programa d'aquesta granja per aquella etapa
                    fila_prog = fila_por_etapa.get(etapa_p)
                    if not fila_prog or str(fila_prog.get("Pienso")).strip() != p_id:
                        return False, f"El pienso {p_id} no esta disponible en la granja-etapa actual."

                    kilos_por_etapa[etapa_p] = kilos_por_etapa.get(etapa_p, 0.0) + kg

                # Validem límits de mínim per passar d'etapa i màxim permès
                fila_act = fila_por_etapa[etapa_actual]
                prevista_act = float(fila_act["Prevista"])
                real_act = float(fila_act["Real"])
                desvio_inf_act = float(fila_act["DesvioInf"])
                desvio_sup_act = float(fila_act["Desvio"])

                min_pasar = prevista_act * (1.0 - desvio_inf_act / 100.0)
                max_act = prevista_act * (1.0 + desvio_sup_act / 100.0)
                proyectado_act = real_act + kilos_por_etapa.get(etapa_actual, 0.0)

                # 1. No superar el màxim de l'etapa actual
                if proyectado_act > max_act:
                    disponible = max(0, int(max_act - real_act))
                    return False, f"Superas el maximo permitido para la etapa {etapa_actual}. Solo quedan {disponible} kg disponibles."

                # 2. Si demana pinso de l'etapa següent, ha d'haver arribat al mínim de l'actual
                if (etapa_actual + 1) in kilos_por_etapa:
                    if proyectado_act < min_pasar:
                        faltan = int(min_pasar - proyectado_act)
                        return False, f"Para pedir pienso de la etapa {etapa_actual + 1}, aun faltan {faltan} kg de la etapa {etapa_actual}."

                    # Comprovem també que no superi el màxim de l'etapa següent
                    fila_sig = fila_por_etapa[etapa_actual + 1]
                    prevista_sig = float(fila_sig["Prevista"])
                    real_sig = float(fila_sig["Real"])
                    desvio_sup_sig = float(fila_sig["Desvio"])
                    max_sig = prevista_sig * (1.0 + desvio_sup_sig / 100.0)

                    if (real_sig + kilos_por_etapa[etapa_actual + 1]) > max_sig:
                        disponible_sig = max(0, int(max_sig - real_sig))
                        return False, f"Superas el maximo permitido en la etapa {etapa_actual + 1} (maximo disponible: {disponible_sig} kg)."
            else:
                return False, f"Tipo de circuito de granja desconocido: {program_type}."

            # 6. DATA DE LA COMANDA (per defecte avui en format YYYYMMDD si ve buida)
            fecha = str(pedido.get("FechaPedido") or "").strip()
            if not fecha:
                pedido["FechaPedido"] = datetime.now().strftime("%Y%m%d")

            # Si ha passat totes les comprovacions, la comanda és 100% vàlida!
            return True, ""

    # OPCIONAL 6: CÀLCUL DE DATA D'ENTREGA (TALL A LES 13:00 HORA D'ESPANYA)
    def _calcular_fecha_entrega(self, fecha_usuario_str):
        """
        Calcula FechaPedido en format YYYYMMDD segons les regles opcionals:
        - Hora de tall: 13:00 (Europe/Madrid).
        - Si no hi ha data: +1 dia (<13:00) o +2 dies (>=13:00), evitant cap de setmana.
        - Divendres: <13:00 -> dilluns; >=13:00 -> dimarts.
        - Si l'usuari indica data o 'dia X': es respecta si es laborable; si es cap de setmana,
          passa a dilluns (<13:00) o dimarts (>=13:00).
        """
        ahora_es = datetime.now(ZoneInfo("Europe/Madrid"))
        es_antes_corte = ahora_es.hour < 13
        hoy = ahora_es.date()

        raw = str(fecha_usuario_str or "").strip().lower()
        fecha_objetivo = None

        if raw:
            # Cas A: Format YYYYMMDD o YYYY-MM-DD / DD/MM/YYYY
            solo_digitos = "".join([c for c in raw if c.isdigit()])
            if len(solo_digitos) == 8:
                try:
                    fecha_objetivo = datetime.strptime(solo_digitos, "%Y%m%d").date()
                except ValueError:
                    fecha_objetivo = None
            # Cas B: Expressió tipus "dia 25" o "25"
            elif 1 <= len(solo_digitos) <= 2:
                dia_num = int(solo_digitos)
                anio, mes = hoy.year, hoy.month
                ultimo_dia_mes = calendar.monthrange(anio, mes)[1]
                if 1 <= dia_num <= ultimo_dia_mes:
                    candidata = hoy.replace(day=dia_num)
                    # Si el dia ja ha passat aquest mes, passem al mes següent
                    if candidata < hoy:
                        if mes == 12:
                            anio += 1
                            mes = 1
                        else:
                            mes += 1
                        ultimo_dia_mes = calendar.monthrange(anio, mes)[1]
                        dia_num = min(dia_num, ultimo_dia_mes)
                        candidata = hoy.replace(year=anio, month=mes, day=dia_num)
                    fecha_objetivo = candidata

        # Si l'usuari ha donat una data concreta vàlida
        if fecha_objetivo is not None:
            # weekday(): 0=Dilluns ... 4=Divendres, 5=Dissabte, 6=Diumenge
            if fecha_objetivo.weekday() in (5, 6):
                dias_hasta_lunes = 7 - fecha_objetivo.weekday()
                fecha_objetivo += timedelta(days=dias_hasta_lunes)
                if not es_antes_corte:
                    fecha_objetivo += timedelta(days=1)  # Dimarts si és >= 13:00
            return fecha_objetivo.strftime("%Y%m%d")

        # Si no ha donat data (càlcul automàtic per defecte)
        if hoy.weekday() == 4:  # Excepció del divendres
            fecha_objetivo = hoy + timedelta(days=3 if es_antes_corte else 4)
        else:
            salto = 1 if es_antes_corte else 2
            fecha_objetivo = hoy + timedelta(days=salto)
            # Si cau en dissabte (5) o diumenge (6), movem al següent dia laborable
            while fecha_objetivo.weekday() in (5, 6):
                fecha_objetivo += timedelta(days=1)

        return fecha_objetivo.strftime("%Y%m%d")

    # OPCIONAL 1: CONSULTES INFORMATIVES (PP_INFO_*)
    def handle_info_state(self, estado):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        # Tornem l'estat a captura perquè la conversa segueixi fluida
        model_parms["Estado"] = "PP_CAPTURE"

        pedidos = model_parms.get("Pedido") or []
        pedido_actual = pedidos[0] if (isinstance(pedidos, list) and len(pedidos) > 0) else {}
        granja_raw = str(pedido_actual.get("Granja") or "").strip()

        if estado == "PP_INFO_FARMS":
            farms = self.brain_api["get_farms"](vigente_only=True).get("farms", [])
            if not farms:
                self.set_message("No hay granjas vigentes disponibles.", "No hay granjas disponibles.")
                return
            # Mostrem les primeres 6 per no saturar la pantalla del rellotge
            lista = ", ".join([f"{f['Granja']} ({f['Nombre']})" for f in farms[:6]])
            extra = f" y {len(farms) - 6} mas" if len(farms) > 6 else ""
            self.set_message(
                f"Granjas disponibles: {lista}{extra}.",
                f"Tienes {len(farms)} granjas disponibles. Dime cual quieres."
            )
            return

        if estado == "PP_INFO_PEDIDO":
            if not granja_raw and not pedido_actual.get("Lineas"):
                self.set_message("Aun no has iniciado ningun pedido.", "No hay ningun pedido en curso.")
                return
            resumen = self._construir_resumen(pedido_actual)
            self.set_message(f"Pedido actual: {resumen}", "Este es el estado de tu pedido.")
            return

        # Per a PP_INFO_SILOS i PP_INFO_PROGRAM necessitem tenir una granja identificada
        if not granja_raw:
            self.set_message("Indicame primero de que granja quieres consultar la informacion.", "Dime primero la granja.")
            return

        todas_granjas = self.brain_api["get_farms"](vigente_only=False).get("farms", [])
        granja_obj, _ = self._buscar_mejor_coincidencia(granja_raw, todas_granjas, "Granja", "Nombre")
        if not granja_obj:
            self.set_message(f"No encuentro la granja '{granja_raw}'.", "No encuentro esa granja.")
            return

        g_id = granja_obj["Granja"]
        pedido_actual["Granja"] = g_id

        if estado == "PP_INFO_SILOS":
            silos = self.brain_api["get_farm_silos"](g_id).get("silos", [])
            txt_silos = ", ".join([f"Silo {s['Silo']} ({int(s['Capacidad'])} kg)" for s in silos])
            self.set_message(
                f"Silos de granja {g_id}: {txt_silos}.",
                f"La granja {g_id} tiene {len(silos)} silos disponibles."
            )
        elif estado == "PP_INFO_PROGRAM":
            prog = self.brain_api["get_farm_program"](g_id).get("program", {})
            p_type = prog.get("program_type", "")
            rows = prog.get("rows", [])
            if p_type == "MADRES":
                txt = ", ".join([f"Silo {r['Silo']}: {r['Pienso']}" for r in rows])
                self.set_message(f"Programa MADRES ({g_id}): {txt}.", "Este es el programa de madres.")
            else:
                etapa_act, fila_act, _ = self._obtener_etapa_actual_engorde(rows)
                pendiente = max(0, int(float(fila_act["Prevista"]) - float(fila_act["Real"])))
                self.set_message(
                    f"Granja {g_id} (ENGORDE): Etapa {etapa_act}, pienso {fila_act['Pienso']}, pendiente {pendiente} kg.",
                    f"Etapa {etapa_act}, pienso {fila_act['Pienso']}, faltan {pendiente} kilos."
                )

    # OPCIONAL 5: MISSATGE INFORMATIU DE LA GRANJA DESPRÉS DE VALIDAR-LA
    def _generar_info_etapa_granja(self, granja_id):
        """Retorna un text breu amb l'etapa actual, pinso principal i pendent (Prevista - Real)."""
        try:
            prog = self.brain_api["get_farm_program"](granja_id).get("program", {})
            if str(prog.get("program_type") or "").upper() != "ENGORDE":
                return ""
            rows = prog.get("rows", [])
            if not rows:
                return ""
            etapa_act, fila_act, _ = self._obtener_etapa_actual_engorde(rows)
            pendiente = max(0, int(float(fila_act["Prevista"]) - float(fila_act["Real"])))
            return f"Granja {granja_id}: etapa {etapa_act}, pienso principal {fila_act['Pienso']} (pendiente: {pendiente} kg)."
        except Exception:
            return ""

    def _obtener_etapa_actual_engorde(self, rows):
        """Helper reutilitzable per calcular l'etapa actual d'una granja d'ENGORDE."""
        rows_ordenadas = sorted(rows, key=lambda r: int(r["Etapa"]))
        max_etapa = max(int(r["Etapa"]) for r in rows_ordenadas)
        etapas_con_consumo = [int(r["Etapa"]) for r in rows_ordenadas if float(r.get("Real") or 0) > 0]
        etapa_actual = max(etapas_con_consumo) if etapas_con_consumo else 1
        fila_por_etapa = {int(r["Etapa"]): r for r in rows_ordenadas}
        return etapa_actual, fila_por_etapa[etapa_actual], max_etapa

    # OPCIONAL 4: VALIDACIÓ DE PINSOS SECUNDARIS EN ENGORDE (DINS DE validatePedido)

    # Dins de validatePedido(), a la branca elif program_type == "ENGORDE":
    # Substituïm la comprovació estricta de pinso únic per aquesta lògica que admet secundaris:
    def _validar_pienso_engorde_con_secundarios(self, p_id, kg, p_info, etapa_actual, max_etapa, fila_por_etapa):
        etapa_p = p_info.get("Etapa")
        if etapa_p is None:
            return False, f"El pienso {p_id} es de madres y no vale para engorde."

        etapa_p = int(etapa_p)
        if etapa_p not in (etapa_actual, etapa_actual + 1):
            return False, f"El pienso {p_id} (etapa {etapa_p}) no corresponde a la etapa actual ({etapa_actual})."

        if etapa_p == max_etapa and p_info.get("Medicado") is True:
            return False, f"El pienso {p_id} es medicado y no esta permitido en la ultima etapa ({max_etapa})."

        fila_prog = fila_por_etapa.get(etapa_p)
        if not fila_prog:
            return False, f"No hay programa definido para la etapa {etapa_p}."

        es_principal = p_info.get("Principal") is True
        if es_principal:
            # Si és principal, ha de coincidir exactament amb el del programa de la granja
            if str(fila_prog.get("Pienso")).strip() != p_id:
                return False, f"El pienso {p_id} no esta disponible en la granja-etapa actual."
        else:
            # OPCIONAL 4: Pienso secundari d'ENGORDE -> validar contra el pendent (Prevista - Real)
            pendiente = float(fila_prog["Prevista"]) - float(fila_prog["Real"])
            if kg > pendiente:
                return False, f"El pienso secundario {p_id} supera el pendiente de la etapa {etapa_p} ({max(0, int(pendiente))} kg)."

        return True, ""

    # OPCIONAL 2: DIVISIÓ AUTOMÀTICA DE COMANDES GRANS (> 27.000 KG)

    def _dividir_en_pedidos_validos(self, pedido):
        """
        Si total_kilos > 27000, divide las lineas en trozos de entre 5000 y 27000 kg.
        Retorna (lista_pedidos, error_msg). Si error_msg != "", no se puede dividir validamente.
        """
        MAX_KG = 27000.0
        MIN_KG = 5000.0

        # Aplanem totes les sublínies (pienso, silo, kilos) per repartir-les en paquets
        items = []
        for linea in pedido.get("Lineas", []):
            for lp in linea.get("LineasPienso", []):
                items.append({
                    "Pienso": linea["Pienso"],
                    "Silo": lp["Silo"],
                    "Kilos": float(lp["Kilos"])
                })

        total = sum(x["Kilos"] for x in items)
        if total <= MAX_KG:
            return [pedido], ""

        bloques = []
        bloque_actual = []
        kilos_bloque = 0.0

        for item in items:
            restante = item["Kilos"]
            while restante > 0:
                espacio = MAX_KG - kilos_bloque
                if espacio == 0:
                    bloques.append(bloque_actual)
                    bloque_actual = []
                    kilos_bloque = 0.0
                    espacio = MAX_KG

                asignar = min(restante, espacio)
                bloque_actual.append({
                    "Pienso": item["Pienso"],
                    "Silo": item["Silo"],
                    "Kilos": asignar
                })
                kilos_bloque += asignar
                restante -= asignar

        if bloque_actual:
            bloques.append(bloque_actual)

        # Si l'últim bloc queda per sota de 5000 kg, intentem reequilibrar amb l'anterior
        if len(bloques) >= 2:
            sum_ultimo = sum(x["Kilos"] for x in bloques[-1])
            sum_penultimo = sum(x["Kilos"] for x in bloques[-2])
            if sum_ultimo < MIN_KG:
                faltan = MIN_KG - sum_ultimo
                if (sum_penultimo - faltan) >= MIN_KG:
                    # Movem quilos del penúltim bloc a l'últim
                    mover = faltan
                    for x in reversed(bloques[-2]):
                        if mover <= 0:
                            break
                        trasvase = min(x["Kilos"], mover)
                        x["Kilos"] -= trasvase
                        bloques[-1].insert(0, {"Pienso": x["Pienso"], "Silo": x["Silo"], "Kilos": trasvase})
                        mover -= trasvase
                    bloques[-2] = [x for x in bloques[-2] if x["Kilos"] > 0]
                else:
                    return [], f"Al dividir el pedido de {int(total)} kg, el ultimo camion queda con {int(sum_ultimo)} kg (minimo 5000 kg)."

        # Reconstruïm cada bloc amb l'estructura oficial de Pedido
        pedidos_divididos = []
        for b in bloques:
            nuevo_p = {
                "Granja": pedido["Granja"],
                "FechaPedido": pedido["FechaPedido"],
                "LoteGranja": pedido["LoteGranja"],
                "Lineas": [],
                "Observaciones": pedido.get("Observaciones", ""),
            }
            por_pienso = {}
            for item in b:
                por_pienso.setdefault(item["Pienso"], []).append({
                    "Kilos": item["Kilos"],
                    "Silo": item["Silo"]
                })
            for p_id, lps in por_pienso.items():
                nuevo_p["Lineas"].append({"Pienso": p_id, "LineasPienso": lps})
            pedidos_divididos.append(nuevo_p)

        return pedidos_divididos, ""

    def handle_info_state(self, estado):
        model_parms = self.chatGPTResponse["ModelParms"]
        model_parms["Validado"] = "No"
        model_parms["Estado"] = "PP_CAPTURE"

        # TODO participantes:
        # Implementar aqui las consultas informativas opcionales:
        # - PP_INFO_FARMS
        # -      # - PP_INFO_PEDIDO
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
