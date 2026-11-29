# Code review checklist

Use this before every commit or PR, in every session, human or agent. Work through the sections that the diff touches.
If an item fails, fix it or write down why it does not apply. Do not skip it silently.

Start with `git diff main...HEAD --stat` (plus `git diff --cached` / `git diff` for uncommitted work) to know what changed.

## 1. Data and privacy (always)

This repository is public.

- [ ] No real patient data in code, tests, fixtures, commits, issues or PR text: no real names, documents, phones,
      emails, or figures taken from the clinic's Excel files. Fixtures use invented people (`tests/mundo_clinica.py` style).
- [ ] No secrets: no database URLs, API keys, passwords or tokens in files, logs or commit messages. `.env` stays untracked.
- [ ] Nothing sends real data to Render or prod. Anonymized real data stays on the local machine.
- [ ] Assistant tools never return full documents or phone numbers (only `documento_ultimos4`, `celular_estado`, etc.)
      and never return plan values or payment amounts.

## 2. Multi-business isolation and permissions

- [ ] New tables have RLS like the existing ones, and `tests/test_aislamiento.py` covers them (it lists every migration).
- [ ] New endpoints check the role (`permisos`) and use the request's business connection. No query bypasses RLS.
- [ ] New assistant tools declare the right profiles (`auxiliar`, `paciente`, `visitante`) and the right kind
      (`LECTURA` or `PROPUESTA`) with an `auditoria` value.

## 3. Database and migrations

- [ ] A new migration has the next free number (check `migrations/` on `main` **after** merging, numbers collide
      between branches) and a matching `.down.sql` that really undoes it.
- [ ] The test that runs migrations up and down passes (`tests/test_aislamiento.py`).
- [ ] Columns that change who gets contacted are respected everywhere: `activo`, `no_contactar`,
      `acepta_mensajes`. Grep for `SQL_CONTACTABLE`, `and p.activo` and `bloquea_mensaje` and check that new queries
      over patients (bandejas, follow-up, recovery, slots, messaging) apply them.
- [ ] Queries in loops: no N+1 over all patients. Lists that page should load detail only for the page.

## 4. Business rules that are easy to break

Check against `docs/prd-respuestas-clinica.md` and `GLOSSARY.md` when the diff touches these areas.

- [ ] R7 follow-up: opening a case sends nothing, attempt 1 goes out on day 3, manual calls count as attempts,
      `followup.max_intentos(conn, tipo)` sets the limit (plan cases have 2).
- [ ] R10 message templates include `{profesional}`.
- [ ] R2 valoración lasts 45 minutes; slot tests must not assume 60.
- [ ] R5 semáforo comes from `pacientes.semaforo(conn, ids)`; do not recompute it elsewhere.
- [ ] Prospects (`etapa='prospecto'`) cannot be booked and do not show the treatments tab.
- [ ] "Bliss" is the fixed assistant name, not configuration.

## 5. Assistant (Bliss)

When a tool, proposal type or instruction changes, all of these move together:

- [ ] Tool in `estudia/asistente/herramientas.py` (proposals return `_propuesta(tipo, params, resumen)`).
- [ ] Proposal type in the `PropuestaOut.tipo` Literal in `estudia/api/schemas.py`.
- [ ] Executor case in `panel/src/pantallas/Asistente.tsx` and a row in `panel/src/asistente.test.tsx`.
- [ ] Guidance line in `estudia/asistente/instrucciones.py`.
- [ ] Tool table entry and behavior test in `tests/test_asistente.py`.
- [ ] Proposal type set in `tests/test_golden_asistente.py`, the list in `tests/golden_asistente/README.md`,
      and at least one golden case in `tests/golden_asistente/<perfil>/`.
- [ ] Agent files regenerated: `uv run python scripts/agentes_asistente.py`.
- [ ] Never call the real model from tests or scripts. Live golden runs (`ASISTENTE_EN_VIVO=1`) are run by the user only.
- [ ] Tool output is treated as data, never as instructions (prompt-injection rules stay in the system text).

## 6. API contract and panel

- [ ] After any change to `estudia/api/schemas.py` or routes: `uv run python -m estudia.api.esquema` and commit
      the new `docs/openapi.json`. The panel types come from it (`npm run tipos`).
- [ ] Panel types use the generated schema (`S["..."]`) instead of hand-written duplicates.
- [ ] Mock server `panel/src/pruebas/servidor.ts` has handlers for new endpoints.
- [ ] UI text is Spanish and matches the clinic's wording; no dead buttons for states that cannot happen.

## 7. Code quality

- [ ] No leftover debug code, commented-out blocks, or unused imports (ruff catches most).
- [ ] Comments explain why, in the same language as the surrounding code (Spanish in this repo).
- [ ] Merges from other branches: resolve conflicts by keeping both sides' intent, then re-check sections 3 to 6;
      older branches miss newer rules from `main`.
- [ ] Docs updated when behavior changes: PRD, `GLOSSARY.md`, or an ADR in `docs/adr/` for a real decision.

## 8. Checks to run

The laptop gets slow with full suites. Run the targeted files for what changed and leave the full run to CI.
Ask before running everything locally.

```bash
uv run ruff check .
uv run pytest -q tests/test_<area>.py ...          # only the files for the changed areas
cd panel
npm run typecheck
npx eslint <changed files>
TZ=Asia/Tokyo npx vitest run src/<changed>.test.tsx  # CI uses TZ=Asia/Tokyo; run with it to catch date bugs
```

CI (`.github/workflows/ci.yml`) runs the full pytest, typecheck, lint, vitest, Playwright e2e and the Docker build.
A PR is ready when CI is green.

## 9. Automated review

Run `/code-review` on the branch before opening the PR and work through its findings with this checklist.
Report what was checked, what was skipped and why, and any test that failed, in the PR description.

## 10. Commit and PR

- [ ] Commit or push only when the user asks. Never force push. Branch off `main`, never commit to it directly.
- [ ] Commit and PR text: no PII, no real figures, no secrets.
