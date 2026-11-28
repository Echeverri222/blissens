import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { CalendarPlus, Check, Clock, Pencil, Plus } from "lucide-react";
import { api, ApiError } from "@/api/cliente";
import { useAccion, useProfesionales } from "@/api/consultas";
import type {
  ActualizarTratamiento,
  FichaCompleta,
  NuevoTratamiento,
  ResultadoGestion,
  TratamientoFicha,
} from "@/api/tipos";
import { fechaHora, fechaLarga, formatearFaltante } from "@/lib/tiempo";
import { cn } from "@/lib/utils";
import { BarraProgreso, Boton, Confirmar, Entrada, Seleccion, Tarjeta } from "@/ui/controles";
import { Aviso, Vacio } from "@/ui/vistas";

const ESTADO_TRATAMIENTO: Record<TratamientoFicha["estado"], { texto: string; clases: string }> = {
  activo: { texto: "Activo", clases: "border-emerald-200 bg-emerald-50 text-emerald-950" },
  finalizado: { texto: "Finalizado", clases: "border-zinc-300 bg-zinc-100 text-zinc-800" },
  abandonado: { texto: "Abandonado", clases: "border-rose-200 bg-rose-50 text-rose-950" },
};

function parsearSesionesPrevistas(crudo: string): { valor: number | null; error?: string } {
  const limpio = crudo.trim();
  if (!limpio) return { valor: null };
  const n = Number(limpio);
  if (!Number.isInteger(n) || n < 1 || n > 200) {
    return { valor: null, error: "Ingresa un número entero de sesiones entre 1 y 200, o déjalo vacío." };
  }
  return { valor: n };
}

/** Stepper visual de etapas de seguimiento (monocromático, 1px hairline, tabular-nums). */
export function StepperSeguimiento({ actual, total }: { actual: number; total: number }) {
  if (total <= 0) return null;
  const pasos = Array.from({ length: total }, (_, idx) => idx + 1);
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-xs text-tinta-suave tabular-nums">
        <span className="font-medium text-tinta">Etapa {actual} de {total}</span>
      </div>
      <ol aria-label="Etapas de seguimiento" className="flex items-center gap-1.5">
        {pasos.map((n) => {
          const completada = n < actual;
          const corriente = n === actual;
          return (
            <li key={n} className="flex flex-1 items-center gap-1.5">
              <span
                aria-current={corriente ? "step" : undefined}
                className={cn(
                  "flex size-6 shrink-0 items-center justify-center rounded-full border text-xs font-medium tabular-nums",
                  completada && "border-marca bg-marca text-white",
                  corriente && "border-marca bg-papel text-marca ring-2 ring-marca/20",
                  !completada && !corriente && "border-linea bg-fondo text-tinta-suave",
                )}
              >
                {completada ? <Check className="size-3.5" aria-hidden /> : n}
              </span>
              {n < total && (
                <span className={cn("h-px flex-1", completada ? "bg-marca" : "bg-linea")} aria-hidden />
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** Botones inline con confirmación para registrar la llamada de un seguimiento abierto. */
export function AccionesLlamadaSeguimiento({ casoId, paciente }: { casoId: number; paciente: string }) {
  const m = useAccion(
    (resultado: ResultadoGestion) => api.bandejas.gestionSeguimiento(casoId, resultado, "Gestión telefónica"),
    { ok: "Gestión registrada" },
  );
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <Confirmar
        etiqueta="Aceptó"
        pequeno
        variante="primario"
        si="Sí, aceptó"
        deshabilitado={m.isPending}
        pregunta={<>Se registrará que <b>{paciente}</b> aceptó reagendar o continuar por teléfono.</>}
        alConfirmar={() => m.mutate("acepto")}
      />
      <Confirmar
        etiqueta="Sin respuesta"
        pequeno
        variante="secundario"
        si="Sí, no contestó"
        deshabilitado={m.isPending}
        pregunta={<>Se registrará un intento telefónico sin respuesta para <b>{paciente}</b>.</>}
        alConfirmar={() => m.mutate("sin_respuesta")}
      />
      <Confirmar
        etiqueta="Rechazó"
        pequeno
        variante="secundario"
        si="Sí, rechazó"
        deshabilitado={m.isPending}
        pregunta={<>Se cerrará el seguimiento porque <b>{paciente}</b> indicó que no desea continuar.</>}
        alConfirmar={() => m.mutate("rechazo")}
      />
    </div>
  );
}

/** Pestaña principal de la ficha: planes de tratamiento, progreso, desglose, stepper y gestión telefónica. */
export function TratamientosPaciente({ f }: { f: FichaCompleta }) {
  const tratamientos = f.tratamientos ?? [];
  const [creando, setCreando] = useState(false);
  const nombrePaciente = `${f.paciente.nombres} ${f.paciente.apellidos}`.trim();

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-sm text-tinta-suave tabular-nums">
          {tratamientos.length === 0
            ? "Sin planes activos registrados"
            : tratamientos.length === 1
              ? "1 plan de tratamiento registrado"
              : `${tratamientos.length} planes de tratamiento registrados`}
        </p>
        {!creando && (
          <Boton variante="secundario" pequeno onClick={() => setCreando(true)}>
            <Plus className="size-4" aria-hidden />Nuevo plan
          </Boton>
        )}
      </div>

      {creando && (
        <FormularioNuevoPlan
          pacienteId={f.paciente.id}
          alCerrar={() => setCreando(false)}
        />
      )}

      {tratamientos.length === 0 ? (
        <Tarjeta>
          <Vacio titulo="Sin planes de tratamiento">
            Este paciente todavía no tiene un plan registrado. Puedes crear uno ahora o agendar su próxima sesión.
          </Vacio>
          <div className="flex flex-wrap justify-center gap-2 pb-8">
            {!creando && (
              <Boton variante="secundario" onClick={() => setCreando(true)}>
                <Plus className="size-4" aria-hidden />Crear plan de tratamiento
              </Boton>
            )}
            <Link
              to={`/agendar?paciente=${f.paciente.id}`}
              className="inline-flex min-h-10 items-center gap-2 rounded-[var(--radius-control)] bg-marca px-4 py-2 text-sm font-medium text-white hover:bg-marca-suave"
            >
              <CalendarPlus className="size-4" aria-hidden />Agendar cita
            </Link>
          </div>
        </Tarjeta>
      ) : (
        <div className="space-y-4">
          {tratamientos.map((t) => (
            <TarjetaTratamiento
              key={t.id}
              t={t}
              pacienteId={f.paciente.id}
              nombrePaciente={nombrePaciente}
            />
          ))}
        </div>
      )}
    </div>
  );
}

function FormularioNuevoPlan({ pacienteId, alCerrar }: { pacienteId: number; alCerrar: () => void }) {
  const profs = useProfesionales();
  const [profesionalId, setProfesionalId] = useState("");
  const [tipo, setTipo] = useState<NuevoTratamiento["tipo"]>("tratamiento");
  const [sesiones, setSesiones] = useState("");
  const [errorLocal, setErrorLocal] = useState<string | null>(null);

  const m = useAccion(
    (d: NuevoTratamiento) => api.pacientes.crearTratamiento(pacienteId, d),
    { ok: "Plan de tratamiento creado", alExito: alCerrar },
  );

  const enviar = (e: FormEvent) => {
    e.preventDefault();
    if (!profesionalId) return;
    const parsed = parsearSesionesPrevistas(sesiones);
    if (parsed.error) {
      setErrorLocal(parsed.error);
      return;
    }
    setErrorLocal(null);
    m.mutate({
      profesional_id: Number(profesionalId),
      tipo,
      sesiones_previstas: parsed.valor,
    });
  };

  return (
    <Tarjeta className="p-4">
      <form onSubmit={enviar} noValidate className="space-y-3" aria-label="Nuevo plan de tratamiento">
        <h2 className="text-sm font-semibold">Nuevo plan de tratamiento</h2>
        {errorLocal && <Aviso>{errorLocal}</Aviso>}
        {m.error instanceof ApiError && <Aviso>{m.error.mensaje}</Aviso>}
        <div className="grid gap-3 sm:grid-cols-3">
          <Seleccion
            etiqueta="Especialista"
            value={profesionalId}
            onChange={(e) => setProfesionalId(e.target.value)}
            required
          >
            <option value="">Elige un especialista</option>
            {profs.data?.map((p) => <option key={p.id} value={p.id}>{p.nombre}</option>)}
          </Seleccion>
          <Seleccion
            etiqueta="Tipo"
            value={tipo}
            onChange={(e) => setTipo(e.target.value as NuevoTratamiento["tipo"])}
          >
            <option value="tratamiento">Tratamiento</option>
            <option value="diagnostico">Diagnóstico</option>
          </Seleccion>
          <Entrada
            etiqueta="Sesiones previstas (opcional)"
            type="number"
            min={1}
            max={200}
            value={sesiones}
            onChange={(e) => { setSesiones(e.target.value); if (errorLocal) setErrorLocal(null); }}
            placeholder="Ej. 6"
          />
        </div>
        <div className="flex justify-end gap-2">
          <Boton variante="secundario" pequeno onClick={alCerrar} disabled={m.isPending}>Cancelar</Boton>
          <Boton type="submit" pequeno disabled={!profesionalId || m.isPending}>Crear plan</Boton>
        </div>
      </form>
    </Tarjeta>
  );
}

function TarjetaTratamiento({ t, pacienteId, nombrePaciente }: {
  t: TratamientoFicha;
  pacienteId: number;
  nombrePaciente: string;
}) {
  const [editando, setEditando] = useState(false);
  const [sesiones, setSesiones] = useState(t.sesiones_previstas != null ? String(t.sesiones_previstas) : "");
  const [estado, setEstado] = useState<TratamientoFicha["estado"]>(t.estado);
  const [errorLocal, setErrorLocal] = useState<string | null>(null);

  const mEditar = useAccion(
    (d: ActualizarTratamiento) => api.pacientes.actualizarTratamiento(t.id, d),
    { ok: "Plan actualizado", alExito: () => { setErrorLocal(null); setEditando(false); } },
  );

  const guardarEdicion = (e: FormEvent) => {
    e.preventDefault();
    const parsed = parsearSesionesPrevistas(sesiones);
    if (parsed.error) {
      setErrorLocal(parsed.error);
      return;
    }
    setErrorLocal(null);
    mEditar.mutate({
      sesiones_previstas: parsed.valor,
      estado,
    });
  };

  const abrirEdicion = () => {
    setSesiones(t.sesiones_previstas != null ? String(t.sesiones_previstas) : "");
    setEstado(t.estado);
    setErrorLocal(null);
    mEditar.reset();
    setEditando(true);
  };

  const metaEstado = ESTADO_TRATAMIENTO[t.estado];
  const se = t.siguiente_etapa ?? null;
  const faltante = se ? formatearFaltante(se.faltan_horas, se.faltan_dias, se.atrasado_dias) : null;
  const mostrarStepper = se != null
    && (se.tipo === "caso_abierto" || se.tipo === "escalado")
    && se.total_etapas != null
    && se.total_etapas > 0;
  const puedeRegistrarLlamada = se != null
    && se.caso_id != null
    && (se.tipo === "caso_abierto" || se.tipo === "escalado");

  return (
    <Tarjeta className="space-y-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-tinta">{t.nombre}</h2>
            <span className="rounded-full border border-linea bg-fondo px-2 py-0.5 text-xs font-medium text-tinta-suave">
              {t.tipo === "diagnostico" ? "Diagnóstico" : "Tratamiento"}
            </span>
            <span className={cn("rounded-full border px-2 py-0.5 text-xs font-medium", metaEstado.clases)}>
              {metaEstado.texto}
            </span>
          </div>
          <p className="text-xs text-tinta-suave tabular-nums">
            {t.profesional} · Inicio: {fechaLarga(t.generado_en)}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!editando && (
            <Boton variante="secundario" pequeno onClick={abrirEdicion}>
              <Pencil className="size-3.5" aria-hidden />Editar plan
            </Boton>
          )}
          <Link
            to={`/agendar?paciente=${pacienteId}`}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-[var(--radius-control)] bg-marca px-3 py-1.5 text-sm font-medium text-white hover:bg-marca-suave"
          >
            <CalendarPlus className="size-3.5" aria-hidden />Agendar sesión
          </Link>
        </div>
      </div>

      {editando && (
        <form onSubmit={guardarEdicion} noValidate className="space-y-3 rounded-[var(--radius-control)] border border-linea bg-fondo/60 p-3.5">
          {errorLocal && <Aviso>{errorLocal}</Aviso>}
          {mEditar.error instanceof ApiError && <Aviso>{mEditar.error.mensaje}</Aviso>}
          <div className="grid gap-3 sm:grid-cols-2">
            <Entrada
              etiqueta="Sesiones previstas"
              type="number"
              min={1}
              max={200}
              value={sesiones}
              onChange={(e) => { setSesiones(e.target.value); if (errorLocal) setErrorLocal(null); }}
              placeholder="Sin límite fijo"
            />
            <Seleccion
              etiqueta="Estado del plan"
              value={estado}
              onChange={(e) => setEstado(e.target.value as TratamientoFicha["estado"])}
            >
              <option value="activo">Activo</option>
              <option value="finalizado">Finalizado</option>
              <option value="abandonado">Abandonado</option>
            </Seleccion>
          </div>
          <div className="flex justify-end gap-2">
            <Boton variante="secundario" pequeno onClick={() => setEditando(false)} disabled={mEditar.isPending}>Cancelar</Boton>
            <Boton type="submit" pequeno disabled={mEditar.isPending}>Guardar plan</Boton>
          </div>
        </form>
      )}

      <BarraProgreso
        atendidas={t.sesiones_atendidas}
        previstas={t.sesiones_previstas}
        porcentaje={t.porcentaje}
        etiqueta={`Progreso de ${t.nombre}`}
      />

      <dl className="grid grid-cols-2 divide-y divide-linea rounded-[var(--radius-control)] border border-linea bg-fondo/50 text-sm sm:grid-cols-4 sm:divide-x sm:divide-y-0">
        <DatoDesglose etiqueta="Atendidas" valor={t.sesiones_atendidas} />
        <DatoDesglose etiqueta="Futuras" valor={t.citas_futuras} />
        <DatoDesglose etiqueta="Canceladas" valor={t.cancelaciones} />
        <DatoDesglose etiqueta="Inasistencias" valor={t.inasistencias} />
      </dl>

      <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-tinta-suave tabular-nums">
        <span>Última cita: <strong className="font-medium text-tinta">{t.ultima_cita ? fechaLarga(t.ultima_cita) : "—"}</strong></span>
        <span>Próxima cita: <strong className="font-medium text-tinta">{t.proxima_cita ? fechaHora(t.proxima_cita) : "Sin cita programada"}</strong></span>
        {t.dias_sin_cita != null && !t.proxima_cita && (
          <span>{t.dias_sin_cita === 1 ? "1 día sin cita" : `${t.dias_sin_cita} días sin cita`}</span>
        )}
      </div>

      {se && (
        <div className="space-y-3 border-t border-linea pt-3.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Clock className="size-4 text-tinta-suave" aria-hidden />
              <span className="font-medium text-tinta">{se.etiqueta}</span>
              {faltante && (
                <span className={cn(
                  "rounded-full border px-2 py-0.5 text-xs font-medium tabular-nums",
                  se.tipo === "escalado" || se.tipo === "en_riesgo"
                    ? "border-rose-200 bg-rose-50 text-rose-950"
                    : "border-linea bg-fondo text-tinta",
                )}>
                  {faltante}
                </span>
              )}
            </div>
            {se.fecha_objetivo && (
              <span className="text-xs text-tinta-suave tabular-nums">{fechaHora(se.fecha_objetivo)}</span>
            )}
          </div>

          {mostrarStepper && (
            <StepperSeguimiento actual={se.etapa_actual ?? 0} total={se.total_etapas!} />
          )}

          {puedeRegistrarLlamada && se.caso_id != null && (
            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <span className="text-xs text-tinta-suave">Registrar gestión telefónica:</span>
              <AccionesLlamadaSeguimiento casoId={se.caso_id} paciente={nombrePaciente} />
            </div>
          )}
        </div>
      )}
    </Tarjeta>
  );
}

function DatoDesglose({ etiqueta, valor }: { etiqueta: string; valor: number }) {
  return (
    <div className="px-3 py-2.5">
      <dt className="text-xs text-tinta-suave">{etiqueta}</dt>
      <dd className="mt-0.5 text-base font-semibold text-tinta tabular-nums">{valor}</dd>
    </div>
  );
}
