import { useState, useEffect, useRef } from "react";
import {
  Wheat, Bell, Warehouse, Watch, RefreshCw, Send,
  CheckCircle2, Clock, Search, AlertCircle, Layers, Flower2
} from "lucide-react";

const API_BASE = "http://127.0.0.1:5000";

export default function App() {
  const [tab, setTab] = useState("dashboard"); // dashboard | granges | simulador
  const [pedidos, setPedidos] = useState([]);
  const [recordatorios, setRecordatorios] = useState([]);
  const [farms, setFarms] = useState([]);
  const [selectedFarm, setSelectedFarm] = useState(null);
  const selectedFarmRef = useRef(null);
  const [farmDetalle, setFarmDetalle] = useState(null);
  const [search, setSearch] = useState("");
  const [lastSync, setLastSync] = useState("");

  // Estat per a l'avís gegant quan arriba l'hora d'un recordatori
  const [alertaActiva, setAlertaActiva] = useState(null);
  const alertesMostradesRef = useRef(new Set());

  // Estat per al Simulador del Rellotge (sincronitzat amb el rellotge real + xat web)
  const [watchInput, setWatchInput] = useState("");
  const [watchState, setWatchState] = useState(null);
  const [liveClockLogs, setLiveClockLogs] = useState([]);
  const [localSimLogs, setLocalSimLogs] = useState([]);
  const [sendingWatch, setSendingWatch] = useState(false);

  // Referència al final del xat per baixar l'scroll automàticament
  const chatEndRef = useRef(null);

  const cargarDetalleGranja = async (farm, silencioso = false) => {
    setSelectedFarm(farm);
    selectedFarmRef.current = farm;
    if (!silencioso) {
      setFarmDetalle(null);
    }
    try {
      const res = await fetch(`${API_BASE}/api/farms/${farm.Granja}/detalle`);
      const data = await res.json();
      if (data.ok) setFarmDetalle(data);
    } catch (e) {
      console.error("Error detall granja:", e);
    }
  };

  const fetchAll = async () => {
    try {
      const [resPed, resRec, resFarms, resChat] = await Promise.allSettled([
        fetch(`${API_BASE}/api/pedidos`).then(r => r.json()),
        fetch(`${API_BASE}/api/recordatorios`).then(r => r.json()),
        fetch(`${API_BASE}/api/farms`).then(r => r.json()),
        fetch(`${API_BASE}/api/chat`).then(r => r.json()),
      ]);

      if (resPed.status === "fulfilled" && resPed.value.pedidos) {
        setPedidos(resPed.value.pedidos || []);
      }
      if (resRec.status === "fulfilled") {
        setRecordatorios(resRec.value.reminders || resRec.value.recordatorios || []);
      }
      if (resFarms.status === "fulfilled" && resFarms.value.ok) {
        const list = resFarms.value.farms || [];
        setFarms(list);
        if (!selectedFarmRef.current && list.length > 0) {
          cargarDetalleGranja(list[0]);
        } else if (selectedFarmRef.current) {
          cargarDetalleGranja(selectedFarmRef.current, true);
        }
      }
      if (resChat.status === "fulfilled" && resChat.value.ok) {
        setLiveClockLogs(resChat.value.messages || []);
      }
      setLastSync(new Date().toLocaleTimeString());
    } catch (e) {
      console.error("Error sincronitzant:", e);
    }
  };

  useEffect(() => {
    fetchAll();
    const interval = setInterval(fetchAll, 3000);
    return () => clearInterval(interval);
  }, []);

  // Comprova cada segon si algun recordatori acaba d'arribar a la seva hora
  useEffect(() => {
    const checkAlarms = setInterval(() => {
      const ara = new Date();
      recordatorios.forEach((r, idx) => {
        const rawFecha = r.scheduled_at || r.fecha || "";
        const fechaParsed = new Date(rawFecha.replace(" ", "T"));
        if (isNaN(fechaParsed.getTime())) return;

        const diffMs = ara.getTime() - fechaParsed.getTime();
        const idUnic = r.reminder_id || `${rawFecha}-${idx}`;

        if (diffMs >= 0 && diffMs < 60000 && !alertesMostradesRef.current.has(idUnic)) {
          alertesMostradesRef.current.add(idUnic);
          setAlertaActiva({
            text: r.text || r.texto || "Recordatori programat!",
            hora: fechaParsed.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
          });
        }
      });
    }, 1000);

    return () => clearInterval(checkAlarms);
  }, [recordatorios]);

  // Enviar missatge des del Simulador del Rellotge a /agent
  const sendWatchMessage = async (e) => {
    e.preventDefault();
    if (!watchInput.trim() || sendingWatch) return;
    const text = watchInput.trim();
    setWatchInput("");
    setLocalSimLogs(prev => [...prev, { from: "user", text }]);
    setSendingWatch(true);

    try {
      const res = await fetch(`${API_BASE}/agent`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          device_id: "web_simulator",
          selected_agent: "PedidoPienso",
          user_text: text,
          previous_state: watchState
        })
      });
      const data = await res.json();
      setLocalSimLogs(prev => [...prev, { from: "bot", text: data.reply || "Sense resposta" }]);
      setWatchState(data.delete_conversation ? null : data.agent_state);
      fetchAll();
    } catch (err) {
      setLocalSimLogs(prev => [...prev, { from: "bot", text: "Error connectant amb el servidor Flask." }]);
    } finally {
      setSendingWatch(false);
    }
  };

  // Combinem missatge inicial + conversa en directe del rellotge + missatges escrits al simulador
  const watchLogs = [
    { from: "bot", text: "Hola! Soc VallWatch. Parla al rellotge o escriu aquí per provar." },
    ...liveClockLogs,
    ...localSimLogs,
  ];

  // Baixa l'scroll del xat automàticament quan hi ha nous missatges o s'obre la pestanya
  useEffect(() => {
    if (tab === "simulador") {
      chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [watchLogs.length, tab]);

  // Càlcul de quilos totals
  const totalKilos = pedidos.reduce((acc, p) => {
    const lines = p.lines || p.Lineas || [];
    return acc + lines.reduce((sumL, l) => {
      if (l.LineasPienso) {
        return sumL + l.LineasPienso.reduce((s, lp) => s + Number(lp.Kilos || 0), 0);
      }
      return sumL + Number(l.kilos || 0);
    }, 0);
  }, 0);

  const pedidosFiltrados = pedidos.filter(p => {
    const q = search.toLowerCase();
    return JSON.stringify(p).toLowerCase().includes(q);
  });

  const lastLiveState = [...liveClockLogs].reverse().find(m => m.state)?.state;

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 flex flex-col">
      {/* AVÍS GEGANT EN VERMELL BRILLANT I AMB FLORETES */}
      {alertaActiva && (
        <div className="fixed inset-0 z-50 bg-rose-950/75 backdrop-blur-md flex items-center justify-center p-4">
          <div className="relative bg-gradient-to-b from-rose-950 via-slate-950 to-rose-950 border-2 border-rose-400 rounded-3xl max-w-lg w-full p-8 text-center shadow-[0_0_110px_rgba(244,63,94,0.65)] overflow-hidden">
            <div className="absolute top-0 inset-x-0 h-2 bg-gradient-to-r from-red-600 via-rose-400 to-red-600" />

            <Flower2 className="w-10 h-10 text-rose-400/50 absolute top-5 left-5 -rotate-12 pointer-events-none" />
            <Flower2 className="w-8 h-8 text-pink-300/40 absolute top-14 left-14 rotate-45 pointer-events-none" />
            <Flower2 className="w-10 h-10 text-rose-400/50 absolute top-5 right-5 rotate-12 pointer-events-none" />
            <Flower2 className="w-8 h-8 text-pink-300/40 absolute top-14 right-14 -rotate-45 pointer-events-none" />
            <Flower2 className="w-9 h-9 text-rose-400/35 absolute bottom-24 left-4 rotate-12 pointer-events-none" />
            <Flower2 className="w-9 h-9 text-rose-400/35 absolute bottom-24 right-4 -rotate-12 pointer-events-none" />

            <div className="relative w-24 h-24 mx-auto mb-6 flex items-center justify-center">
              <div className="absolute inset-0 rounded-full bg-rose-500/35 animate-ping" style={{ animationDuration: "2.2s" }} />
              <div className="relative w-20 h-20 bg-gradient-to-br from-rose-500 to-red-600 border-2 border-rose-200 rounded-full flex items-center justify-center shadow-[0_0_30px_rgba(244,63,94,0.8)]">
                <Bell className="w-10 h-10 text-white" />
              </div>
            </div>

            <div className="inline-flex items-center gap-2 bg-rose-500/25 border border-rose-400/60 text-rose-200 px-4 py-1.5 rounded-full text-xs font-bold uppercase tracking-widest shadow-sm">
              <Flower2 className="w-3.5 h-3.5 text-rose-300" />
              Avís del Rellotge · {alertaActiva.hora}
              <Flower2 className="w-3.5 h-3.5 text-rose-300" />
            </div>

            <div className="bg-rose-950/60 border border-rose-500/40 rounded-2xl p-6 my-6 shadow-inner">
              <h2 className="text-2xl sm:text-3xl font-extrabold text-white leading-snug drop-shadow">
                {alertaActiva.text}
              </h2>
            </div>

            <button
              onClick={() => setAlertaActiva(null)}
              className="w-full bg-gradient-to-r from-red-600 via-rose-500 to-red-600 hover:from-rose-500 hover:to-pink-500 text-white font-extrabold text-lg py-4 rounded-2xl shadow-[0_0_30px_rgba(244,63,94,0.5)] border border-rose-300/40 transition active:scale-[0.99] cursor-pointer"
            >
              Entès · Tancar avís
            </button>
          </div>
        </div>
      )}

      {/* NAVBAR SUPERIOR */}
      <header className="bg-slate-900 border-b border-slate-800 px-6 py-4 flex flex-wrap items-center justify-between gap-4 sticky top-0 z-10">
        <div className="flex items-center gap-3">
          <div className="bg-emerald-500/20 p-2 rounded-xl border border-emerald-500/30">
            <Wheat className="w-6 h-6 text-emerald-400" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-white flex items-center gap-2">
              VallWatch <span className="text-xs font-medium bg-emerald-500/20 text-emerald-300 px-2 py-0.5 rounded-full">LIVE</span>
            </h1>
            <p className="text-xs text-slate-400">Gestió intel·ligent per veu · Vall Companys</p>
          </div>
        </div>

        {/* NAVEGACIÓ PER PESTANYES */}
        <nav className="flex bg-slate-950 p-1 rounded-xl border border-slate-800">
          <button
            onClick={() => setTab("dashboard")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition ${
              tab === "dashboard" ? "bg-emerald-600 text-white shadow" : "text-slate-400 hover:text-white"
            }`}
          >
            <Layers className="w-4 h-4" /> Panell en Directe
          </button>
          <button
            onClick={() => setTab("granges")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition ${
              tab === "granges" ? "bg-emerald-600 text-white shadow" : "text-slate-400 hover:text-white"
            }`}
          >
            <Warehouse className="w-4 h-4" /> Granges i Sitges
          </button>
          <button
            onClick={() => setTab("simulador")}
            className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition ${
              tab === "simulador" ? "bg-emerald-600 text-white shadow" : "text-slate-400 hover:text-white"
            }`}
          >
            <Watch className="w-4 h-4" /> Simulador Rellotge
          </button>
        </nav>

        <div className="flex items-center gap-3">
          <span className="text-xs text-slate-500 hidden sm:inline">Sincronitzat: {lastSync || "..."}</span>
          <button
            onClick={fetchAll}
            className="p-2 bg-slate-800 hover:bg-slate-700 rounded-lg border border-slate-700 text-slate-300 transition"
            title="Actualitzar dades"
          >
            <RefreshCw className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* CONTINGUT PRINCIPAL */}
      <main className="flex-1 max-w-7xl w-full mx-auto p-6">

        {/* ================= VISTA 1: DASHBOARD GENERAL ================= */}
        {tab === "dashboard" && (
          <div className="space-y-6">
            {/* KPIs */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 flex items-center justify-between">
                <div>
                  <p className="text-sm text-slate-400">Comandes Registrades</p>
                  <p className="text-3xl font-bold text-white mt-1">{pedidos.length}</p>
                </div>
                <div className="bg-emerald-500/10 p-3 rounded-xl text-emerald-400">
                  <CheckCircle2 className="w-7 h-7" />
                </div>
              </div>
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 flex items-center justify-between">
                <div>
                  <p className="text-sm text-slate-400">Volum Total Demanat</p>
                  <p className="text-3xl font-bold text-sky-400 mt-1">{totalKilos.toLocaleString()} <span className="text-base font-normal text-slate-400">kg</span></p>
                </div>
                <div className="bg-sky-500/10 p-3 rounded-xl text-sky-400">
                  <Wheat className="w-7 h-7" />
                </div>
              </div>
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 flex items-center justify-between">
                <div>
                  <p className="text-sm text-slate-400">Recordatoris del Rellotge</p>
                  <p className="text-3xl font-bold text-amber-400 mt-1">{recordatorios.length}</p>
                </div>
                <div className="bg-amber-500/10 p-3 rounded-xl text-amber-400">
                  <Bell className="w-7 h-7" />
                </div>
              </div>
            </div>

            {/* GRID 2 COLUMNES */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              {/* COMANDES (2/3) */}
              <div className="lg:col-span-2 bg-slate-900 border border-slate-800 rounded-2xl p-6">
                <div className="flex flex-wrap items-center justify-between gap-3 mb-5">
                  <h2 className="text-lg font-semibold flex items-center gap-2">
                    <Wheat className="w-5 h-5 text-emerald-400" /> Històric de Comandes
                  </h2>
                  <div className="relative">
                    <Search className="w-4 h-4 text-slate-500 absolute left-3 top-2.5" />
                    <input
                      type="text"
                      placeholder="Filtrar per granja o pinso..."
                      value={search}
                      onChange={e => setSearch(e.target.value)}
                      className="bg-slate-950 border border-slate-800 rounded-lg pl-9 pr-3 py-1.5 text-sm text-slate-200 focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                </div>

                {pedidosFiltrados.length === 0 ? (
                  <div className="text-center py-12 border border-dashed border-slate-800 rounded-xl text-slate-500">
                    No hi ha comandes registrades. Parla al rellotge o prova el Simulador!
                  </div>
                ) : (
                  <div className="space-y-3">
                    {pedidosFiltrados.map((p, idx) => {
                      const lines = p.lines || p.Lineas || [];
                      return (
                        <div key={idx} className="bg-slate-950 border border-slate-800/90 hover:border-emerald-500/40 rounded-xl p-4 transition">
                          <div className="flex justify-between items-start">
                            <div>
                              <span className="text-xs font-mono bg-emerald-500/15 text-emerald-300 px-2 py-0.5 rounded">
                                COMANDA #{p.pedido_id || idx + 1}
                              </span>
                              <h3 className="text-base font-semibold text-white mt-1.5">
                                Granja {p.granja || p.Granja}
                                <span className="text-sm font-normal text-slate-400 ml-2">
                                  Lot: {p.lote_granja || p.LoteGranja || "-"}
                                </span>
                              </h3>
                            </div>
                            <span className="text-xs bg-slate-900 border border-slate-800 px-2.5 py-1 rounded-lg text-slate-300">
                              Entrega: <strong>{p.fecha_pedido || p.FechaPedido}</strong>
                            </span>
                          </div>

                          <div className="mt-3 flex flex-wrap gap-2">
                            {lines.map((l, i) =>
                              l.LineasPienso ? (
                                l.LineasPienso.map((lp, j) => (
                                  <span key={`${i}-${j}`} className="text-xs bg-slate-900 border border-slate-800 text-emerald-300 px-3 py-1 rounded-lg">
                                    <strong>{l.Pienso}</strong> · {Number(lp.Kilos).toLocaleString()} kg · Silo {lp.Silo}
                                  </span>
                                ))
                              ) : (
                                <span key={i} className="text-xs bg-slate-900 border border-slate-800 text-emerald-300 px-3 py-1 rounded-lg">
                                  <strong>{l.pienso}</strong> · {Number(l.kilos).toLocaleString()} kg · Silo {l.silo}
                                </span>
                              )
                            )}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>

              {/* RECORDATORIS (1/3) */}
              <div className="bg-slate-900 border border-slate-800 rounded-2xl p-6">
                <h2 className="text-lg font-semibold flex items-center gap-2 mb-5">
                  <Bell className="w-5 h-5 text-amber-400" /> Recordatoris
                </h2>
                {recordatorios.length === 0 ? (
                  <div className="text-center py-12 border border-dashed border-slate-800 rounded-xl text-slate-500 text-sm">
                    Cap recordatori pendent o endpoint <code>/api/recordatorios</code> pendent.
                  </div>
                ) : (
                  <div className="space-y-3">
                    {recordatorios.map((r, i) => {
                      const rawFecha = r.scheduled_at || r.fecha || "";
                      const fechaParsed = new Date(rawFecha.replace(" ", "T"));
                      const esAtrasada = !isNaN(fechaParsed.getTime()) && fechaParsed < new Date();
                      const horaStr = !isNaN(fechaParsed.getTime())
                        ? fechaParsed.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })
                        : rawFecha;
                      const dataStr = !isNaN(fechaParsed.getTime())
                        ? fechaParsed.toLocaleDateString()
                        : "";

                      return (
                        <div
                          key={i}
                          className={`rounded-xl p-4 border transition ${
                            esAtrasada
                              ? "bg-rose-950/20 border-rose-900/40 opacity-65"
                              : "bg-slate-950 border-slate-800"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2 mb-2">
                            <div className="flex items-baseline gap-2">
                              <span
                                className={`text-2xl font-bold tracking-tight flex items-center gap-1.5 ${
                                  esAtrasada ? "text-rose-300/80" : "text-amber-400"
                                }`}
                              >
                                <Clock className="w-5 h-5 shrink-0" />
                                {horaStr}
                              </span>
                              {dataStr && (
                                <span className="text-xs text-slate-400">{dataStr}</span>
                              )}
                            </div>

                            <span
                              className={`text-xs px-2.5 py-0.5 rounded-full font-medium shrink-0 ${
                                esAtrasada
                                  ? "bg-rose-500/20 text-rose-300 border border-rose-500/30"
                                  : "bg-amber-500/15 text-amber-300"
                              }`}
                            >
                              {esAtrasada ? "Endarrerida" : (r.status || "Programat")}
                            </span>
                          </div>

                          <p className={`text-sm font-medium ${esAtrasada ? "text-slate-300" : "text-white"}`}>
                            {r.text || r.texto}
                          </p>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* ================= VISTA 2: EXPLORADOR DE GRANGES ================= */}
        {tab === "granges" && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
            <div className="bg-slate-900 border border-slate-800 rounded-2xl p-5 max-h-[75vh] overflow-y-auto">
              <h2 className="text-base font-semibold mb-4 text-slate-200">Catàleg de Granges ({farms.length})</h2>
              <div className="space-y-2">
                {farms.map(f => (
                  <button
                    key={f.Granja}
                    onClick={() => cargarDetalleGranja(f)}
                    className={`w-full text-left p-3 rounded-xl border transition flex justify-between items-center ${
                      selectedFarm?.Granja === f.Granja
                        ? "bg-emerald-600/20 border-emerald-500 text-white"
                        : "bg-slate-950 border-slate-800 text-slate-300 hover:border-slate-700"
                    }`}
                  >
                    <div>
                      <p className="font-semibold text-sm">{f.Granja} · {f.Nombre}</p>
                      <p className="text-xs text-slate-400">{f.TipoGranja} · {f.Localidad || "Lleida"}</p>
                    </div>
                    <span className={`text-[10px] px-2 py-0.5 rounded-full ${
                      f.Vigente ? "bg-emerald-500/20 text-emerald-300" : "bg-rose-500/20 text-rose-300"
                    }`}>
                      {f.Vigente ? "Vigent" : "Inactiva"}
                    </span>
                  </button>
                ))}
              </div>
            </div>

            <div className="lg:col-span-2 bg-slate-900 border border-slate-800 rounded-2xl p-6">
              {!selectedFarm ? (
                <p className="text-slate-400">Selecciona una granja per veure les seves sitges i programa.</p>
              ) : !farmDetalle ? (
                <p className="text-slate-400">Carregant dades de {selectedFarm.Nombre}...</p>
              ) : (
                <div className="space-y-6">
                  <div className="border-b border-slate-800 pb-4 flex justify-between items-center">
                    <div>
                      <h2 className="text-xl font-bold">{selectedFarm.Nombre} ({selectedFarm.Granja})</h2>
                      <p className="text-sm text-slate-400">
                        Circuit: <strong className="text-emerald-400">{farmDetalle.program?.program_type || selectedFarm.TipoGranja}</strong> ·
                        Lots actius: <strong>{farmDetalle.lots?.filter(l => l.Estado).map(l => l.Lote).join(", ") || "Cap"}</strong>
                      </p>
                    </div>
                  </div>

                  <div>
                    <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-400 mb-3">Capacitat de Sitges</h3>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      {farmDetalle.silos?.map(s => (
                        <div key={s.Silo} className="bg-slate-950 border border-slate-800 rounded-xl p-4">
                          <div className="flex justify-between text-sm mb-2">
                            <span className="font-semibold text-white">Sitja {s.Silo}</span>
                            <span className="text-emerald-400 font-mono">{Number(s.Capacidad).toLocaleString()} kg màx.</span>
                          </div>
                          <div className="w-full bg-slate-800 h-2.5 rounded-full overflow-hidden">
                            <div className="bg-emerald-500 h-full w-full opacity-75"></div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-400 mb-3">Programa d'Alimentació</h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm text-left border-collapse">
                        <thead>
                          <tr className="border-b border-slate-800 text-slate-400">
                            {farmDetalle.program?.program_type === "ENGORDE" ? (
                              <>
                                <th className="py-2">Etapa</th>
                                <th className="py-2">Pinso</th>
                                <th className="py-2">Prevista</th>
                                <th className="py-2">Real</th>
                                <th className="py-2">Pendent</th>
                              </>
                            ) : (
                              <>
                                <th className="py-2">Sitja</th>
                                <th className="py-2">Pinso Permès</th>
                              </>
                            )}
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-800/60">
                          {farmDetalle.program?.rows?.map((r, i) => (
                            <tr key={i}>
                              {farmDetalle.program?.program_type === "ENGORDE" ? (
                                <>
                                  <td className="py-2.5 font-semibold">Etapa {r.Etapa}</td>
                                  <td className="py-2.5 font-mono text-emerald-300">{r.Pienso}</td>
                                  <td className="py-2.5">{Number(r.Prevista).toLocaleString()} kg</td>
                                  <td className="py-2.5">{Number(r.Real).toLocaleString()} kg</td>
                                  <td className="py-2.5 text-sky-400 font-semibold">
                                    {Math.max(0, Number(r.Prevista) - Number(r.Real)).toLocaleString()} kg
                                  </td>
                                </>
                              ) : (
                                <>
                                  <td className="py-2.5 font-semibold">Sitja {r.Silo}</td>
                                  <td className="py-2.5 font-mono text-emerald-300">{r.Pienso}</td>
                                </>
                              )}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* ================= VISTA 3: SIMULADOR DEL RELLOTGE ================= */}
        {tab === "simulador" && (
          <div className="max-w-md mx-auto">
            <div className="bg-slate-900 border-4 border-slate-800 rounded-[2.5rem] p-6 shadow-2xl">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3 mb-4">
                <span className="text-xs font-mono text-emerald-400 flex items-center gap-1.5">
                  <span className="w-2 h-2 rounded-full bg-emerald-400 animate-ping"></span> VALLWATCH OS
                </span>
                <span className="text-xs text-slate-500">
                  Estat: {watchState?.ModelParms?.Estado || lastLiveState || "PP_WAITING"}
                </span>
              </div>

              {/* PANTALLA DE XAT (Sincronitzada amb el rellotge real + xat web) */}
              <div className="h-80 overflow-y-auto overflow-x-auto space-y-3 pr-2 pb-2 mb-4">
                {watchLogs.map((m, idx) => (
                  <div key={idx} className={`flex ${m.from === "user" ? "justify-end" : "justify-start"}`}>
                    <div className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm break-words ${
                      m.from === "user"
                        ? "bg-emerald-600 text-white rounded-br-none"
                        : "bg-slate-800 text-slate-200 rounded-bl-none"
                    }`}>
                      {m.time && (
                        <span className="block text-[10px] opacity-65 mb-0.5">
                          {m.from === "user" ? "Rellotge" : m.agent || "Agent"} · {m.time}
                        </span>
                      )}
                      {m.text}
                    </div>
                  </div>
                ))}
                <div ref={chatEndRef} />
              </div>

              {/* INPUT DE VEU SIMULAT */}
              <form onSubmit={sendWatchMessage} className="flex gap-2">
                <input
                  type="text"
                  placeholder="Escriu el que diries al rellotge..."
                  value={watchInput}
                  onChange={e => setWatchInput(e.target.value)}
                  className="flex-1 bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-sm text-white focus:outline-none focus:border-emerald-500"
                />
                <button
                  type="submit"
                  disabled={sendingWatch}
                  className="bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white p-2.5 rounded-xl transition"
                >
                  <Send className="w-4 h-4" />
                </button>
              </form>
            </div>
            <p className="text-center text-xs text-slate-500 mt-4 flex items-center justify-center gap-1">
              <AlertCircle className="w-3.5 h-3.5" /> Sincronitzat en directe amb el rellotge físic i l'endpoint <code>/agent</code>.
            </p>
          </div>
        )}

      </main>
    </div>
  );
}