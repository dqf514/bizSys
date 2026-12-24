# Repository Guidelines

## Project Structure & Module Organization

`bizSys` is a pnpm workspace monorepo: Python backend, Vue frontend.

- `backend/` — FastAPI + SQLAlchemy 2 (sync). One-off demo/backfill scripts live in `backend/scripts/oneoff/` and require explicit `--yes-oneoff` confirmation (guarded by `oneoff_guard.py`). Each domain in `app/modules/<domain>/` follows the quartet `models.py`, `schemas.py`, `service.py`, `router.py`; shared code in `app/core/`, migrations in `alembic/versions/`, seeds in `app/seeds/`.
- `frontend/` — single-package Vue 3 + TypeScript app (ADR-0003). Domains in `src/modules/<domain>/{pages,components}/`; API clients in `src/api/`, shared UI in `src/components/`, locales in `src/locales/{zh-CN,en-US}/`.
- `docs/` — API contract and ADRs; keep `docs/api-contract.md` in sync with backend changes. `docs/roadmap-2026-11.md` holds the batch plan for the 2026-11 requirement list (CSV item numbers, dependencies, deliverables) and the fixed path for onboarding a new module.
- `desktop/` — Electron Windows thin client (`@bizsys/desktop`): main process starts a loopback HTTP server serving `frontend/dist` (SPA fallback) and streaming-proxying `/api` to the configured central server URL; per-server `session.partition` isolates tokens. Main/preload are TypeScript bundled to CJS by esbuild; tests use `node:test` against `dist-test`.
- `deploy/` — Docker Compose, Dockerfiles, nginx config.

## Build, Test, and Development Commands

Root scripts proxy to `frontend` (pnpm 11, Node 24).

- `pnpm install` — install workspace dependencies.
- `pnpm dev` — Vite on `http://localhost:5173`; `/api` proxies to `:8000`.
- `pnpm build` — `clean:dist` (wipes `dist` first), token build, i18n check, literal scan, color scan, `vue-tsc`, Vite build.
- `pnpm lint` / `pnpm typecheck` / `pnpm test` — ESLint (`--max-warnings 0`), `vue-tsc`, Vitest (jsdom).
- `pnpm i18n:check` — assert `zh-CN` and `en-US` key sets match.
- `pnpm scan:literal` — find hardcoded CJK literals; `--strict` fails the build.
- `pnpm scan:colors` — find hardcoded hex colors outside tokens/allowlist; fails the build.
- `pnpm token:build` — regenerate `src/styles/tokens.css` from `src/styles/tokens/*.tokens.json`.
- `pnpm element:sync` / `pnpm element:check` — scan `.vue` templates and regenerate / verify `src/plugins/element-plus.ts` (never edit that file by hand).

Desktop (`desktop/`): `pnpm --filter @bizsys/desktop test` (unit + loopback proxy tests), `pnpm --filter @bizsys/desktop typecheck`, `pnpm --filter @bizsys/desktop build`. CI workflow `.github/workflows/desktop.yml` (Windows runner) runs real Electron Playwright smoke and builds NSIS `bizSys-Client-Setup.exe`.

Backend (`uv`, Python 3.13), from `backend/`: `uv sync`, `uv run alembic upgrade head`, `uv run python -m app.seeds.init_data`, `uv run uvicorn app.main:app --port 8000`, `uv run ruff check app tests`, `uv run pytest -q`.

## Coding Style & Naming Conventions

Frontend: Prettier (`semi: false`, `singleQuote`, `printWidth: 100`, `trailingComma: all`, LF) with ESLint flat config (`typescript-eslint`, `eslint-plugin-vue`). PascalCase `.vue` components using `defineOptions({ name: '...' })`; camelCase variables; `useXxx` composables; kebab-case CSS classes.

Backend: Ruff, `line-length = 120`, `py313`, rules `E,F,I,UP,B`, `app` first-party. Prefer `Annotated`/`Depends` over call-time defaults.

Two rules CI enforces:

1. **No hardcoded UI strings.** Use `t('domain.key')`; add keys to both `zh-CN` and `en-US`.
2. **No hardcoded colors.** Use `--bs-*` tokens — edit `src/styles/tokens/*.tokens.json`, then `pnpm token:build`.
3. **New `el-*` tags.** Run `pnpm element:sync` so the component and its styles are globally registered; CI fails `pnpm element:check` otherwise.

## UI Consistency Rules

- **Page layout & width**: there is one page skeleton — `src/styles/page.css` (`.bs-page` family) plus the `layout` tokens in `base.tokens.json`. Every page root uses `.bs-page` (16px padding, `--bs-color-bg-app` background) plus one of `--fill` / `--scroll`; page roots are always full width (there is no `--narrow` modifier); narrow a **form column** on the form itself with `--bs-layout-form-max-width` / `--bs-layout-field-max-width`. Never hand-write page padding, `max-width`, or drawer/dialog widths — use `--bs-layout-content-padding`, `--bs-layout-content-max-width`, `--bs-layout-form-max-width`, `--bs-layout-field-max-width`, and the 5 `--bs-layout-drawer-*` / `--bs-layout-dialog-*` buckets. `.bs-page` must not carry `min-height: 100%`: the list pages' `height:100%` chain feeds `el-table`'s `height="100%"`, and breaking it collapses the table to zero height. Don't change a page's scroll model (table-internal / page / `tab-content`). Page titles come from the shared `PageHeader` component, not per-page CSS.
- **Search**: every server-paginated list page must have a `SearchBar` with a keyword field (`q`); add `q` support to the backend list endpoint when missing (follow the existing `filters` pattern). Small client-side full lists get at least a local keyword filter input. Tree tables (menus/depts) are exempt.
- **Tables fill the content area**: `el-table` stretches only the columns **without** a numeric `width` (EP: `flexColumns = columns.filter(c => !isNumber(c.width))`). If every column has a fixed `width`, the table width collapses to the sum of the fixed widths and the content area keeps a large empty gutter on the right. Keep at least one flexible column per table (`min-width` instead of `width`); `ListTable.vue` enforces this automatically (it converts the last fixed column into a flexible one), but raw `<el-table>` blocks must do it themselves.
- **StatusTabs**: every tab shows a count, including `all`; add a backend `…/counts` endpoint when missing (follow `task counts`). The `all` tab is always leftmost.
- **List entry & view form (mandatory since 0.73.0 — baseline requirement for new features)**: on data-list pages ① the **first column is the entry** — the title/doc-no/name column renders as a link that opens the record view (LedgerPage: `doc-no-prop`; page-level: named column slot); ② record view is **always a right-side drawer** (`el-drawer` + `--bs-layout-drawer-*` tokens), never a centered `el-dialog` (dialogs are reserved for lightweight confirms / small forms); ③ the drawer lays out the record's **related content as tabs** (count badge per tab, lazy-loaded per tab, permission-gated tabs hidden), with `DangerZone` in the `#footer`. Reference: `crm/components/CustomerDetailDrawer.vue` (procurement / contracts / tasks / settlements / contacts / attachments / portal accounts). The shared `LedgerPage.vue` (ledger九件套) uses the drawer form. Exception: objects with a complex orchestration page (contract / task / feedback — `ObjectPageHeader` paradigm) may link the first column to the detail route. See `frontend/DESIGN.md` 「列表查看统一范式」.
- **Close / back / footer buttons**: drawers and dialogs use the built-in top-right `X` only — no duplicate custom close buttons. Page-level back uses the shared `BackButton` (`src/components/common/BackButton.vue`) placed top-right. Exception: complex object orchestration pages using `ObjectPageHeader` (`back-to` prop) render `BackButton` on the **left of the title area** — do not add a second top-right back button on those pages. Dialog/drawer footer buttons: secondary actions left, primary action right.
- **Navigation**: the side nav is **Workbench + the business zones + the pinned system-admin zone** (业务中心 / 库存与资产 / 模型中心 / 经营与协同 / 流程与人事 / 访客与安全; since 0.71.0 the former 行政人事 zone is merged into 流程与人事 (OaSystem, key `menu.workflowHr`) — its HR pages moved there and the HrSystem directory is retired; since 0.59.4 the former 生产资源 and 销售中心 zones are retired — their pages moved into 业务中心 and 库存与资产). The system-admin zone is pinned to a fixed bottom entry in the side nav (icon + label, visible only with at least one permitted admin menu; clicking opens a **mega menu** since 0.74.0 — a large popover with every admin group laid out flat as columns, all items visible at once, replacing the old one-group-at-a-time accordion; width auto-sizes per group count, the group containing the current route gets a primary-colored title; `usePopoverA11y` Esc / arrow-key / focus-return behavior is unchanged). The collapse/expand toggle sits in the same bottom toolbar — never top-left. Expanded mode renders the zones as an **accordion**: only Workbench + the zone headers + the one open zone are shown; a zone header is a button (caret, item-count badge, `aria-expanded`) and clicking it opens that zone (clicking it again collapses everything). The open zone is remembered in `localStorage['bs.navZoneOpen']` (zone id, `'none'` = all collapsed) and is **not** switched automatically on route change — it is only re-located when the remembered zone no longer exists. Collapsed mode (64px) is an **icon rail** (Workbench + one icon per zone, no scrolling); hovering/focusing a zone icon opens an `ElPopover` flyout (`placement="right-start"`, `popper-class="nav-zone-flyout"`) listing that zone's groups and items — use `ElPopover`, never a hand-rolled absolute layer, because `.app-shell` / `.side-nav` are `overflow: hidden` and would clip it. Collapsed mode shows icons only (native `title` tooltip for names); the system-admin entry stays icon-only and its popover still works. Nav-zone sorting lives in `NavSortDialog`, reachable from the TopBar avatar menu (which also hosts appearance/language). The menu tree itself is **backend data** (`app/seeds/init_data.py::MENU_TREE`): the seed matches rows by `name` and syncs `title_key/path/component_key/icon/permission/menu_type` but does **not** rewrite `parent_id`/`sort` — structural moves need `uv run python scripts/migrate_nav_zones.py` (idempotent). One permission code may back only one menu; duplicates silently shadow each other.
- **Command palette** (`Ctrl`/`Cmd`+`K`): menu hits are indexed per zone, so searching a zone name lists every page inside it; entries are labelled `zone / page`.
- **Mobile shell** (<768px, `useIsMobile`): side nav collapses into a hamburger drawer (`MobileNavDrawer`, same zone/menu data and permission filtering); zone headers are collapsible there too and share the same `bs.navZoneOpen` state as the desktop nav; the right context panel becomes a floating button + right drawer; the status bar is hidden. A persistent bottom `MobileDock` shows an enlarged center Workbench button plus 4 user-customizable shortcuts (long-press the dock or the avatar-menu "Dock Shortcuts" entry opens `DockSettingsDialog`; selection persists in user prefs key `dockShortcuts` via `useDock.ts`, permission-filtered with defaults todo/tasks/contracts/OA-apply). Global overlay overrides live in `src/styles/mobile.css`.
- **Unsaved guards**: route forms/dialogs without local draft autosave use `useDirtyGuard` (`src/composables/useDirtyGuard.ts`); call `markClean()` after initial load and after save. Forms with localStorage draft recovery (OA `ApplyForm`, `OaFormPanel`) do not add duplicate prompts.
- **Motion**: durations/easing come from `motion` tokens in `base.tokens.json` (`--bs-motion-fast/base/slow/enter/exit`, `--bs-motion-curve`) — never hardcode ms or cubic-bezier values in components. Page enters, drawers, dialogs and popovers reference these tokens, and exits are always faster than enters (`--bs-motion-exit` < `--bs-motion-enter`); `src/styles/motion.css` applies the exit compression to EP overlay leave transitions. Keep motion restrained (fade/short translate only) and do not remove existing animations wholesale. `prefers-reduced-motion` must disable non-essential animation globally — `motion.css` carries the kill switch, so new animations must use the tokens and must never rely on motion alone to convey state.

## Testing Guidelines

Backend tests in `backend/tests/test_*.py` (pytest). `conftest.py` creates and seeds an isolated `bizsys_test` database — never point tests at the dev DB. Frontend tests are Vitest files colocated with source, named `*.test.ts`. Add a test per bug fix and per new API path.

## Commit & Pull Request Guidelines

Conventional Commits with a Chinese subject: `feat(oa): OA 前端 + 统一流程设计`, `fix(router): 发版后首次打开空白页自愈`, `docs:`, `chore:`. Common scopes: `admin`, `oa`, `flow`, `contract`, `finance`, `frontend`, `scripts`, `layout`. Bodies use short bullets and end with the verification result, e.g. `测试 100 全绿`.

PRs summarize the change, note new Alembic migrations or seed data, list commands run, and include screenshots for UI changes.

## Security & Configuration Tips

Copy `backend/.env.example` to `backend/.env`; never commit it. Replace `JWT_SECRET` and DB credentials before production. Uploads stay in `backend/uploads/` (gitignored). Permission codes follow `module:resource:action` — enforce server-side and log privileged operations to `sys_audit_log`.
