-- Baja lógica reversible de pacientes del sistema (sin borrar historial ni citas).
alter table paciente add column activo boolean not null default true;
alter table paciente add column baja_sistema_en timestamptz;
alter table paciente add column baja_sistema_por bigint references usuario(id) on delete set null;
