import { forwardRef, useId, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes, type TextareaHTMLAttributes } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { AlertTriangle, Award, Ban, BellOff, CalendarClock, CircleCheck, CircleHelp, CheckCheck, Globe, Minus, PhoneCall, Repeat, Star, UserX, X } from "lucide-react";
import { cn } from "@/lib/utils";
import { ESTADOS, MOTIVOS_NO_CONTACTAR, SEMAFOROS } from "@/lib/estados";
import type { Estado, EstadoOperativo, MotivoNoContactar, Semaforo as TipoSemaforo } from "@/api/tipos";

type Variante = "primario" | "secundario" | "fantasma" | "peligro";
const VARIANTES: Record<Variante, string> = {
  primario: "bg-marca text-white hover:bg-marca-suave",
  secundario: "bg-papel text-tinta border border-linea hover:bg-zinc-50",
  fantasma: "text-tinta hover:bg-zinc-100",
  peligro: "bg-rose-700 text-white hover:bg-rose-800",
};

export const Boton = forwardRef<HTMLButtonElement, ButtonHTMLAttributes<HTMLButtonElement> & { variante?: Variante; pequeno?: boolean }>(
  function Boton({ variante = "primario", pequeno, className, type = "button", ...p }, ref) {
    return (
      <button ref={ref} type={type} {...p}
        className={cn("inline-flex cursor-pointer items-center justify-center gap-2 rounded-[var(--radius-control)] font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
          pequeno ? "min-h-9 px-3 py-1.5 text-sm" : "min-h-10 px-4 py-2.5 text-sm", VARIANTES[variante], className)} />
    );
  });

const BASE_CAMPO = "w-full rounded-[var(--radius-control)] border border-zinc-300 bg-papel px-3 py-2 text-sm text-tinta placeholder:text-zinc-500 transition-colors focus:border-marca disabled:bg-zinc-100";

function Rotulo({ id, texto }: { id: string; texto: string }) {
  return <label htmlFor={id} className="mb-1 block text-sm font-medium">{texto}</label>;
}

export const Entrada = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement> & { etiqueta: string }>(
  function Entrada({ etiqueta, className, ...p }, ref) {
    const id = useId();
    return <div className={className}><Rotulo id={id} texto={etiqueta} /><input ref={ref} id={id} className={BASE_CAMPO} {...p} /></div>;
  });

export function Seleccion({ etiqueta, className, children, ...p }: SelectHTMLAttributes<HTMLSelectElement> & { etiqueta: string }) {
  const id = useId();
  return <div className={className}><Rotulo id={id} texto={etiqueta} /><select id={id} className={BASE_CAMPO} {...p}>{children}</select></div>;
}

export function AreaTexto({ etiqueta, className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement> & { etiqueta: string }) {
  const id = useId();
  return <div className={className}><Rotulo id={id} texto={etiqueta} /><textarea id={id} rows={2} className={BASE_CAMPO} {...p} /></div>;
}

export function Casilla({ etiqueta, ...p }: InputHTMLAttributes<HTMLInputElement> & { etiqueta: ReactNode }) {
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <input id={id} type="checkbox" className="mt-0.5 size-4 accent-black" {...p} />
      <label htmlFor={id} className="text-sm">{etiqueta}</label>
    </div>
  );
}

export function Tarjeta({ className, ...p }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-[var(--radius-tarjeta)] border border-linea bg-papel", className)} {...p} />;
}

const ICONOS = { calendario: CalendarClock, check: CircleCheck, pregunta: CircleHelp, doble: CheckCheck, "usuario-x": UserX, x: Ban, repetir: Repeat };

export function IconoEstado({ estado, className }: { estado: Estado; className?: string }) {
  const Icono = ICONOS[ESTADOS[estado].icono as keyof typeof ICONOS];
  return <Icono className={cn("size-3.5 shrink-0", className)} aria-hidden />;
}

export function EtiquetaEstado({ estado, className }: { estado: Estado; className?: string }) {
  const e = ESTADOS[estado];
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium", e.clases, className)}>
      <IconoEstado estado={estado} />{e.texto}
    </span>
  );
}

/** Pacientes de alto valor para la clínica: internacionales y deportistas de alto nivel. Sin marca no pinta nada. */
export function AltoValor({ internacional, deportista, className }: { internacional?: boolean; deportista?: boolean; className?: string }) {
  if (!internacional && !deportista) return null;
  const texto = [internacional && "Internacional", deportista && "Deportista"].filter(Boolean).join(" · ");
  return (
    <span title="Paciente de alto valor: sale primero en las bandejas" className={cn("inline-flex items-center gap-1 rounded-full bg-violet-100 px-2 py-0.5 text-xs font-medium text-violet-950", className)}>
      <Star className="size-3" aria-hidden />{texto}
    </span>
  );
}

/** Quien escribió desde el sitio web y aún no tiene documento: no se le agendan citas presenciales hasta que lo tenga. */
export function Prospecto({ etapa, className }: { etapa?: string; className?: string }) {
  if (etapa !== "prospecto") return null;
  return (
    <span title="Escribió desde el sitio web y aún no tiene documento" className={cn("inline-flex items-center rounded-full bg-sky-100 px-2 py-0.5 text-xs font-medium text-sky-950", className)}>Prospecto</span>
  );
}

/** El estado del paciente (R5): punto de color más su texto. «No contactar» muestra su motivo en lugar del color. */
export function Semaforo({ semaforo, noContactar, className }: { semaforo?: TipoSemaforo | null; noContactar?: MotivoNoContactar | null; className?: string }) {
  if (noContactar) {
    return <span title="La clínica no le escribe ni le llama" className={cn("inline-flex items-center gap-1 rounded-full bg-rose-100 px-2 py-0.5 text-xs font-medium text-rose-900", className)}><Ban className="size-3" aria-hidden />No contactar: {MOTIVOS_NO_CONTACTAR[noContactar]}</span>;
  }
  if (!semaforo) return null;
  const s = SEMAFOROS[semaforo];
  return <span title={s.ayuda} className={cn("inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium", s.clases, className)}><span aria-hidden className={cn("size-2 rounded-full", s.punto)} />{s.texto}</span>;
}

/** Pills diferenciados por segmento de paciente: Internacional, Deportista, ambos o Regular. */
export function EtiquetaSegmento({ internacional, deportista, mostrarRegular = false, className }: {
  internacional?: boolean;
  deportista?: boolean;
  mostrarRegular?: boolean;
  className?: string;
}) {
  if (!internacional && !deportista) {
    if (!mostrarRegular) return null;
    return (
      <span className={cn("inline-flex items-center gap-1 rounded-full border border-zinc-200 bg-zinc-100 px-2 py-0.5 text-xs font-medium text-zinc-700", className)}>
        Regular
      </span>
    );
  }
  return (
    <span className={cn("inline-flex flex-wrap items-center gap-1.5", className)}>
      {internacional && (
        <span
          title="Paciente de alto valor: Internacional"
          className="inline-flex items-center gap-1 rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-xs font-medium text-sky-950"
        >
          <Globe className="size-3 shrink-0" aria-hidden />Internacional
        </span>
      )}
      {deportista && (
        <span
          title="Paciente de alto valor: Deportista"
          className="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2 py-0.5 text-xs font-medium text-teal-950"
        >
          <Award className="size-3 shrink-0" aria-hidden />Deportista
        </span>
      )}
    </span>
  );
}

/** Barra de progreso accesible con cifras tabulares para planes de tratamiento. */
export function BarraProgreso({ atendidas, previstas, porcentaje, compacto = false, etiqueta = "Progreso del tratamiento", className }: {
  atendidas: number;
  previstas: number | null;
  porcentaje?: number | null;
  compacto?: boolean;
  etiqueta?: string;
  className?: string;
}) {
  const pct = porcentaje != null
    ? Math.max(0, Math.min(100, Math.round(porcentaje)))
    : previstas && previstas > 0
      ? Math.max(0, Math.min(100, Math.round((atendidas / previstas) * 100)))
      : null;
  const texto = previstas && previstas > 0
    ? `${atendidas}/${previstas} · ${pct ?? 0}%`
    : `${atendidas} ${atendidas === 1 ? "sesión" : "sesiones"}`;
  const ancho = pct ?? (atendidas > 0 ? 100 : 0);

  return (
    <div className={cn("space-y-1", className)}>
      <div className="flex items-center justify-between gap-2 text-xs text-tinta-suave tabular-nums">
        <span className="font-medium text-tinta">{texto}</span>
        {previstas && previstas > 0 && !compacto && (
          <span>{atendidas === 1 ? "1 atendida" : `${atendidas} atendidas`} de {previstas}</span>
        )}
      </div>
      <div
        role="progressbar"
        aria-label={etiqueta}
        aria-valuemin={0}
        aria-valuemax={previstas && previstas > 0 ? previstas : 100}
        aria-valuenow={previstas && previstas > 0 ? Math.min(atendidas, previstas) : (pct ?? 0)}
        aria-valuetext={previstas && previstas > 0 ? `${atendidas} de ${previstas} sesiones (${pct ?? 0}%)` : texto}
        className={cn("w-full overflow-hidden rounded-full bg-zinc-200", compacto ? "h-1.5" : "h-2")}
      >
        <div
          className={cn("h-full rounded-full transition-all", pct === 100 ? "bg-emerald-700" : "bg-marca")}
          style={{ width: `${ancho}%` }}
        />
      </div>
    </div>
  );
}

const ESTADOS_OPERATIVOS: Record<EstadoOperativo, { texto: string; clases: string; icono: typeof CalendarClock }> = {
  con_cita: { texto: "Con cita", clases: "border-sky-200 bg-sky-50 text-sky-950", icono: CalendarClock },
  en_seguimiento: { texto: "En seguimiento", clases: "border-amber-200 bg-amber-50 text-amber-950", icono: PhoneCall },
  en_riesgo: { texto: "En riesgo", clases: "border-rose-200 bg-rose-50 text-rose-950", icono: AlertTriangle },
  al_dia: { texto: "Al día", clases: "border-emerald-200 bg-emerald-50 text-emerald-950", icono: CircleCheck },
  finalizado: { texto: "Finalizado", clases: "border-zinc-300 bg-zinc-100 text-zinc-800", icono: CheckCheck },
  sin_plan: { texto: "Sin plan", clases: "border-zinc-200 bg-zinc-50 text-zinc-700", icono: Minus },
  baja: { texto: "Sin mensajes", clases: "border-amber-200 bg-amber-50 text-amber-950", icono: BellOff },
};

/** Estado operativo del paciente dentro del directorio. */
export function EtiquetaEstadoOperativo({ estado, className }: { estado: EstadoOperativo; className?: string }) {
  const meta = ESTADOS_OPERATIVOS[estado];
  const Icono = meta.icono;
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium", meta.clases, className)}>
      <Icono className="size-3 shrink-0" aria-hidden />{meta.texto}
    </span>
  );
}

/** Hoja de detalle: panel lateral sobre la vista actual (pantalla completa en celular). */
export function Hoja({ abierta, alCerrar, titulo, descripcion, ancho = "md:max-w-md", children }: {
  abierta: boolean; alCerrar: () => void; titulo: string; descripcion?: string; ancho?: string; children: ReactNode;
}) {
  return (
    <Dialog.Root open={abierta} onOpenChange={(o) => { if (!o) alCerrar(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-black/40" />
        <Dialog.Content aria-describedby={descripcion ? undefined : undefined}
          className={cn("fixed inset-y-0 right-0 z-50 flex w-full flex-col bg-papel shadow-2xl", ancho)}>
          <div className="flex items-start justify-between gap-4 border-b border-linea px-5 py-4">
            <div>
              <Dialog.Title className="text-lg font-semibold">{titulo}</Dialog.Title>
              <Dialog.Description className={descripcion ? "text-sm text-tinta-suave" : "sr-only"}>{descripcion ?? titulo}</Dialog.Description>
            </div>
            <Dialog.Close aria-label="Cerrar" className="rounded-md p-1 hover:bg-zinc-100"><X className="size-5" /></Dialog.Close>
          </div>
          <div className="flex-1 overflow-y-auto px-5 py-4">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** Acción que pide confirmación antes de ejecutarse (envía mensajes al paciente o es difícil de deshacer). */
/** Toda acción que cambia datos pasa por aquí: un clic por error no debe registrar nada. `pregunta` dice a quién y qué
 * afecta (nombre, fecha) y `si` repite la acción en el botón que la ejecuta. */
export function Confirmar({ etiqueta, pregunta, alConfirmar, variante = "secundario", deshabilitado, pequeno, icono, titulo, si = "Sí, continuar" }: {
  etiqueta: string; pregunta: ReactNode; alConfirmar: () => void; variante?: Variante; deshabilitado?: boolean; pequeno?: boolean;
  icono?: ReactNode; titulo?: string; si?: string;
}) {
  return (
    <Dialog.Root>
      <Dialog.Trigger asChild><Boton variante={variante} disabled={deshabilitado} pequeno={pequeno}>{icono}{etiqueta}</Boton></Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[70] bg-black/50" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[71] max-h-[90dvh] w-[calc(100%-2rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-2xl bg-papel p-5 shadow-2xl">
          <Dialog.Title className="text-base font-semibold">{titulo ?? etiqueta}</Dialog.Title>
          <Dialog.Description className="mt-1 text-sm text-tinta-suave">{pregunta}</Dialog.Description>
          <div className="mt-4 flex justify-end gap-2">
            <Dialog.Close asChild><Boton variante="secundario" pequeno>No, volver</Boton></Dialog.Close>
            <Dialog.Close asChild><Boton variante={variante === "secundario" ? "primario" : variante} pequeno onClick={alConfirmar}>{si}</Boton></Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
