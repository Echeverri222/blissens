import { describe, expect, it } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { formatearFaltante } from "@/lib/tiempo";
import type { PacienteDirectorio } from "@/api/tipos";
import { montar } from "@/pruebas/montar";
import { AUX, agenda, directorio, enviadas, registrar, servidor } from "@/pruebas/servidor";
import { BarraProgreso, EtiquetaSegmento } from "@/ui/controles";

const API = "*/api/v1";

const PACIENTES_MUESTRA: PacienteDirectorio[] = [
  {
    id: 101,
    nombres: "Camila",
    apellidos: "Restrepo",
    documento: "10203040",
    celular: "+573001112233",
    acepta_mensajes: true,
    activo: true,
    baja_sistema_en: null,
    etapa: "paciente",
    no_contactar: null,
    semaforo: "verde",
    internacional: true,
    deportista: false,
    segmento: "internacional",
    responsable: null,
    estado_operativo: "con_cita",
    cambios_fecha: 1,
    tratamiento: {
      id: 50,
      tipo: "tratamiento",
      nombre: "Ortodoncia invisible",
      profesional_id: 1,
      profesional: "Dra. Uno",
      estado: "activo",
      sesiones_atendidas: 4,
      sesiones_previstas: 6,
      porcentaje: 67,
      ultima_cita: "2026-11-10",
      proxima_cita: "2026-11-18T14:30:00-05:00",
      dias_sin_cita: null,
    },
    siguiente_etapa: {
      tipo: "proxima_cita",
      etiqueta: "Próxima cita",
      fecha_objetivo: "2026-11-18T14:30:00-05:00",
      faltan_horas: 52,
      faltan_dias: 2,
      atrasado_dias: null,
      etapa_actual: null,
      total_etapas: null,
      caso_id: null,
    },
  },
  {
    id: 102,
    nombres: "Mateo",
    apellidos: "Gómez",
    documento: "50607080",
    celular: "+573104445566",
    acepta_mensajes: true,
    activo: true,
    baja_sistema_en: null,
    etapa: "paciente",
    no_contactar: null,
    semaforo: "verde",
    internacional: false,
    deportista: true,
    segmento: "deportista",
    responsable: null,
    estado_operativo: "en_seguimiento",
    cambios_fecha: 0,
    tratamiento: {
      id: 51,
      tipo: "tratamiento",
      nombre: "Rehabilitación deportiva",
      profesional_id: 2,
      profesional: "Dr. Dos",
      estado: "activo",
      sesiones_atendidas: 2,
      sesiones_previstas: 8,
      porcentaje: 25,
      ultima_cita: "2026-11-01",
      proxima_cita: null,
      dias_sin_cita: 15,
    },
    siguiente_etapa: {
      tipo: "caso_abierto",
      etiqueta: "Seguimiento 2 de 3",
      fecha_objetivo: "2026-11-16T16:30:00-05:00",
      faltan_horas: 6,
      faltan_dias: 0,
      atrasado_dias: null,
      etapa_actual: 2,
      total_etapas: 3,
      caso_id: 88,
    },
  },
  {
    id: 103,
    nombres: "Sofía",
    apellidos: "Lozano",
    documento: "90807060",
    celular: null,
    acepta_mensajes: true,
    activo: true,
    baja_sistema_en: null,
    etapa: "paciente",
    no_contactar: null,
    semaforo: "verde",
    internacional: false,
    deportista: false,
    segmento: "regular",
    responsable: { id: 200, nombre: "Elena Lozano" },
    estado_operativo: "sin_plan",
    cambios_fecha: 0,
    tratamiento: null,
    siguiente_etapa: null,
  },
];

const PACIENTES_BAJA: PacienteDirectorio[] = [
  {
    id: 104,
    nombres: "Carlos",
    apellidos: "Ríos",
    documento: "334455",
    celular: "+573007778899",
    acepta_mensajes: true,
    activo: false,
    baja_sistema_en: "2026-11-15T14:00:00-05:00",
    etapa: "paciente",
    no_contactar: null,
    semaforo: "verde",
    internacional: false,
    deportista: false,
    segmento: "regular",
    responsable: null,
    estado_operativo: "baja",
    cambios_fecha: 0,
    tratamiento: null,
    siguiente_etapa: null,
  },
  {
    id: 105,
    nombres: "Rosa",
    apellidos: "Vega",
    documento: "667788",
    celular: "+573001110000",
    acepta_mensajes: false,
    activo: true,
    baja_sistema_en: null,
    etapa: "paciente",
    no_contactar: null,
    semaforo: "verde",
    internacional: true,
    deportista: false,
    segmento: "internacional",
    responsable: null,
    estado_operativo: "baja",
    cambios_fecha: 0,
    tratamiento: null,
    siguiente_etapa: null,
  },
];

describe("formatearFaltante", () => {
  it("formatea días y horas, horas, menos de una hora, días largos y atrasos", () => {
    expect(formatearFaltante(52, null, null)).toBe("En 2 días y 4 h");
    expect(formatearFaltante(6, null, null)).toBe("En 6 h");
    expect(formatearFaltante(0.4, null, null)).toBe("En menos de 1 h");
    expect(formatearFaltante(null, 12, null)).toBe("En 12 días");
    expect(formatearFaltante(null, null, 5)).toBe("Hace 5 días");
    expect(formatearFaltante(null, null, 1)).toBe("Hace 1 día");
    expect(formatearFaltante(null, null, null)).toBeNull();
  });
});

describe("EtiquetaSegmento y BarraProgreso", () => {
  it("diferencia Internacional, Deportista, ambos y Regular según mostrarRegular", () => {
    const { rerender, container } = render(<EtiquetaSegmento internacional deportista={false} mostrarRegular />);
    expect(screen.getByText("Internacional")).toBeInTheDocument();
    expect(screen.queryByText("Deportista")).not.toBeInTheDocument();
    expect(screen.queryByText("Regular")).not.toBeInTheDocument();

    rerender(<EtiquetaSegmento internacional={false} deportista mostrarRegular />);
    expect(screen.getByText("Deportista")).toBeInTheDocument();
    expect(screen.queryByText("Internacional")).not.toBeInTheDocument();

    rerender(<EtiquetaSegmento internacional deportista mostrarRegular />);
    expect(screen.getByText("Internacional")).toBeInTheDocument();
    expect(screen.getByText("Deportista")).toBeInTheDocument();

    rerender(<EtiquetaSegmento internacional={false} deportista={false} mostrarRegular />);
    expect(screen.getByText("Regular")).toBeInTheDocument();

    rerender(<EtiquetaSegmento internacional={false} deportista={false} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("muestra barra de progreso accesible con porcentaje o sesiones abiertas", () => {
    const { rerender } = render(<BarraProgreso atendidas={3} previstas={6} porcentaje={50} />);
    const bar = screen.getByRole("progressbar");
    expect(bar).toHaveAttribute("aria-valuenow", "3");
    expect(bar).toHaveAttribute("aria-valuemax", "6");
    expect(screen.getByText("3/6 · 50%")).toBeInTheDocument();

    rerender(<BarraProgreso atendidas={2} previstas={null} porcentaje={null} />);
    expect(screen.getByText("2 sesiones")).toBeInTheDocument();
  });
});

describe("directorio de pacientes y creación rápida", () => {
  it("muestra segmentos diferenciados en resultados de BuscarPaciente en Agendar", async () => {
    servidor.use(
      http.get(`${API}/pacientes`, () => HttpResponse.json([
        { id: 1, nombres: "Camila", apellidos: "Restrepo", documento: "1020", celular: "+573001112233", internacional: true, deportista: false },
        { id: 2, nombres: "Mateo", apellidos: "Gómez", documento: "5060", celular: "+573104445566", internacional: false, deportista: true },
        { id: 3, nombres: "Sofía", apellidos: "Lozano", documento: "9080", celular: null, internacional: false, deportista: false },
      ])),
    );
    montar("/agendar", AUX);
    await userEvent.type(await screen.findByLabelText(/Buscar por nombre/), "a");
    await userEvent.click(screen.getByRole("button", { name: "Buscar" }));
    expect(await screen.findByText("Internacional")).toBeInTheDocument();
    expect(screen.getByText("Deportista")).toBeInTheDocument();
    expect(screen.getByText("Regular")).toBeInTheDocument();
  });

  it("en Agendar un dado de baja sale marcado y se reactiva antes de elegirlo", async () => {
    servidor.use(
      http.get(`${API}/pacientes`, () => HttpResponse.json([
        { id: 4, nombres: "Vuelve", apellidos: "Baja", documento: "7070", celular: null, internacional: false, deportista: false, activo: false },
      ])),
      http.post(`${API}/pacientes/4/reactivar`, async ({ request }) => { await registrar(request); return HttpResponse.json({ activo: true, baja_sistema_en: null }); }),
    );
    montar("/agendar", AUX);
    await userEvent.type(await screen.findByLabelText(/Buscar por nombre/), "vuelve");
    await userEvent.click(screen.getByRole("button", { name: "Buscar" }));
    expect(await screen.findByText("Dado de baja")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Reactivar y elegir" }));
    await waitFor(() => expect(enviadas[0]).toMatchObject({ ruta: "/api/v1/pacientes/4/reactivar" }));
  });

  it("lista segmentos con conteos integrados sin redundancias, filtra en memoria sin tocar URL ni localStorage y limpia filtros", async () => {
    const consultas: string[] = [];
    localStorage.clear();
    servidor.use(
      http.get(`${API}/agenda`, () => HttpResponse.json(agenda([]))),
      http.get(`${API}/pacientes/directorio`, ({ request }) => {
        const u = new URL(request.url);
        consultas.push(u.search);
        const seg = u.searchParams.get("segmento");
        const q = u.searchParams.get("q");
        if (q === "inexistente") return HttpResponse.json(directorio([], { resumen: directorio(PACIENTES_MUESTRA).resumen }));
        const filtrados = seg === "deportista" ? PACIENTES_MUESTRA.filter((p) => p.deportista) : PACIENTES_MUESTRA;
        return HttpResponse.json(directorio(filtrados, { total: filtrados.length, total_paginas: 2, resumen: directorio(PACIENTES_MUESTRA).resumen }));
      }),
    );

    montar("/pacientes", AUX);
    const tabla = await screen.findByRole("table", { name: "Directorio de pacientes" });
    expect(within(tabla).getByText("Camila Restrepo")).toBeInTheDocument();
    expect(within(tabla).getByText("Internacional")).toBeInTheDocument();
    expect(within(tabla).getByText("Deportista")).toBeInTheDocument();
    expect(within(tabla).getByText("Regular")).toBeInTheDocument();
    expect(within(tabla).getByText("4/6 · 67%")).toBeInTheDocument();
    expect(within(tabla).getByText("En 2 días y 4 h")).toBeInTheDocument();
    expect(within(tabla).getByText("En 6 h")).toBeInTheDocument();
    // Sin redundancias: sin franja de conteos duplicada ni enlace "Ver ficha" duplicado
    expect(screen.queryByRole("group", { name: "Conteos del directorio" })).not.toBeInTheDocument();
    expect(within(tabla).queryByRole("link", { name: "Ver ficha" })).not.toBeInTheDocument();
    expect(within(tabla).getByRole("link", { name: "Camila Restrepo" })).toHaveAttribute("href", "/pacientes/101");
    // Citas de hoy y mañana compacto en una sola línea cuando está vacío
    const citasHoy = screen.getByRole("region", { name: "Citas de hoy y mañana" });
    expect(within(citasHoy).getByText("Sin citas programadas")).toBeInTheDocument();
    // Desplegable Estado operativo con conteos integrados y sin "Dados de baja"
    const selEstado = screen.getByLabelText("Estado operativo");
    expect(within(selEstado).getByRole("option", { name: "En seguimiento (1)" })).toBeInTheDocument();
    expect(within(selEstado).queryByRole("option", { name: /Dados de baja/ })).not.toBeInTheDocument();

    const grupoSeg = screen.getByRole("group", { name: "Filtrar por segmento" });
    await userEvent.click(within(grupoSeg).getByRole("button", { name: /Deportista\s*1/ }));
    await waitFor(() => expect(consultas.at(-1)).toContain("segmento=deportista"));
    expect(within(screen.getByRole("table", { name: "Directorio de pacientes" })).queryByText("Camila Restrepo")).not.toBeInTheDocument();

    // Búsqueda instantánea con Enter (sin necesidad de botón negro Buscar)
    await userEvent.type(screen.getByLabelText(/Buscar por nombre/), "inexistente{Enter}");
    expect(await screen.findByText("No encontramos pacientes")).toBeInTheDocument();
    expect(window.location.search).toBe("");
    expect(localStorage.length).toBe(0);

    await userEvent.click(screen.getByRole("button", { name: "Limpiar filtros" }));
    await waitFor(() => expect(screen.getByRole("table", { name: "Directorio de pacientes" })).toBeInTheDocument());
    expect(within(screen.getByRole("table", { name: "Directorio de pacientes" })).getByText("Camila Restrepo")).toBeInTheDocument();
  });

  it("permite paginar, cambiar el tamaño de página y gestionar la subsección Dados de baja con reactivación", async () => {
    const consultas: string[] = [];
    const resumenGlobal = directorio([...PACIENTES_MUESTRA, ...PACIENTES_BAJA]).resumen;
    servidor.use(
      http.get(`${API}/pacientes/directorio`, ({ request }) => {
        const u = new URL(request.url);
        consultas.push(u.search);
        const vista = u.searchParams.get("vista") ?? "activos";
        const subtipo = u.searchParams.get("subtipo_baja") ?? "todos";
        const pagina = Number(u.searchParams.get("pagina") ?? "1");
        const porPagina = Number(u.searchParams.get("por_pagina") ?? "15");
        if (vista === "bajas") {
          const items = subtipo === "sistema"
            ? PACIENTES_BAJA.filter((p) => !p.activo)
            : subtipo === "mensajes"
              ? PACIENTES_BAJA.filter((p) => !p.acepta_mensajes)
              : PACIENTES_BAJA;
          return HttpResponse.json(directorio(items, { total: items.length, pagina, por_pagina: porPagina, total_paginas: 1, resumen: resumenGlobal }));
        }
        return HttpResponse.json(directorio(PACIENTES_MUESTRA, {
          total: 40,
          pagina,
          por_pagina: porPagina,
          total_paginas: Math.ceil(40 / porPagina),
          resumen: resumenGlobal,
        }));
      }),
      http.post(`${API}/pacientes/104/reactivar`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ activo: true, baja_sistema_en: null });
      }),
    );

    montar("/pacientes", AUX);
    const navPag = await screen.findByRole("navigation", { name: "Paginación de pacientes" });
    expect(within(navPag).getByText("1 / 3")).toBeInTheDocument();

    await userEvent.click(within(navPag).getByRole("button", { name: "Siguiente" }));
    await waitFor(() => expect(consultas.at(-1)).toContain("pagina=2"));

    await userEvent.selectOptions(within(navPag).getByLabelText("Pacientes por página"), "25");
    await waitFor(() => expect(consultas.at(-1)).toContain("por_pagina=25"));
    expect(consultas.at(-1)).toContain("pagina=1");

    // Cambiar a la subsección Dados de baja
    const tabs = screen.getByRole("tablist", { name: "Secciones de pacientes" });
    await userEvent.click(within(tabs).getByRole("tab", { name: /Dados de baja\s*2/ }));
    await waitFor(() => expect(consultas.at(-1)).toContain("vista=bajas"));

    const tablaBajas = await screen.findByRole("table", { name: "Pacientes dados de baja" });
    expect(within(tablaBajas).getByText("Carlos Ríos")).toBeInTheDocument();
    expect(within(tablaBajas).getByText("Dado de baja del sistema")).toBeInTheDocument();
    expect(within(tablaBajas).getByText("Rosa Vega")).toBeInTheDocument();
    expect(within(tablaBajas).getByText("Sin mensajes automáticos")).toBeInTheDocument();

    // Filtrar por subtipo "Baja del sistema"
    const grupoBaja = screen.getByRole("group", { name: "Filtrar por tipo de baja" });
    await userEvent.click(within(grupoBaja).getByRole("button", { name: /Baja del sistema\s*1/ }));
    await waitFor(() => expect(consultas.at(-1)).toContain("subtipo_baja=sistema"));
    expect(within(screen.getByRole("table", { name: "Pacientes dados de baja" })).queryByText("Rosa Vega")).not.toBeInTheDocument();

    // Reactivar paciente desde la tabla (con confirmación)
    await userEvent.click(within(screen.getByRole("table", { name: "Pacientes dados de baja" })).getByRole("button", { name: "Reactivar" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, reactivar" }));
    await waitFor(() => expect(enviadas[0]).toMatchObject({ metodo: "POST", ruta: "/api/v1/pacientes/104/reactivar" }));
  });

  it("crea un paciente nuevo con marcas de segmento desde la hoja lateral y navega a su ficha", async () => {
    servidor.use(
      http.post(`${API}/pacientes`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ paciente_id: 305 }, { status: 201 });
      }),
      http.get(`${API}/pacientes/305`, () => HttpResponse.json({
        paciente: {
          id: 305, nombres: "Lucía", apellidos: "Méndez", documento: "778899", celular: "+573005554433", correo: null,
          acepta_mensajes: true, internacional: true, deportista: true, segmento_origen: "recepcion",
        },
        familia: { responsable: null, familiares: [], menor: false },
        tratamientos: [], citas: [], historial: [], casos: [], mensajes: [],
      })),
    );
    montar("/pacientes", AUX);
    await userEvent.click(await screen.findByRole("button", { name: /Nuevo paciente/ }));
    const dialogo = await screen.findByRole("dialog");
    await userEvent.type(within(dialogo).getByLabelText("Nombres"), "Lucía");
    await userEvent.type(within(dialogo).getByLabelText("Apellidos"), "Méndez");
    await userEvent.type(within(dialogo).getByLabelText("Documento"), "778899");
    await userEvent.type(within(dialogo).getByLabelText("Celular"), "+573005554433");
    await userEvent.click(within(dialogo).getByRole("checkbox", { name: "Internacional" }));
    await userEvent.click(within(dialogo).getByRole("checkbox", { name: "Deportista de alto nivel" }));
    await userEvent.click(within(dialogo).getByRole("checkbox", { name: /autoriza el tratamiento/ }));
    await userEvent.click(within(dialogo).getByRole("button", { name: "Crear paciente" }));

    await waitFor(() => expect(enviadas[0]).toMatchObject({
      metodo: "POST",
      ruta: "/api/v1/pacientes",
      cuerpo: { nombres: "Lucía", apellidos: "Méndez", documento: "778899", celular: "+573005554433", consentimiento: true, internacional: true, deportista: true },
    }));
    expect(await screen.findByRole("heading", { name: /Lucía Méndez/ })).toBeInTheDocument();
  });
});

describe("ficha del paciente: cabecera, tratamientos y seguimiento", () => {
  const FICHA_CON_TRATAMIENTO = {
    paciente: {
      id: 201,
      nombres: "Andrés",
      apellidos: "Salazar",
      documento: "445566",
      celular: "+573009998877",
      correo: "andres@example.com",
      acepta_mensajes: true,
      internacional: false,
      deportista: false,
      segmento_origen: null,
    },
    familia: { responsable: null, familiares: [], menor: false },
    tratamientos: [
      {
        id: 90,
        tipo: "tratamiento",
        nombre: "Ortodoncia",
        profesional_id: 1,
        profesional: "Dra. Uno",
        estado: "activo",
        sesiones_atendidas: 4,
        sesiones_previstas: 6,
        porcentaje: 67,
        ultima_cita: "2026-11-10",
        proxima_cita: null,
        dias_sin_cita: 6,
        generado_en: "2026-08-01",
        citas_futuras: 1,
        cancelaciones: 1,
        inasistencias: 0,
        siguiente_etapa: {
          tipo: "caso_abierto",
          etiqueta: "Intento de seguimiento",
          fecha_objetivo: "2026-11-16T16:30:00-05:00",
          faltan_horas: 6,
          faltan_dias: 0,
          atrasado_dias: null,
          etapa_actual: 2,
          total_etapas: 3,
          caso_id: 77,
        },
      },
    ],
    citas: [],
    historial: [],
    casos: [
      {
        id: 77,
        tipo: "cancelacion",
        estado: "abierto",
        escalado: true,
        abierto_en: "2026-11-14T09:00:00-05:00",
        cerrado_en: null,
        intentos: [{ numero: 1, canal: "whatsapp", resultado: "sin_respuesta", momento: "2026-11-14T10:00:00-05:00" }],
        proxima_tarea_en: "2026-11-16T16:30:00-05:00",
        faltan_horas: 6,
        etapa_actual: 2,
        total_etapas: 3,
      },
    ],
    mensajes: [],
  };

  it("muestra Regular en cabecera con enlace tel:, refleja cambio optimista al marcar Internacional y muestra tratamientos como pestaña inicial", async () => {
    servidor.use(
      http.get(`${API}/pacientes/201`, () => HttpResponse.json(FICHA_CON_TRATAMIENTO)),
      http.put(`${API}/pacientes/201/segmentos`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ internacional: true, deportista: false, segmento_origen: "recepcion", segmento_marcado_en: "2026-11-16T10:30:00-05:00" });
      }),
    );

    montar("/pacientes/201", AUX);
    const encabezado = await screen.findByRole("heading", { name: /Andrés Salazar/ });
    expect(within(encabezado).getByText("Regular")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /\+573009998877/ })).toHaveAttribute("href", "tel:+573009998877");
    expect(screen.getByRole("tab", { name: "Tratamientos y seguimiento", selected: true })).toBeInTheDocument();

    // Progreso, desglose, stepper, cuenta regresiva y fecha exacta de última cita (sin desfase UTC-5 ni 19:00)
    const panel = screen.getByRole("tabpanel", { name: "Tratamientos y seguimiento" });
    expect(within(panel).getByText("4/6 · 67%")).toBeInTheDocument();
    expect(within(panel).getByText("Etapa 2 de 3")).toBeInTheDocument();
    expect(within(panel).getByText("En 6 h")).toBeInTheDocument();
    expect(within(panel).getByText(/10 de nov/i)).toBeInTheDocument();
    expect(within(panel).queryByText(/9 de nov/i)).not.toBeInTheDocument();
    expect(within(panel).queryByText(/19:00/)).not.toBeInTheDocument();

    // Cambio optimista de segmento en cabecera
    await userEvent.click(screen.getByRole("checkbox", { name: "Internacional" }));
    expect(await within(encabezado).findByText("Internacional")).toBeInTheDocument();
    expect(within(encabezado).queryByText("Regular")).not.toBeInTheDocument();
    await waitFor(() => expect(enviadas[0]).toMatchObject({ metodo: "PUT", ruta: "/api/v1/pacientes/201/segmentos", cuerpo: { internacional: true, deportista: false } }));
  });

  it("permite registrar gestión telefónica, editar plan y crear plan nuevo desde Tratamientos y seguimiento", async () => {
    servidor.use(
      http.get(`${API}/pacientes/201`, () => HttpResponse.json(FICHA_CON_TRATAMIENTO)),
      http.post(`${API}/seguimientos/77/gestion`, async ({ request }) => { await registrar(request); return HttpResponse.json({ ok: true }); }),
      http.put(`${API}/tratamientos/90`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ id: 90, paciente_id: 201, profesional_id: 1, tipo: "tratamiento", sesiones_previstas: 10, estado: "activo", generado_en: "2026-08-01" });
      }),
      http.post(`${API}/pacientes/201/tratamientos`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ id: 91, paciente_id: 201, profesional_id: 2, tipo: "diagnostico", sesiones_previstas: 2, estado: "activo", generado_en: "2026-11-16" }, { status: 201 });
      }),
    );

    montar("/pacientes/201", AUX);
    const panel = await screen.findByRole("tabpanel", { name: "Tratamientos y seguimiento" });

    // Gestión telefónica inline (requiere confirmación)
    await userEvent.click(within(panel).getByRole("button", { name: "Aceptó" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, aceptó" }));
    await waitFor(() => expect(enviadas[0]).toMatchObject({ metodo: "POST", ruta: "/api/v1/seguimientos/77/gestion", cuerpo: { resultado: "acepto", detalle: "Gestión telefónica" } }));

    // Edición de plan: rechaza 0 con mensaje claro y acepta un valor válido
    await userEvent.click(within(panel).getByRole("button", { name: "Editar plan" }));
    const inputSesiones = within(panel).getByLabelText("Sesiones previstas");
    await userEvent.clear(inputSesiones);
    await userEvent.type(inputSesiones, "0");
    await userEvent.click(within(panel).getByRole("button", { name: "Guardar plan" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent(/entre 1 y 200/i);
    expect(enviadas.filter((e) => e.ruta === "/api/v1/tratamientos/90")).toHaveLength(0);

    await userEvent.clear(inputSesiones);
    await userEvent.type(inputSesiones, "10");
    await userEvent.click(within(panel).getByRole("button", { name: "Guardar plan" }));
    await waitFor(() => expect(enviadas.at(-1)).toMatchObject({ metodo: "PUT", ruta: "/api/v1/tratamientos/90", cuerpo: { sesiones_previstas: 10, estado: "activo" } }));

    // Creación de nuevo plan
    await userEvent.click(within(panel).getByRole("button", { name: /Nuevo plan/ }));
    await userEvent.selectOptions(within(panel).getByLabelText("Especialista"), "Dr. Dos");
    await userEvent.selectOptions(within(panel).getByLabelText("Tipo"), "diagnostico");
    await userEvent.type(within(panel).getByLabelText("Sesiones previstas (opcional)"), "2");
    await userEvent.click(within(panel).getByRole("button", { name: "Crear plan" }));
    await waitFor(() => expect(enviadas.at(-1)).toMatchObject({
      metodo: "POST",
      ruta: "/api/v1/pacientes/201/tratamientos",
      cuerpo: { profesional_id: 2, tipo: "diagnostico", sesiones_previstas: 2 },
    }));
  });

  it("muestra familiar responsable cuando no tiene celular y enriquece Seguimientos con cuenta regresiva y llamada inline incluso en estado agotado escalado", async () => {
    servidor.use(
      http.get(`${API}/pacientes/202`, () => HttpResponse.json({
        ...FICHA_CON_TRATAMIENTO,
        paciente: { ...FICHA_CON_TRATAMIENTO.paciente, id: 202, celular: null },
        familia: { responsable: { id: 300, nombre: "Elena Salazar", parentesco: "hijo" }, familiares: [], menor: true },
        casos: [{ ...FICHA_CON_TRATAMIENTO.casos[0], estado: "agotado", escalado: true }],
      })),
      http.post(`${API}/seguimientos/77/gestion`, async ({ request }) => { await registrar(request); return HttpResponse.json({ ok: true }); }),
    );

    montar("/pacientes/202", AUX);
    expect(await screen.findByText(/Sin celular/)).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Elena Salazar" })[0]).toHaveAttribute("href", "/pacientes/300");

    await userEvent.click(screen.getByRole("tab", { name: "Seguimientos" }));
    const panelSeg = screen.getByRole("tabpanel", { name: "Seguimientos" });
    expect(within(panelSeg).getByText("En 6 h")).toBeInTheDocument();
    expect(within(panelSeg).getByText("Etapa 2 de 3")).toBeInTheDocument();
    await userEvent.click(within(panelSeg).getByRole("button", { name: "Sin respuesta" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, no contestó" }));
    await waitFor(() => expect(enviadas[0]).toMatchObject({ metodo: "POST", ruta: "/api/v1/seguimientos/77/gestion", cuerpo: { resultado: "sin_respuesta" } }));
  });

  it("permite dar de baja a un paciente activo y reactivar a uno dado de baja desde la ficha", async () => {
    servidor.use(
      http.get(`${API}/pacientes/201`, () => HttpResponse.json({
        ...FICHA_CON_TRATAMIENTO,
        paciente: { ...FICHA_CON_TRATAMIENTO.paciente, activo: true, baja_sistema_en: null },
      })),
      http.post(`${API}/pacientes/201/baja`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ activo: false, baja_sistema_en: "2026-11-16T10:30:00-05:00" });
      }),
    );

    const { unmount } = montar("/pacientes/201", AUX);
    await userEvent.click(await screen.findByRole("button", { name: "Dar de baja" }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, dar de baja" }));
    await waitFor(() => expect(enviadas[0]).toMatchObject({ metodo: "POST", ruta: "/api/v1/pacientes/201/baja" }));
    unmount();

    servidor.use(
      http.get(`${API}/pacientes/203`, () => HttpResponse.json({
        ...FICHA_CON_TRATAMIENTO,
        paciente: { ...FICHA_CON_TRATAMIENTO.paciente, id: 203, activo: false, baja_sistema_en: "2026-11-15T14:00:00-05:00" },
      })),
      http.post(`${API}/pacientes/203/reactivar`, async ({ request }) => {
        await registrar(request);
        return HttpResponse.json({ activo: true, baja_sistema_en: null });
      }),
    );

    montar("/pacientes/203", AUX);
    expect(await screen.findByText(/Paciente dado de baja del sistema/)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Agendar cita" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Reactivar paciente/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Sí, reactivar" }));
    await waitFor(() => expect(enviadas[0]).toMatchObject({ metodo: "POST", ruta: "/api/v1/pacientes/203/reactivar" }));
  });
});
