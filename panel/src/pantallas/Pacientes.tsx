import { useEffect, useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Ban, BellOff, ChevronLeft, ChevronRight, Clock, Mail, Phone, RotateCcw, Search, UserPlus, UserX, X } from "lucide-react";
import { api, ApiError } from "@/api/cliente";
import { CADA_MINUTO, useAccion, useAgenda, useProfesionales } from "@/api/consultas";
import type {
  ColorSemaforo,
  EstadoDirectorioFiltro,
  FichaCompleta,
  FiltrosDirectorio,
  Identificacion,
  MotivoNoContactar,
  OrdenDirectorio,
  PacienteDirectorio,
  ResumenDirectorio,
  SegmentoFiltro,
  Segmentos,
  SubtipoBaja,
  TratamientoFicha,
  VistaDirectorio,
} from "@/api/tipos";
import { pesos } from "@/lib/dinero";
import { COLORES_SEMAFORO, ESTADOS, MOTIVOS_NO_CONTACTAR, SEMAFOROS } from "@/lib/estados";
import { fechaDe, fechaHora, fechaLarga, formatearFaltante, horaDe, sumarDias } from "@/lib/tiempo";
import { cn } from "@/lib/utils";
import { useSesion } from "@/sesion/Sesion";
import {
  BarraProgreso,
  Boton,
  Casilla,
  Confirmar,
  Entrada,
  EtiquetaEstado,
  EtiquetaEstadoOperativo,
  EtiquetaSegmento,
  Prospecto,
  Seleccion,
  Semaforo,
  Tarjeta,
} from "@/ui/controles";
import { Aviso, Consulta, ErrorVista, Vacio } from "@/ui/vistas";
import { NuevoPacienteHoja } from "./pacientes/NuevoPacienteHoja";
import { AccionesLlamadaSeguimiento, StepperSeguimiento, TratamientosPaciente } from "./pacientes/TratamientosPaciente";

const SEGMENTOS_CHIPS: { valor: SegmentoFiltro; texto: string; campoResumen: keyof ResumenDirectorio }[] = [
  { valor: "todos", texto: "Todos", campoResumen: "todos" },
  { valor: "alto_valor", texto: "Alto valor", campoResumen: "alto_valor" },
  { valor: "internacional", texto: "Internacional", campoResumen: "internacionales" },
  { valor: "deportista", texto: "Deportista", campoResumen: "deportistas" },
  { valor: "regular", texto: "Regular", campoResumen: "regulares" },
];

const SUBTIPOS_BAJA_CHIPS: { valor: SubtipoBaja; texto: string; campoResumen: keyof ResumenDirectorio }[] = [
  { valor: "todos", texto: "Todos", campoResumen: "total_bajas" },
  { valor: "sistema", texto: "Baja del sistema", campoResumen: "bajas_sistema" },
  { valor: "mensajes", texto: "Sin mensajes automáticos", campoResumen: "dados_de_baja" },
];

const ORDEN_OPCIONES: { valor: OrdenDirectorio; texto: string }[] = [
  { valor: "prioridad", texto: "Prioridad clínica" },
  { valor: "nombre", texto: "Nombre (A–Z)" },
  { valor: "dias_sin_cita", texto: "Días sin cita" },
  { valor: "proxima_cita", texto: "Próxima cita" },
];

const POR_PAGINA_OPCIONES = [15, 25, 50] as const;

export function Pacientes() {
  const nav = useNavigate();
  const profs = useProfesionales();
  // Privacidad estricta: búsqueda y filtros viven solo en memoria React (nunca en URL ni localStorage).
  const [vista, setVista] = useState<VistaDirectorio>("activos");
  const [texto, setTexto] = useState("");
  const [qDebounced, setQDebounced] = useState("");
  const [segmento, setSegmento] = useState<SegmentoFiltro>("todos");
  const [estado, setEstado] = useState<EstadoDirectorioFiltro>("todos");
  const [profesionalId, setProfesionalId] = useState<number | undefined>(undefined);
  const [orden, setOrden] = useState<OrdenDirectorio>("prioridad");
  const [color, setColor] = useState<ColorSemaforo | undefined>(undefined);
  const [subtipoBaja, setSubtipoBaja] = useState<SubtipoBaja>("todos");
  const [pagina, setPagina] = useState(1);
  const [porPagina, setPorPagina] = useState<number>(15);
  const [hojaNuevo, setHojaNuevo] = useState(false);

  useEffect(() => {
    const limpio = texto.trim();
    if (limpio === qDebounced) return;
    const t = setTimeout(() => {
      setQDebounced(limpio);
      setPagina(1);
    }, 250);
    return () => clearTimeout(t);
  }, [texto, qDebounced]);

  const filtros: FiltrosDirectorio = vista === "activos"
    ? {
        vista: "activos",
        q: qDebounced || undefined,
        segmento,
        estado,
        profesional_id: profesionalId,
        semaforo: color,
        orden,
        pagina,
        por_pagina: porPagina,
      }
    : {
        vista: "bajas",
        subtipo_baja: subtipoBaja,
        q: qDebounced || undefined,
        pagina,
        por_pagina: porPagina,
      };

  const dir = useQuery({
    queryKey: ["pacientes", "directorio", filtros],
    queryFn: () => api.pacientes.directorio(filtros),
    placeholderData: keepPreviousData,
    refetchInterval: CADA_MINUTO,
  });

  const mReactivar = useAccion((id: number) => api.pacientes.reactivar(id), { ok: "Paciente reactivado" });

  const hayFiltros = vista === "activos"
    ? Boolean(qDebounced || segmento !== "todos" || estado !== "todos" || color !== undefined || profesionalId !== undefined || orden !== "prioridad")
    : Boolean(qDebounced || subtipoBaja !== "todos");

  const limpiarFiltros = () => {
    setTexto("");
    setQDebounced("");
    if (vista === "activos") {
      setSegmento("todos");
      setEstado("todos");
      setColor(undefined);
      setProfesionalId(undefined);
      setOrden("prioridad");
    } else {
      setSubtipoBaja("todos");
    }
    setPagina(1);
  };

  const cambiarVista = (nuevaVista: VistaDirectorio) => {
    if (nuevaVista === vista) return;
    setVista(nuevaVista);
    setPagina(1);
  };

  const buscarAhora = (e: FormEvent) => {
    e.preventDefault();
    setQDebounced(texto.trim());
    setPagina(1);
  };

  const datos = dir.data;
  const resumen = datos?.resumen;
  const inicio = datos && datos.total > 0 ? (datos.pagina - 1) * datos.por_pagina + 1 : 0;
  const fin = datos ? Math.min(datos.pagina * datos.por_pagina, datos.total) : 0;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Pacientes</h1>
          <p className="text-sm text-tinta-suave">Directorio clínico con segmento, avance de tratamiento y siguiente etapa.</p>
        </div>
        <Boton onClick={() => setHojaNuevo(true)}>
          <UserPlus className="size-4" aria-hidden />Nuevo paciente
        </Boton>
      </div>

      {/* Subsecciones principales: Activos / Dados de baja */}
      <div role="tablist" aria-label="Secciones de pacientes" className="flex flex-wrap gap-1.5 border-b border-linea pb-3">
        {(
          [
            { id: "activos", texto: "Activos", total: resumen?.todos },
            { id: "bajas", texto: "Dados de baja", total: resumen?.total_bajas },
          ] as const
        ).map((tab) => {
          const activa = vista === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activa}
              onClick={() => cambiarVista(tab.id)}
              className={cn(
                "inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full border px-4 py-1.5 text-sm font-medium transition-colors md:min-h-10",
                activa ? "border-marca bg-marca text-white" : "border-linea bg-papel text-tinta hover:bg-zinc-50",
              )}
            >
              <span>{tab.texto}</span>
              {tab.total !== undefined && (
                <span className={cn("rounded-full px-1.5 py-0.5 text-xs font-semibold tabular-nums", activa ? "bg-white/20 text-white" : "bg-zinc-100 text-tinta")}>
                  {tab.total}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div role="tabpanel" aria-label={vista === "activos" ? "Activos" : "Dados de baja"} className="space-y-5">
        {/* Barra de búsqueda instantánea y filtros */}
        <Tarjeta className="space-y-4 p-4">
          <form role="search" onSubmit={buscarAhora} className="flex flex-wrap items-end gap-2">
            <div className="min-w-[16rem] flex-1">
              <label htmlFor="buscar-pacientes-directorio" className="mb-1 block text-xs font-medium uppercase tracking-wider text-tinta-suave">
                Buscar por nombre, documento o celular
              </label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-zinc-500" aria-hidden />
                <input
                  id="buscar-pacientes-directorio"
                  type="search"
                  value={texto}
                  onChange={(e) => setTexto(e.target.value)}
                  placeholder="Ej. Camila, 10203040 o 3001112233"
                  className="min-h-11 w-full rounded-[var(--radius-control)] border border-zinc-300 bg-papel py-2 pl-9 pr-9 text-sm text-tinta placeholder:text-zinc-500 transition-colors focus:border-marca md:min-h-10"
                />
                {texto && (
                  <button
                    type="button"
                    aria-label="Borrar búsqueda"
                    onClick={() => { setTexto(""); setQDebounced(""); setPagina(1); }}
                    className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-zinc-500 hover:bg-zinc-100 hover:text-tinta"
                  >
                    <X className="size-4" aria-hidden />
                  </button>
                )}
              </div>
            </div>
            <button type="submit" className="sr-only">Buscar</button>
            {hayFiltros && datos && datos.items.length > 0 && (
              <Boton variante="secundario" className="min-h-11 md:min-h-10" onClick={limpiarFiltros}>Limpiar filtros</Boton>
            )}
          </form>

          {vista === "activos" ? (
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-linea pt-3">
              <div role="group" aria-label="Filtrar por segmento" className="flex flex-wrap items-center gap-1.5">
                {SEGMENTOS_CHIPS.map((c) => {
                  const activo = segmento === c.valor;
                  const conteo = resumen?.[c.campoResumen];
                  return (
                    <button
                      key={c.valor}
                      type="button"
                      aria-pressed={activo}
                      onClick={() => { setSegmento(c.valor); setPagina(1); }}
                      className={cn(
                        "inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors md:min-h-9",
                        activo ? "border-marca bg-marca text-white" : "border-linea bg-papel text-tinta hover:bg-zinc-50",
                      )}
                    >
                      <span>{c.texto}</span>
                      {conteo !== undefined && (
                        <span className={cn("rounded-full px-1.5 py-0.5 text-[11px] font-semibold tabular-nums", activo ? "bg-white/20 text-white" : "bg-zinc-100 text-tinta")}>
                          {conteo}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <label className="sr-only" htmlFor="filtro-estado-dir">Estado operativo</label>
                <select
                  id="filtro-estado-dir"
                  aria-label="Estado operativo"
                  value={estado}
                  onChange={(e) => { setEstado(e.target.value as EstadoDirectorioFiltro); setPagina(1); }}
                  className="min-h-11 rounded-[var(--radius-control)] border border-zinc-300 bg-papel px-2.5 py-1.5 text-xs font-medium text-tinta tabular-nums focus:border-marca md:min-h-9"
                >
                  <option value="todos">Todos los estados</option>
                  <option value="con_cita_proxima">
                    Con cita próxima{resumen ? ` (${resumen.con_cita_proxima})` : ""}
                  </option>
                  <option value="en_seguimiento">
                    En seguimiento{resumen ? ` (${resumen.en_seguimiento})` : ""}
                  </option>
                  <option value="en_riesgo">
                    En riesgo{resumen ? ` (${resumen.en_riesgo})` : ""}
                  </option>
                  <option value="tratamiento_activo">Tratamiento activo</option>
                  <option value="finalizado">Finalizado</option>
                  <option value="sin_tratamiento">Sin tratamiento</option>
                </select>

                <label className="sr-only" htmlFor="filtro-semaforo-dir">Semáforo</label>
                <select
                  id="filtro-semaforo-dir"
                  aria-label="Semáforo"
                  value={color ?? ""}
                  onChange={(e) => { setColor((e.target.value || undefined) as ColorSemaforo | undefined); setPagina(1); }}
                  className="min-h-11 rounded-[var(--radius-control)] border border-zinc-300 bg-papel px-2.5 py-1.5 text-xs font-medium text-tinta focus:border-marca md:min-h-9"
                >
                  <option value="">Todos los colores</option>
                  {COLORES_SEMAFORO.map((c) => <option key={c} value={c}>{SEMAFOROS[c].texto}</option>)}
                </select>

                <label className="sr-only" htmlFor="filtro-especialista-dir">Especialista</label>
                <select
                  id="filtro-especialista-dir"
                  aria-label="Especialista"
                  value={profesionalId ?? ""}
                  onChange={(e) => { setProfesionalId(e.target.value ? Number(e.target.value) : undefined); setPagina(1); }}
                  className="min-h-11 rounded-[var(--radius-control)] border border-zinc-300 bg-papel px-2.5 py-1.5 text-xs font-medium text-tinta focus:border-marca md:min-h-9"
                >
                  <option value="">Todos los especialistas</option>
                  {profs.data?.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
                </select>

                <label className="sr-only" htmlFor="filtro-orden-dir">Ordenar por</label>
                <select
                  id="filtro-orden-dir"
                  aria-label="Ordenar por"
                  value={orden}
                  onChange={(e) => { setOrden(e.target.value as OrdenDirectorio); setPagina(1); }}
                  className="min-h-11 rounded-[var(--radius-control)] border border-zinc-300 bg-papel px-2.5 py-1.5 text-xs font-medium text-tinta focus:border-marca md:min-h-9"
                >
                  {ORDEN_OPCIONES.map((o) => <option key={o.valor} value={o.valor}>{o.texto}</option>)}
                </select>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-1.5 border-t border-linea pt-3" role="group" aria-label="Filtrar por tipo de baja">
              {SUBTIPOS_BAJA_CHIPS.map((c) => {
                const activo = subtipoBaja === c.valor;
                const conteo = resumen?.[c.campoResumen];
                return (
                  <button
                    key={c.valor}
                    type="button"
                    aria-pressed={activo}
                    onClick={() => { setSubtipoBaja(c.valor); setPagina(1); }}
                    className={cn(
                      "inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium transition-colors md:min-h-9",
                      activo ? "border-marca bg-marca text-white" : "border-linea bg-papel text-tinta hover:bg-zinc-50",
                    )}
                  >
                    <span>{c.texto}</span>
                    {conteo !== undefined && (
                      <span className={cn("rounded-full px-1.5 py-0.5 text-[11px] font-semibold tabular-nums", activo ? "bg-white/20 text-white" : "bg-zinc-100 text-tinta")}>
                        {conteo}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </Tarjeta>

        {/* En Activos: Citas de hoy y mañana justo encima de la lista principal */}
        {vista === "activos" && <CitasProximas />}

        {dir.isPending ? (
          <EsqueletoDirectorio />
        ) : dir.error ? (
          <Tarjeta><ErrorVista error={dir.error} reintentar={() => void dir.refetch()} /></Tarjeta>
        ) : !datos || datos.items.length === 0 ? (
          <Tarjeta>
            <Vacio titulo="No encontramos pacientes">
              {hayFiltros
                ? "Prueba ajustando los filtros o borrando el texto de búsqueda."
                : vista === "bajas"
                  ? "No hay pacientes dados de baja del sistema ni sin mensajes automáticos."
                  : "Aún no hay pacientes activos registrados en este negocio."}
            </Vacio>
            {hayFiltros && (
              <div className="flex justify-center pb-8">
                <Boton variante="secundario" onClick={limpiarFiltros}>Limpiar filtros</Boton>
              </div>
            )}
          </Tarjeta>
        ) : (
          <Tarjeta className={cn("overflow-hidden transition-opacity", dir.isFetching && "opacity-75")}>
            {vista === "activos" ? (
              <>
                <div className="hidden overflow-x-auto md:block">
                  <table aria-label="Directorio de pacientes" className="w-full border-collapse text-left text-sm">
                    <thead>
                      <tr className="border-b border-linea bg-fondo/60 text-xs font-medium uppercase tracking-wider text-tinta-suave">
                        <th scope="col" className="px-4 py-3">Paciente</th>
                        <th scope="col" className="px-4 py-3">Segmento</th>
                        <th scope="col" className="px-4 py-3">Tratamiento y progreso</th>
                        <th scope="col" className="px-4 py-3">Estado y siguiente etapa</th>
                        <th scope="col" className="px-4 py-3 text-right">Acciones</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-linea">
                      {datos.items.map((p) => <FilaDirectorio key={p.id} p={p} />)}
                    </tbody>
                  </table>
                </div>

                <ul aria-label="Lista de pacientes" className="divide-y divide-linea md:hidden">
                  {datos.items.map((p) => <ItemMovilDirectorio key={p.id} p={p} />)}
                </ul>
              </>
            ) : (
              <>
                <div className="hidden overflow-x-auto md:block">
                  <table aria-label="Pacientes dados de baja" className="w-full border-collapse text-left text-sm">
                    <thead>
                      <tr className="border-b border-linea bg-fondo/60 text-xs font-medium uppercase tracking-wider text-tinta-suave">
                        <th scope="col" className="px-4 py-3">Paciente</th>
                        <th scope="col" className="px-4 py-3">Segmento</th>
                        <th scope="col" className="px-4 py-3">Tipo de baja</th>
                        <th scope="col" className="px-4 py-3 text-right">Acciones</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-linea">
                      {datos.items.map((p) => (
                        <FilaBaja
                          key={p.id}
                          p={p}
                          reactivando={mReactivar.isPending}
                          alReactivar={(id) => mReactivar.mutate(id)}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>

                <ul aria-label="Lista de pacientes dados de baja" className="divide-y divide-linea md:hidden">
                  {datos.items.map((p) => (
                    <ItemMovilBaja
                      key={p.id}
                      p={p}
                      reactivando={mReactivar.isPending}
                      alReactivar={(id) => mReactivar.mutate(id)}
                    />
                  ))}
                </ul>
              </>
            )}

            {/* Paginación accesible */}
            <nav
              aria-label="Paginación de pacientes"
              className="flex flex-wrap items-center justify-between gap-3 border-t border-linea bg-fondo/40 px-4 py-3 text-xs text-tinta-suave"
            >
              <p className="tabular-nums">
                Mostrando <strong className="font-medium text-tinta">{inicio}–{fin}</strong> de <strong className="font-medium text-tinta">{datos.total}</strong> pacientes
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <label className="flex items-center gap-1.5">
                  <span>Por página</span>
                  <select
                    aria-label="Pacientes por página"
                    value={porPagina}
                    onChange={(e) => { setPorPagina(Number(e.target.value)); setPagina(1); }}
                    className="min-h-11 rounded-[var(--radius-control)] border border-zinc-300 bg-papel px-2 py-1 text-xs font-medium text-tinta tabular-nums md:min-h-9"
                  >
                    {POR_PAGINA_OPCIONES.map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </label>
                <div className="flex items-center gap-1.5">
                  <Boton
                    variante="secundario"
                    pequeno
                    className="min-h-11 md:min-h-9"
                    disabled={datos.pagina <= 1}
                    onClick={() => setPagina(Math.max(1, datos.pagina - 1))}
                  >
                    <ChevronLeft className="size-4" aria-hidden />Anterior
                  </Boton>
                  <span className="px-2 font-medium text-tinta tabular-nums">
                    {datos.pagina} / {datos.total_paginas}
                  </span>
                  <Boton
                    variante="secundario"
                    pequeno
                    className="min-h-11 md:min-h-9"
                    disabled={datos.pagina >= datos.total_paginas}
                    onClick={() => setPagina(Math.min(datos.total_paginas, datos.pagina + 1))}
                  >
                    Siguiente<ChevronRight className="size-4" aria-hidden />
                  </Boton>
                </div>
              </div>
            </nav>
          </Tarjeta>
        )}
      </div>

      <NuevoPacienteHoja
        abierta={hojaNuevo}
        alCerrar={() => setHojaNuevo(false)}
        alCrear={(id) => nav(`/pacientes/${id}`)}
      />
    </div>
  );
}

function EsqueletoDirectorio() {
  return (
    <Tarjeta role="status" aria-busy="true" className="divide-y divide-linea">
      <span className="sr-only">Cargando pacientes…</span>
      {Array.from({ length: 5 }).map((_, i) => (
        <div key={i} className="grid gap-3 px-4 py-3.5 md:grid-cols-[1.4fr_0.8fr_1.2fr_1.2fr_auto] md:items-center">
          <div className="space-y-1.5">
            <div className="h-4 w-40 animate-pulse rounded bg-zinc-200" />
            <div className="h-3 w-32 animate-pulse rounded bg-zinc-100" />
          </div>
          <div className="h-5 w-24 animate-pulse rounded-full bg-zinc-200" />
          <div className="space-y-1.5">
            <div className="h-3.5 w-36 animate-pulse rounded bg-zinc-200" />
            <div className="h-1.5 w-full animate-pulse rounded-full bg-zinc-100" />
          </div>
          <div className="space-y-1.5">
            <div className="h-5 w-24 animate-pulse rounded-full bg-zinc-200" />
            <div className="h-3 w-28 animate-pulse rounded bg-zinc-100" />
          </div>
          <div className="h-8 w-20 animate-pulse rounded bg-zinc-100" />
        </div>
      ))}
    </Tarjeta>
  );
}

/** Prospecto, semáforo (R5) o «No contactar» (R6) del paciente en el directorio. */
function ChipsEstado({ p }: { p: PacienteDirectorio }) {
  if (p.etapa !== "prospecto" && !p.semaforo && !p.no_contactar) return null;
  return (
    <div className="flex flex-wrap gap-1">
      <Prospecto etapa={p.etapa} />
      <Semaforo semaforo={p.etapa === "prospecto" ? null : p.semaforo} noContactar={p.no_contactar} />
    </div>
  );
}

function FilaDirectorio({ p }: { p: PacienteDirectorio }) {
  const nombreCompleto = `${p.nombres} ${p.apellidos}`.trim();
  const faltante = p.siguiente_etapa
    ? formatearFaltante(p.siguiente_etapa.faltan_horas, p.siguiente_etapa.faltan_dias, p.siguiente_etapa.atrasado_dias)
    : null;
  return (
    <tr className="align-top transition-colors hover:bg-zinc-50/70">
      <td className="px-4 py-3">
        <div className="space-y-0.5">
          <Link
            to={`/pacientes/${p.id}`}
            className="font-medium text-tinta underline decoration-zinc-300 underline-offset-2 hover:decoration-tinta"
          >
            {nombreCompleto}
          </Link>
          <ChipsEstado p={p} />
          <p className="text-xs text-tinta-suave tabular-nums">
            Doc. {p.documento ?? "—"} · {p.celular ?? (p.responsable ? `Gestiona: ${p.responsable.nombre}` : "Sin celular")}
          </p>
          {!p.acepta_mensajes && (
            <p className="inline-flex items-center gap-1 text-xs font-medium text-amber-900">
              <BellOff className="size-3" aria-hidden />Sin mensajes automáticos
            </p>
          )}
        </div>
      </td>
      <td className="px-4 py-3">
        <EtiquetaSegmento internacional={p.internacional} deportista={p.deportista} mostrarRegular />
      </td>
      <td className="min-w-48 px-4 py-3">
        {p.tratamiento ? (
          <div className="space-y-1.5">
            <div>
              <p className="font-medium text-tinta">{p.tratamiento.nombre}</p>
              <p className="text-xs text-tinta-suave">{p.tratamiento.profesional}</p>
            </div>
            <BarraProgreso
              compacto
              atendidas={p.tratamiento.sesiones_atendidas}
              previstas={p.tratamiento.sesiones_previstas}
              porcentaje={p.tratamiento.porcentaje}
              etiqueta={`Progreso de ${p.tratamiento.nombre}`}
            />
          </div>
        ) : (
          <span className="text-xs text-tinta-suave">Sin plan activo</span>
        )}
      </td>
      <td className="min-w-44 px-4 py-3">
        <div className="space-y-1">
          <EtiquetaEstadoOperativo estado={p.estado_operativo} />
          {p.siguiente_etapa && (
            <p className="text-xs text-tinta-suave tabular-nums">
              <span className="font-medium text-tinta">{p.siguiente_etapa.etiqueta}</span>
              {faltante && <span className="ml-1.5">{faltante}</span>}
            </p>
          )}
          {p.cambios_fecha > 0 && (
            <p className="text-xs text-tinta-suave tabular-nums">
              {p.cambios_fecha === 1 ? "1 cambio de fecha" : `${p.cambios_fecha} cambios de fecha`}
            </p>
          )}
        </div>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-right">
        {/* A un prospecto no se le agenda desde aquí: primero se pasa a paciente en su ficha. */}
        {p.etapa === "paciente" && (
          <Link
            to={`/agendar?paciente=${p.id}`}
            className="inline-flex min-h-9 items-center rounded-[var(--radius-control)] bg-marca px-3 py-1.5 text-xs font-medium text-white hover:bg-marca-suave"
          >
            Agendar
          </Link>
        )}
      </td>
    </tr>
  );
}

function ItemMovilDirectorio({ p }: { p: PacienteDirectorio }) {
  const nombreCompleto = `${p.nombres} ${p.apellidos}`.trim();
  const faltante = p.siguiente_etapa
    ? formatearFaltante(p.siguiente_etapa.faltan_horas, p.siguiente_etapa.faltan_dias, p.siguiente_etapa.atrasado_dias)
    : null;
  return (
    <li className="space-y-3 p-4 text-sm">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="space-y-0.5">
          <Link
            to={`/pacientes/${p.id}`}
            className="font-semibold text-tinta underline decoration-zinc-300 underline-offset-2 hover:decoration-tinta"
          >
            {nombreCompleto}
          </Link>
          <ChipsEstado p={p} />
          <p className="text-xs text-tinta-suave tabular-nums">
            Doc. {p.documento ?? "—"} · {p.celular ?? (p.responsable ? `Gestiona: ${p.responsable.nombre}` : "Sin celular")}
          </p>
        </div>
        <EtiquetaEstadoOperativo estado={p.estado_operativo} />
      </div>

      <EtiquetaSegmento internacional={p.internacional} deportista={p.deportista} mostrarRegular />

      {p.tratamiento && (
        <div className="space-y-1">
          <p className="text-xs font-medium text-tinta">{p.tratamiento.nombre} <span className="font-normal text-tinta-suave">· {p.tratamiento.profesional}</span></p>
          <BarraProgreso
            compacto
            atendidas={p.tratamiento.sesiones_atendidas}
            previstas={p.tratamiento.sesiones_previstas}
            porcentaje={p.tratamiento.porcentaje}
          />
        </div>
      )}

      {p.siguiente_etapa && (
        <p className="text-xs text-tinta-suave tabular-nums">
          <span className="font-medium text-tinta">{p.siguiente_etapa.etiqueta}</span>
          {faltante && <span className="ml-1.5">{faltante}</span>}
        </p>
      )}

      {p.etapa === "paciente" && (
        <div className="pt-1">
          <Link
            to={`/agendar?paciente=${p.id}`}
            className="inline-flex min-h-11 w-full items-center justify-center rounded-[var(--radius-control)] bg-marca px-3 py-2 text-xs font-medium text-white hover:bg-marca-suave"
          >
            Agendar
          </Link>
        </div>
      )}
    </li>
  );
}

function EtiquetasTipoBaja({ p }: { p: PacienteDirectorio }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {!p.activo && (
        <span className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs font-medium text-rose-950">
          <UserX className="size-3 shrink-0" aria-hidden />
          Dado de baja del sistema
        </span>
      )}
      {!p.activo && p.baja_sistema_en && (
        <span className="text-xs text-tinta-suave tabular-nums">
          {fechaHora(p.baja_sistema_en)}
        </span>
      )}
      {!p.acepta_mensajes && (
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-950">
          <BellOff className="size-3 shrink-0" aria-hidden />
          Sin mensajes automáticos
        </span>
      )}
    </div>
  );
}

function FilaBaja({ p, reactivando, alReactivar }: {
  p: PacienteDirectorio;
  reactivando: boolean;
  alReactivar: (id: number) => void;
}) {
  const nombreCompleto = `${p.nombres} ${p.apellidos}`.trim();
  return (
    <tr className="align-top transition-colors hover:bg-zinc-50/70">
      <td className="px-4 py-3">
        <div className="space-y-0.5">
          <Link
            to={`/pacientes/${p.id}`}
            className="font-medium text-tinta underline decoration-zinc-300 underline-offset-2 hover:decoration-tinta"
          >
            {nombreCompleto}
          </Link>
          <p className="text-xs text-tinta-suave tabular-nums">
            Doc. {p.documento ?? "—"} · {p.celular ?? (p.responsable ? `Gestiona: ${p.responsable.nombre}` : "Sin celular")}
          </p>
        </div>
      </td>
      <td className="px-4 py-3">
        <EtiquetaSegmento internacional={p.internacional} deportista={p.deportista} mostrarRegular />
      </td>
      <td className="px-4 py-3">
        <EtiquetasTipoBaja p={p} />
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-right">
        {!p.activo ? (
          <Confirmar
            etiqueta="Reactivar"
            variante="primario"
            pequeno
            icono={<RotateCcw className="size-3.5" aria-hidden />}
            si="Sí, reactivar"
            deshabilitado={reactivando}
            pregunta={<><b>{nombreCompleto}</b> volverá al listado de pacientes activos, reasignaciones y seguimientos automáticos.</>}
            alConfirmar={() => alReactivar(p.id)}
          />
        ) : p.etapa === "paciente" && (
          <Link
            to={`/agendar?paciente=${p.id}`}
            className="inline-flex min-h-9 items-center rounded-[var(--radius-control)] bg-marca px-3 py-1.5 text-xs font-medium text-white hover:bg-marca-suave"
          >
            Agendar
          </Link>
        )}
      </td>
    </tr>
  );
}

function ItemMovilBaja({ p, reactivando, alReactivar }: {
  p: PacienteDirectorio;
  reactivando: boolean;
  alReactivar: (id: number) => void;
}) {
  const nombreCompleto = `${p.nombres} ${p.apellidos}`.trim();
  return (
    <li className="space-y-3 p-4 text-sm">
      <div className="space-y-0.5">
        <Link
          to={`/pacientes/${p.id}`}
          className="font-semibold text-tinta underline decoration-zinc-300 underline-offset-2 hover:decoration-tinta"
        >
          {nombreCompleto}
        </Link>
        <p className="text-xs text-tinta-suave tabular-nums">
          Doc. {p.documento ?? "—"} · {p.celular ?? (p.responsable ? `Gestiona: ${p.responsable.nombre}` : "Sin celular")}
        </p>
      </div>
      <EtiquetaSegmento internacional={p.internacional} deportista={p.deportista} mostrarRegular />
      <EtiquetasTipoBaja p={p} />
      <div className="pt-1">
        {!p.activo ? (
          <Confirmar
            etiqueta="Reactivar"
            variante="primario"
            icono={<RotateCcw className="size-3.5" aria-hidden />}
            si="Sí, reactivar"
            deshabilitado={reactivando}
            pregunta={<><b>{nombreCompleto}</b> volverá al listado de pacientes activos, reasignaciones y seguimientos automáticos.</>}
            alConfirmar={() => alReactivar(p.id)}
          />
        ) : p.etapa === "paciente" && (
          <Link
            to={`/agendar?paciente=${p.id}`}
            className="inline-flex min-h-11 w-full items-center justify-center rounded-[var(--radius-control)] bg-marca px-3 py-2 text-xs font-medium text-white hover:bg-marca-suave"
          >
            Agendar
          </Link>
        )}
      </div>
    </li>
  );
}

const ACTIVAS = new Set(["programada", "confirmada", "no_confirmada"]);

function CitasProximas() {
  const { hoy } = useSesion();
  const manana = sumarDias(hoy, 1);
  const q = useAgenda(hoy, manana);
  return (
    <section aria-label="Citas de hoy y mañana" className="space-y-2">
      <Consulta q={q}>
        {(a) => {
          const citas = a.citas
            .filter((c) => ACTIVAS.has(c.estado) || c.estado === "atendida")
            .sort((x, y) => (x.inicio ?? "").localeCompare(y.inicio ?? ""));
          if (citas.length === 0) {
            return (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] border border-linea bg-papel px-4 py-2.5 text-sm">
                <span className="font-medium text-tinta">Con cita hoy y mañana</span>
                <span className="text-tinta-suave">Sin citas programadas</span>
              </div>
            );
          }
          return (
            <>
              <h2 className="text-sm font-semibold">Con cita hoy y mañana</h2>
              <Tarjeta className="divide-y divide-linea">
                {citas.map((c) => (
                  <Link key={c.id} to={`/pacientes/${c.paciente_id}`} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm hover:bg-zinc-50">
                    <span className="w-28 shrink-0 text-tinta-suave tabular-nums">{c.dia === hoy ? "Hoy" : "Mañana"}{c.inicio ? ` · ${horaDe(c.inicio)}` : ""}</span>
                    <span className="min-w-0 flex-1"><b>{c.paciente}</b><br /><span className="text-tinta-suave">{c.servicio} · {c.profesional}</span></span>
                    <EtiquetaEstado estado={c.estado} />
                  </Link>
                ))}
              </Tarjeta>
            </>
          );
        }}
      </Consulta>
    </section>
  );
}

const PARENTESCOS: Record<string, string> = { hijo: "hijo o hija", pareja: "pareja", padre: "madre o padre", otro: "otro familiar" };

/** Quién gestiona las citas de este paciente desde su enlace y de quiénes las gestiona él (docs/prd-familia.md). */
function Familia({ f }: { f: FichaCompleta }) {
  const { responsable, familiares, menor } = f.familia;
  if (!responsable && familiares.length === 0 && !menor) return null;
  return (
    <div className="mt-1 space-y-0.5 text-sm text-tinta-suave">
      {menor && <p><span className="rounded-full bg-zinc-100 px-2 py-0.5 text-xs font-medium text-tinta">Menor de edad</span></p>}
      {responsable && (
        <p>Sus citas las gestiona <Link to={`/pacientes/${responsable.id}`} className="font-medium text-tinta underline">{responsable.nombre}</Link>
          {responsable.parentesco ? ` · parentesco: ${PARENTESCOS[responsable.parentesco] ?? responsable.parentesco}` : ""}</p>
      )}
      {familiares.length > 0 && (
        <p>Gestiona las citas de {familiares.map((x, i) => (
          <span key={x.id}>{i > 0 && ", "}<Link to={`/pacientes/${x.id}`} className="font-medium text-tinta underline">{x.nombre}</Link>
            {x.parentesco ? ` (${PARENTESCOS[x.parentesco] ?? x.parentesco}${x.menor ? ", menor" : ""})` : ""}</span>
        ))}</p>
      )}
    </div>
  );
}

const APARTADOS = ["Tratamientos y seguimiento", "Citas e historial", "Seguimientos", "Mensajes", "Se pueden deshacer"] as const;

export function Ficha() {
  const id = Number(useParams().id);
  const q = useQuery({ queryKey: ["ficha", id], queryFn: () => api.pacientes.ficha(id), enabled: Number.isFinite(id) });
  return (
    <Consulta q={q}>
      {(f) => <FichaContenido key={f.paciente.id} f={f} />}
    </Consulta>
  );
}

/** Plan de tratamiento (R14): fecha de entrega, valor (solo se ve aquí) y abonos. Registrar el plan abre el acompañamiento por WhatsApp. */
function Planes({ f }: { f: FichaCompleta }) {
  return (
    <Tarjeta className="space-y-3 p-4">
      <h2 className="text-sm font-semibold">Planes de tratamiento</h2>
      {f.tratamientos.map((t) => <PlanTratamiento key={t.id} pacienteId={f.paciente.id} t={t} />)}
    </Tarjeta>
  );
}

function PlanTratamiento({ pacienteId, t }: { pacienteId: number; t: TratamientoFicha }) {
  const hoy = fechaDe(new Date().toISOString());
  const [fechaPlan, setFechaPlan] = useState(hoy);
  const [valor, setValor] = useState("");
  const [fechaAbono, setFechaAbono] = useState(hoy);
  const plan = useAccion(() => api.pacientes.planEntregado(pacienteId, t.id, { fecha: fechaPlan || null, valor_plan: valor.trim() ? Number(valor) : null }),
    { ok: "Plan entregado registrado", alExito: () => setValor("") });
  const abono = useAccion(() => api.pacientes.registrarAbono(pacienteId, t.id, { fecha: fechaAbono || null }), { ok: "Abono registrado" });
  return (
    <div className="space-y-2 rounded-lg border border-linea p-3 text-sm">
      <p className="font-medium">Tratamiento con {t.profesional} <span className="font-normal text-tinta-suave">· {t.estado}</span></p>
      <p className="text-tinta-suave">
        {t.plan_entregado_en ? `Plan entregado el ${fechaLarga(fechaDe(t.plan_entregado_en))}` : "Plan sin entregar"}
        {t.valor_plan != null ? ` · Valor ${pesos(t.valor_plan)}` : ""}
        {t.ultimo_abono_en ? ` · Último abono ${fechaLarga(fechaDe(t.ultimo_abono_en))}` : ""}
        {t.plan_entregado_en ? ` · Siguiente paso: ${t.siguiente_paso ? fechaHora(t.siguiente_paso) : "ninguno"}` : ""}
      </p>
      <div className="flex flex-wrap items-end gap-3">
        <Entrada etiqueta="Fecha de entrega" type="date" value={fechaPlan} onChange={(e) => setFechaPlan(e.target.value)} />
        <Entrada etiqueta="Valor del plan (opcional)" inputMode="numeric" value={valor} onChange={(e) => setValor(e.target.value.replace(/\D/g, ""))} />
        <Confirmar etiqueta="Plan entregado" pequeno titulo="¿Registrar el plan entregado?" si="Sí, registrar" deshabilitado={plan.isPending || !fechaPlan}
          pregunta="La clínica le escribirá a los 3 y 7 días para acompañarle en su siguiente paso. Los mensajes nunca mencionan valores."
          alConfirmar={() => plan.mutate(undefined)} />
      </div>
      {t.plan_entregado_en && (
        <div className="flex flex-wrap items-end gap-3">
          <Entrada etiqueta="Fecha del abono" type="date" value={fechaAbono} onChange={(e) => setFechaAbono(e.target.value)} />
          <Boton pequeno variante="secundario" disabled={abono.isPending || !fechaAbono} onClick={() => abono.mutate(undefined)}>Registrar abono</Boton>
        </div>
      )}
    </div>
  );
}

/** Un prospecto pasa a paciente cuando llega a la clínica y la recepción le registra el documento. */
function PasarAPaciente({ f }: { f: FichaCompleta }) {
  const [documento, setDocumento] = useState("");
  const [celular, setCelular] = useState("");
  const m = useAccion((d: Identificacion) => api.pacientes.identificar(f.paciente.id, d), { ok: "Documento registrado: ya es paciente" });
  return (
    <form aria-label="Registrar documento" className="space-y-3 rounded-xl border border-linea bg-zinc-50 p-4"
      onSubmit={(e) => { e.preventDefault(); m.mutate({ documento, celular: celular.trim() || null }); }}>
      <div><h2 className="text-sm font-semibold">Prospecto: aún sin documento</h2>
        <p className="text-sm text-tinta-suave">Escribió desde el sitio web. Cuando llegue a la clínica, registra su documento para poder agendarle citas presenciales.</p></div>
      {m.error instanceof ApiError && <Aviso>{m.error.mensaje}</Aviso>}
      <div className="grid gap-3 sm:grid-cols-2">
        <Entrada etiqueta="Documento" inputMode="numeric" value={documento} onChange={(e) => setDocumento(e.target.value)} required />
        <Entrada etiqueta={f.paciente.celular ? "Celular (opcional, para corregirlo)" : "Celular"} inputMode="tel" value={celular} onChange={(e) => setCelular(e.target.value)} required={!f.paciente.celular} />
      </div>
      <Boton type="submit" disabled={m.isPending}>Registrar documento</Boton>
    </form>
  );
}

/** «No contactar» (R6): la clínica deja de escribirle y de llamarle. Se marca y se quita con confirmación y queda en el registro. */
function NoContactar({ f }: { f: FichaCompleta }) {
  const p = f.paciente;
  const [motivo, setMotivo] = useState<MotivoNoContactar>("queja");
  const [nota, setNota] = useState("");
  const marcar = useAccion(() => api.pacientes.marcarNoContactar(p.id, { motivo, nota: nota.trim() || null }), { ok: "Marcado como «No contactar»", alExito: () => setNota("") });
  const quitar = useAccion(() => api.pacientes.quitarNoContactar(p.id), { ok: "Ya se le puede contactar" });
  if (p.no_contactar) {
    return (
      <div className="mt-2 space-y-1 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-950" role="status">
        <p className="inline-flex items-center gap-1.5 font-semibold"><Ban className="size-4" aria-hidden />No contactar: {MOTIVOS_NO_CONTACTAR[p.no_contactar]}</p>
        <p>{p.no_contactar === "fallecido" ? "No recibe ningún mensaje y no aparece al agendar." : "No se le escribe ni se le llama por iniciativa de la clínica; solo se le responde si él escribe."}
          {p.no_contactar_nota ? ` Nota: ${p.no_contactar_nota}` : ""}</p>
        <Confirmar etiqueta="Quitar la marca" pequeno titulo="¿Quitar «No contactar»?" si="Sí, quitar" deshabilitado={quitar.isPending}
          pregunta="Volverá a recibir mensajes y a aparecer en las listas de trabajo." alConfirmar={() => quitar.mutate(undefined)} />
      </div>
    );
  }
  return (
    <details className="mt-2 text-sm">
      <summary className="cursor-pointer font-medium underline">No contactar</summary>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        <Seleccion etiqueta="Motivo" value={motivo} onChange={(e) => setMotivo(e.target.value as MotivoNoContactar)}>
          {(Object.keys(MOTIVOS_NO_CONTACTAR) as MotivoNoContactar[]).map((m) => <option key={m} value={m}>{MOTIVOS_NO_CONTACTAR[m]}</option>)}
        </Seleccion>
        <Entrada etiqueta="Nota corta (sin datos clínicos)" maxLength={200} value={nota} onChange={(e) => setNota(e.target.value)} />
      </div>
      <div className="mt-2">
        <Confirmar etiqueta="Marcar «No contactar»" pequeno variante="peligro" titulo="¿Marcar «No contactar»?" si="Sí, marcar" deshabilitado={marcar.isPending}
          pregunta={<>La clínica dejará de escribirle y de llamarle ({MOTIVOS_NO_CONTACTAR[motivo].toLowerCase()}); se cerrarán sus seguimientos abiertos{motivo === "fallecido" ? " y dejará de aparecer al agendar" : ""}. Podrás quitar la marca después.</>}
          alConfirmar={() => marcar.mutate(undefined)} />
      </div>
    </details>
  );
}

const ORIGEN_MARCA = {
  sitio_en: "Marcado como internacional porque se registró en el sitio en inglés. Revísalo.",
  importacion: "Marcado desde el software de la clínica.",
  sitio_web: "Marcado como internacional porque escribió desde el sitio web.",
  recepcion: null,
} as const;

function FichaContenido({ f }: { f: FichaCompleta }) {
  const p = f.paciente;
  // Un prospecto no tiene tratamientos ni se le agenda: su ficha abre en citas e historial.
  const apartados = p.etapa === "prospecto" ? APARTADOS.filter((a) => a !== "Tratamientos y seguimiento") : APARTADOS;
  const [apartado, setApartado] = useState<(typeof APARTADOS)[number]>(apartados[0]);
  const estaActivo = p.activo !== false;
  const nombreCompleto = `${p.nombres} ${p.apellidos}`.trim();
  // Lo último que se guardó manda mientras la ficha siga siendo la de antes de guardar: así marcar una casilla tras
  // otra no deshace la primera y la cabecera refleja el cambio optimista de inmediato.
  const desdeFicha = { internacional: p.internacional, deportista: p.deportista };
  const [guardado, setGuardado] = useState<{ valor: Segmentos; antes: Segmentos } | null>(null);
  const mSeg = useAccion((s: Segmentos) => api.pacientes.segmentos(p.id, s), {
    ok: "Marca guardada",
    alExito: (d) => setGuardado({ valor: { internacional: d.internacional, deportista: d.deportista }, antes: desdeFicha }),
  });
  const mBaja = useAccion(() => api.pacientes.darDeBaja(p.id), { ok: "Paciente dado de baja del sistema" });
  const mReactivar = useAccion(() => api.pacientes.reactivar(p.id), { ok: "Paciente reactivado" });

  const fichaVieja = guardado && guardado.antes.internacional === desdeFicha.internacional && guardado.antes.deportista === desdeFicha.deportista;
  const vigente = mSeg.isPending ? mSeg.variables! : fichaVieja ? guardado.valor : desdeFicha;
  const cambiarSeg = (s: Partial<Segmentos>) => mSeg.mutate({ ...vigente, ...s });
  const nota = p.segmento_origen ? ORIGEN_MARCA[p.segmento_origen] : null;
  const telHref = p.celular ? `tel:${p.celular.replace(/[^\d+]/g, "")}` : null;
  const responsable = f.familia.responsable;
  const porResponder = mensajesPorResponder(f).length;

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <Link to="/pacientes" className="text-sm underline">← Volver a pacientes</Link>

      {!estaActivo && (
        <Aviso tipo="aviso">
          <strong>Paciente dado de baja del sistema</strong>
          {p.baja_sistema_en ? <> desde el <span className="tabular-nums">{fechaHora(p.baja_sistema_en)}</span></> : null}.
          {" "}Queda fuera de reasignaciones, seguimientos y envíos automáticos. Se reactiva automáticamente si vuelve a ingresar, o puedes reactivarlo manualmente aquí.
        </Aviso>
      )}

      <Tarjeta className="flex flex-wrap items-start justify-between gap-4 p-4 sm:p-5">
        <div className="space-y-1.5">
          <h1 className="flex flex-wrap items-center gap-2 text-xl font-semibold">
            {p.nombres} {p.apellidos}
            <Prospecto etapa={p.etapa} />
            <Semaforo semaforo={p.etapa === "prospecto" ? null : p.semaforo} noContactar={p.no_contactar} />
            <EtiquetaSegmento internacional={vigente.internacional} deportista={vigente.deportista} mostrarRegular />
          </h1>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-tinta-suave tabular-nums">
            <span>Documento {p.documento ?? "—"}</span>
            <span aria-hidden>·</span>
            {p.celular && telHref ? (
              <a href={telHref} className="inline-flex items-center gap-1 font-medium text-tinta underline">
                <Phone className="size-3.5" aria-hidden />{p.celular}
              </a>
            ) : responsable ? (
              <span>
                Sin celular · contacto:{" "}
                <Link to={`/pacientes/${responsable.id}`} className="font-medium text-tinta underline">
                  {responsable.nombre}
                </Link>
              </span>
            ) : (
              <span>Sin celular</span>
            )}
            {p.correo && (
              <>
                <span aria-hidden>·</span>
                <a href={`mailto:${p.correo}`} className="inline-flex items-center gap-1 underline">
                  <Mail className="size-3.5" aria-hidden />{p.correo}
                </a>
              </>
            )}
          </div>
          {p.celular_estado !== "valido" && p.celular_estado !== "sin_verificar" && (
            <p className="inline-flex rounded-full bg-amber-100 px-3 py-1 text-sm font-medium text-amber-950">{p.celular_estado === "sin_whatsapp" ? "Celular sin WhatsApp" : "Celular no válido"}</p>
          )}
          <Familia f={f} />
          <fieldset className="pt-1 text-sm" disabled={mSeg.isPending}>
            <legend className="sr-only">Paciente de alto valor</legend>
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              <Casilla etiqueta="Internacional" checked={vigente.internacional} onChange={(e) => cambiarSeg({ internacional: e.target.checked })} />
              <Casilla etiqueta="Deportista de alto nivel" checked={vigente.deportista} onChange={(e) => cambiarSeg({ deportista: e.target.checked })} />
            </div>
            {nota && (vigente.internacional || vigente.deportista) && <p className="mt-1 text-tinta-suave">{nota}</p>}
          </fieldset>
          {!p.acepta_mensajes && (
            <p className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-3 py-1 text-xs font-medium text-amber-950">
              <BellOff className="size-3.5" aria-hidden />Dado de baja de mensajes automáticos
            </p>
          )}
          <NoContactar f={f} />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {estaActivo ? (
            <>
              {p.etapa === "paciente" && <Link to={`/agendar?paciente=${p.id}`} className="inline-flex min-h-10 items-center rounded-[var(--radius-control)] bg-marca px-4 py-2 text-sm font-medium text-white hover:bg-marca-suave">
                Agendar cita
              </Link>}
              <Confirmar
                etiqueta="Dar de baja"
                variante="peligro"
                si="Sí, dar de baja"
                deshabilitado={mBaja.isPending}
                pregunta={<><b>{nombreCompleto}</b> saldrá de pacientes activos, reasignaciones y seguimientos automáticos. Podrás reactivarlo manualmente luego o se reactivará automáticamente si vuelve a ingresar.</>}
                alConfirmar={() => mBaja.mutate(undefined)}
              />
            </>
          ) : (
            <Confirmar
              etiqueta="Reactivar paciente"
              variante="primario"
              icono={<RotateCcw className="size-4" aria-hidden />}
              si="Sí, reactivar"
              deshabilitado={mReactivar.isPending}
              pregunta={<><b>{nombreCompleto}</b> volverá a pacientes activos, reasignaciones y seguimientos automáticos.</>}
              alConfirmar={() => mReactivar.mutate(undefined)}
            />
          )}
        </div>
      </Tarjeta>

      {p.etapa === "prospecto" && <PasarAPaciente f={f} />}

      <div role="tablist" aria-label="Apartados de la ficha" className="flex gap-1.5 overflow-x-auto pb-0.5">
        {apartados.map((a) => (
          <button
            key={a}
            type="button"
            role="tab"
            aria-selected={a === apartado}
            onClick={() => setApartado(a)}
            className={cn(
              "inline-flex min-h-11 shrink-0 cursor-pointer items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-sm font-medium transition-colors md:min-h-10",
              a === apartado ? "border-marca bg-marca text-white" : "border-linea bg-papel text-tinta hover:bg-zinc-50",
            )}
          >
            {a}
            {a === "Mensajes" && porResponder > 0 && (
              <span aria-label={`${porResponder} por responder`} className="rounded-full bg-red-600 px-1.5 text-xs font-semibold tabular-nums text-white">{porResponder}</span>
            )}
          </button>
        ))}
      </div>

      <div role="tabpanel" aria-label={apartado}>
        {apartado === "Tratamientos y seguimiento" && (
          <div className="space-y-4">
            {f.tratamientos.length > 0 && <Planes f={f} />}
            <TratamientosPaciente f={f} />
          </div>
        )}
        {apartado === "Citas e historial" && <CitasEHistorial f={f} />}
        {apartado === "Seguimientos" && <Seguimientos f={f} />}
        {apartado === "Mensajes" && <Mensajes f={f} />}
        {apartado === "Se pueden deshacer" && <Reversibles f={f} />}
      </div>
    </div>
  );
}

function CitasEHistorial({ f }: { f: FichaCompleta }) {
  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section aria-label="Citas" className="space-y-2">
        <h2 className="text-sm font-semibold">Citas</h2>
        {f.citas.length === 0 ? <Tarjeta><Vacio titulo="Sin citas">Este paciente aún no tiene citas registradas.</Vacio></Tarjeta> : (
          <Tarjeta className="divide-y divide-linea">{f.citas.map((c) => (
            <Link key={c.id} to={`/agenda?fecha=${c.dia}&cita=${c.id}`} className="flex items-center gap-3 px-4 py-2.5 text-sm hover:bg-zinc-50">
              <span className="min-w-0 flex-1"><b className="capitalize">{fechaLarga(c.dia)}</b>{c.inicio ? ` · ${horaDe(c.inicio)}` : " · sin hora"}<br /><span className="text-tinta-suave">{c.servicio} · {c.profesional}</span></span>
              <EtiquetaEstado estado={c.estado} /></Link>))}</Tarjeta>)}
      </section>
      <section aria-label="Historial de cambios" className="space-y-2">
        <h2 className="text-sm font-semibold">Historial de cambios</h2>
        {f.historial.length === 0 ? <Tarjeta><Vacio titulo="Sin movimientos" /></Tarjeta> : (
          <Tarjeta className="divide-y divide-linea">{f.historial.map((h) => (
            <div key={h.id} className="px-4 py-2.5 text-sm">
              <p className="font-medium">Cita {h.cita_id}: {h.estado_anterior ? `${ESTADOS[h.estado_anterior].texto} → ` : "Creada: "}{ESTADOS[h.estado_nuevo].texto}</p>
              <p className="text-tinta-suave">{fechaHora(h.momento)} · {h.usuario ?? h.actor}{h.revertido && " · revertido"}</p>
            </div>))}</Tarjeta>)}
      </section>
    </div>
  );
}

function Seguimientos({ f }: { f: FichaCompleta }) {
  const nombrePaciente = `${f.paciente.nombres} ${f.paciente.apellidos}`.trim();
  if (f.casos.length === 0) return <Tarjeta><Vacio titulo="Sin seguimientos">No hay casos de seguimiento (cancelaciones, inasistencias o recuperación) para este paciente.</Vacio></Tarjeta>;
  return (
    <div className="space-y-3">{f.casos.map((c) => {
      const faltante = formatearFaltante(c.faltan_horas ?? null, null, null);
      return (
        <Tarjeta key={c.id} className="space-y-3 p-4 text-sm">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <p className="font-medium capitalize">
                {c.tipo.replace(/_/g, " ")} · {c.estado}
                {c.escalado && <span className="ml-1.5 rounded-full border border-rose-200 bg-rose-50 px-2 py-0.5 text-xs font-medium normal-case text-rose-950">Necesita llamada</span>}
              </p>
              <p className="text-xs text-tinta-suave tabular-nums">
                Abierto {fechaHora(c.abierto_en)}{c.cerrado_en ? ` · cerrado ${fechaHora(c.cerrado_en)}` : ""}
              </p>
            </div>
            {(faltante || c.proxima_tarea_en) && (
              <div className="flex items-center gap-1.5 text-xs text-tinta-suave tabular-nums">
                <Clock className="size-3.5" aria-hidden />
                {faltante && <span className="rounded-full border border-linea bg-fondo px-2 py-0.5 font-medium text-tinta">{faltante}</span>}
                {c.proxima_tarea_en && <span>{fechaHora(c.proxima_tarea_en)}</span>}
              </div>
            )}
          </div>

          {c.total_etapas > 0 && (
            <StepperSeguimiento actual={c.etapa_actual} total={c.total_etapas} />
          )}

          {c.intentos.length > 0 && (
            <ul className="list-inside list-disc space-y-0.5 text-xs text-tinta-suave tabular-nums">
              {c.intentos.map((i) => (
                <li key={i.numero}>
                  Intento {i.numero} por {i.canal}: {(i.resultado ?? "pendiente").replace(/_/g, " ")} ({fechaHora(i.momento)})
                </li>
              ))}
            </ul>
          )}

          {(c.estado === "abierto" || (c.estado === "agotado" && c.escalado)) && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-linea pt-3">
              <span className="text-xs text-tinta-suave">Registrar gestión telefónica:</span>
              <AccionesLlamadaSeguimiento casoId={c.id} paciente={nombrePaciente} />
            </div>
          )}
        </Tarjeta>
      );
    })}</div>
  );
}

/** Mensajes del paciente que nadie ha respondido ni descartado: los mismos que cuenta la bandeja «Mensajes». */
function mensajesPorResponder(f: FichaCompleta) {
  return f.mensajes.filter((m) => m.direccion === "entrante" && !m.gestionado);
}

function Mensajes({ f }: { f: FichaCompleta }) {
  const gestionar = useAccion((id: number) => api.bandejas.gestionarMensaje(id), { ok: "Mensaje marcado como respondido" });
  if (f.mensajes.length === 0) return <Tarjeta><Vacio titulo="Sin mensajes">Aún no hay conversación con este paciente.</Vacio></Tarjeta>;
  const pendientes = mensajesPorResponder(f).length;
  return (
    <div className="space-y-3">
    {pendientes > 0 && (
      <Aviso tipo="aviso">{pendientes === 1 ? "Hay 1 mensaje del paciente por responder." : `Hay ${pendientes} mensajes del paciente por responder.`} Respóndele por WhatsApp o por teléfono y márcalo como respondido.</Aviso>
    )}
    <Tarjeta className="space-y-2 bg-zinc-50 p-4">
      {f.mensajes.map((m) => (
        <div key={m.id} className={cn("flex", m.direccion === "saliente" ? "justify-start" : "justify-end")}>
          <div className={cn("max-w-[80%] rounded-2xl px-3 py-2 text-sm", m.direccion === "saliente" ? "bg-papel border border-linea" : "bg-marca text-white")}>
            <p className="mb-0.5 text-xs opacity-70">{m.direccion === "saliente" ? "Clínica" : "Paciente"} · {fechaHora(m.momento)}</p>
            <p className="whitespace-pre-wrap">{m.texto}</p>
            {m.botones.length > 0 && <p className="mt-1 text-xs opacity-70">Botones: {m.botones.map((b) => (b as { title?: string }).title).filter(Boolean).join(", ")}</p>}
            {m.direccion === "entrante" && !m.gestionado && (
              <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-white/20 pt-2">
                <span className="rounded-full bg-red-600 px-2 py-0.5 text-xs font-semibold">Por responder</span>
                <Confirmar etiqueta="Marcar como respondido" pequeno pregunta="¿Ya le respondiste? El mensaje sale de los pendientes."
                  alConfirmar={() => gestionar.mutate(m.id)} deshabilitado={gestionar.isPending} />
              </div>
            )}
          </div>
        </div>))}
    </Tarjeta>
    </div>
  );
}

function Reversibles({ f }: { f: FichaCompleta }) {
  const m = useAccion((h: number) => api.citas.revertir(h), { ok: "Cambio revertido" });
  const lista = f.historial.filter((h) => h.reversible);
  return (
    <div className="space-y-3">
      <p className="text-sm text-tinta-suave">Revertir compensa el cambio con un evento nuevo; nunca borra historial. Solo procede si el rango original sigue libre.</p>
      {m.error instanceof ApiError && <Aviso tipo="aviso">{m.error.mensaje}</Aviso>}
      {lista.length === 0 ? <Tarjeta><Vacio titulo="Nada para revertir">Solo se puede revertir el último movimiento de una cita cuando el sistema lo permite.</Vacio></Tarjeta> : (
        <Tarjeta className="divide-y divide-linea">{lista.map((h) => (
          <div key={h.id} className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
            <span className="flex-1">Cita {h.cita_id}: {h.estado_anterior ? ESTADOS[h.estado_anterior].texto : ""} → <b>{ESTADOS[h.estado_nuevo].texto}</b><br />
              <span className="text-tinta-suave">{fechaHora(h.momento)} · {h.usuario ?? h.actor} · <Link className="underline" to={`/agenda?fecha=${fechaDe(h.momento)}&cita=${h.cita_id}`}>Abrir cita</Link></span></span>
            <Confirmar etiqueta="Revertir" pequeno pregunta="Se compensará este cambio con un movimiento nuevo." alConfirmar={() => m.mutate(h.id)} deshabilitado={m.isPending} />
          </div>))}</Tarjeta>)}
    </div>
  );
}
