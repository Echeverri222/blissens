import { useState, type ChangeEvent, type FormEvent } from "react";
import { api, ApiError } from "@/api/cliente";
import { useAccion } from "@/api/consultas";
import { Boton, Casilla, Entrada, Hoja } from "@/ui/controles";
import { Aviso } from "@/ui/vistas";

const INICIAL = {
  nombres: "",
  apellidos: "",
  documento: "",
  celular: "",
  consentimiento: false,
  internacional: false,
  deportista: false,
};

/** Hoja lateral para registrar un paciente nuevo desde el directorio y abrir su ficha. */
export function NuevoPacienteHoja({ abierta, alCerrar, alCrear }: {
  abierta: boolean;
  alCerrar: () => void;
  alCrear: (pacienteId: number) => void;
}) {
  const [v, setV] = useState(INICIAL);
  const m = useAccion(api.pacientes.crear, {
    ok: "Paciente creado",
    alExito: (r) => {
      setV(INICIAL);
      alCerrar();
      alCrear(r.paciente_id);
    },
  });

  const set = (k: keyof typeof INICIAL) => (e: ChangeEvent<HTMLInputElement>) => {
    setV((prev) => ({ ...prev, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  };

  const enviar = (e: FormEvent) => {
    e.preventDefault();
    m.mutate({
      nombres: v.nombres.trim(),
      apellidos: v.apellidos.trim(),
      documento: v.documento.trim(),
      celular: v.celular.trim(),
      consentimiento: v.consentimiento,
      internacional: v.internacional,
      deportista: v.deportista,
    });
  };

  const cerrar = () => {
    m.reset();
    alCerrar();
  };

  return (
    <Hoja
      abierta={abierta}
      alCerrar={cerrar}
      titulo="Nuevo paciente"
      descripcion="Registra los datos básicos, el segmento de atención y el consentimiento del paciente."
      ancho="md:max-w-lg"
    >
      <form onSubmit={enviar} className="space-y-5" aria-label="Formulario de nuevo paciente">
        {m.error instanceof ApiError && <Aviso>{m.error.mensaje}</Aviso>}

        <div className="grid gap-3 sm:grid-cols-2">
          <Entrada etiqueta="Nombres" value={v.nombres} onChange={set("nombres")} required autoFocus />
          <Entrada etiqueta="Apellidos" value={v.apellidos} onChange={set("apellidos")} />
          <Entrada etiqueta="Documento" inputMode="numeric" value={v.documento} onChange={set("documento")} required />
          <Entrada etiqueta="Celular" inputMode="tel" value={v.celular} onChange={set("celular")} required />
        </div>

        <fieldset className="space-y-2.5 rounded-[var(--radius-control)] border border-linea bg-fondo/60 p-3.5">
          <legend className="px-1 text-xs font-medium uppercase tracking-wider text-tinta-suave">Segmento de atención</legend>
          <p className="text-xs text-tinta-suave">Opcional. Los pacientes internacionales y deportistas salen primero en seguimientos.</p>
          <div className="flex flex-wrap gap-x-5 gap-y-2">
            <Casilla etiqueta="Internacional" checked={v.internacional} onChange={set("internacional")} />
            <Casilla etiqueta="Deportista de alto nivel" checked={v.deportista} onChange={set("deportista")} />
          </div>
        </fieldset>

        <div className="rounded-[var(--radius-control)] border border-linea p-3.5">
          <Casilla
            etiqueta="El paciente autoriza el tratamiento de sus datos y recibir mensajes de la clínica"
            checked={v.consentimiento}
            onChange={set("consentimiento")}
          />
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-linea pt-4">
          <Boton variante="secundario" onClick={cerrar} disabled={m.isPending}>Cancelar</Boton>
          <Boton type="submit" disabled={m.isPending}>Crear paciente</Boton>
        </div>
      </form>
    </Hoja>
  );
}
