# Checklist — NairaDL

**Plataforma:** `NairaDL` · **Ruta:** `TO DESKTOP APP SALES WEB/NairaDL`

**Estado medido:** **55 %** (desarrollo) · Puertos: no declarados (sin `start_<n>.ps1` ni `APP_PORT`)

Generado por `_tools/generar_checklists.py` el 2026-11-29, a partir de la misma
auditoria que `_tools/auditar_estado.py`. Mide **presencia de artefactos**, no
calidad: un `tests/` vacio marca `[x]` igual que una suite completa. Reejecuta
la auditoria tras cada avance para actualizar el porcentaje.

Referencia de tareas comunes: `NO DOMAIN/_CHECKLIST_COMUN.md`.

## Bloques

- [x] **Control de versiones** (peso 10) — `git init` + remoto configurado; `.gitignore` canonico; working tree limpio.
- [ ] **Documentacion** (peso 10) — README que responde: que es, para quien, como se ejecuta, que depende.
- [x] **Dependencias** (peso 10) — `requirements.txt`/`package.json` con versiones acotadas (`>=x,<y`).
- [x] **Ejecutabilidad** (peso 15) — Punto de entrada (`manage.py`, `main.py`, `app.py`) que arranca la app.
- [x] **Tests** (peso 15) — Suite que corre con un comando documentado (`pytest` / `manage.py test`).
- [x] **Configuracion por entorno** (peso 10) — `.env.example` documentado; cero secretos en codigo; `.env` fuera del indice.
- [ ] **Legal / RGPD** (peso 10) — `legal/` o documentos legales versionados (RGPD si hay usuarios).
- [ ] **Internacionalizacion** (peso 10) — `i18n_support/` + `locale/` con `.po`/`.mo` por idioma (5 idiomas).
- [ ] **Seguridad y endurecimiento** (peso 10) — Endurecimiento en `settings`/servidor: CSP, HSTS, cookies seguras, axes.
- [ ] **Despliegue** (peso 10) — `Dockerfile` + compose + nginx o guion de despliegue documentado.

## Resumen

- Bloques conseguidos: **5/10**
- Bloques pendientes: **5/10**
- Pendientes: documentacion, legal, i18n, seguridad, despliegue

## Tareas transversales (si aplican)

- [ ] Sin `db.sqlite3` ni volcados `.sql` versionados.
- [ ] Sin zips ni binarios grandes versionados (`*.zip`, ffmpeg...).
- [ ] Sin ficheros temporales en la raiz (`_tmp_*`, nombres corruptos).
- [ ] Backup definido segun `DOCS/POLITICA_BACKUPS.md` (BD+media+config; prueba de restauracion < 45 dias).
- [ ] Bump de `version.json` y entrada en `CHANGELOG.md` al cerrar el bloque.

---

Documento generado y verificable; no editar a mano (se regenera desde la
auditoria). Para cambios de alcance o plantilla, edita `_tools/generar_checklists.py`.
