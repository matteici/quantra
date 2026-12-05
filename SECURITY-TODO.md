# Security to-do list

Findings from the security review of 0.13.0 (2026-12-05), plus the hardening
of traffic between services and the database. Work through them by priority.
Tick an item only when its "Done when" check passes.

Legend: **P1** fix first · **P2** next · **P3** hardening / housekeeping.

---

## P1

### [ ] S1. Stop cross-site reads and the auth bypass on market_data (`/_md/`)
- **Problem:** `market_data` sets `allow_origins=["*"]` and has no auth or Host
  check. nginx proxies `/_md/` to it, so any web page the user visits can read
  the series catalogue and history (including user-imported series) from
  `127.0.0.1:5173/_md/...`. With `AUTH_MODE=api_key`, `/_md/` skips the API key.
- **Where:** `backend/services/market_data/src/quantra_market_data/app.py:55-60`,
  `frontend/docker/nginx.conf` (`location /_md/`).
- **Do:**
  - Remove `CORSMiddleware` from market_data, or gate it behind a dev-only
    setting as the orchestrator does.
  - Add the orchestrator's Host allowlist (`host_is_allowed`) to market_data,
    and pass `$http_host` from nginx.
  - In `api_key` mode, require auth on `/_md/`: either an nginx `auth_request`
    to the orchestrator, or proxy the md reads through the orchestrator.
- **Done when:** a request with `Origin: https://evil.example` to `/_md/catalog/series`
  gets no `Access-Control-Allow-Origin` header; a rebinding-style `Host` gets
  403; in `api_key` mode `/_md/*` without a key gets 401; there are tests for each.

### [ ] S2. Make Postgres unreachable from outside the host machine
- **Problem:** `docker-compose.dev.yml` publishes Postgres on `${BIND_ADDR}`,
  the same variable that controls the portal and API. Setting
  `BIND_ADDR=0.0.0.0` to share the portal also puts Postgres, with its public
  default passwords, on the network. The engine (50051) and market_data (8082)
  are published the same way.
- **Where:** `docker-compose.dev.yml`, `docs/development.md`, `.env.example`.
- **Do:**
  - Bind the dev ports for postgres, the engine and market_data to a hard-coded
    `127.0.0.1`, never `${BIND_ADDR}`. If a separate variable is ever needed,
    use `DEV_BIND_ADDR`, which defaults to `127.0.0.1` and is documented as
    loopback-only.
  - Make sure neither the root compose nor `deploy/docker-compose.release.yml`
    publishes 5432 (true today; add a CI check so it stays true).
  - Add a CI check (extend `.github/scripts/check-compose-parity.py` or a new
    script) that fails if any `postgres` port mapping is not `127.0.0.1:`.
  - Keep `POSTGRES_HOST_AUTH_METHOD` unset (scram), and never `trust`; add this
    to the same CI check.
- **Done when:** with `BIND_ADDR=0.0.0.0` and the dev override, `ss -ltn` on
  the host shows 5432/50051/8082 on `127.0.0.1` only, and the CI check fails
  on a mapping like `0.0.0.0:5432:5432`.

### [ ] S3. Upgrade the frontend's vulnerable production dependencies
- **Problem:** npm audit (production dependencies): echarts <6.1.0 (XSS),
  react-router / react-router-dom (open redirect), plotly.js → maplibre-gl
  (critical XSS), probe-image-size, protocol-buffers-schema.
- **Where:** `frontend/package.json`, `frontend/package-lock.json`.
- **Do:** upgrade echarts to ≥ 6.1.0, react-router-dom to the latest 6.x, and
  plotly.js / react-plotly.js; re-run `npm audit --omit=dev`.
- **Done when:** `npm audit --omit=dev` reports 0 high/critical, and lint,
  typecheck, vitest and build pass.

---

## P2: traffic between services

### [ ] S4. Split the flat Docker network into segments
- **Problem:** every container sits on one bridge network (`quantra-net`), so
  each one can reach Postgres, the engine and market_data, and the network has
  internet egress. This includes ofelia (which holds the Docker socket) and
  the internet-facing ingesters.
- **Where:** `docker-compose.yml`, `deploy/docker-compose.release.yml`.
- **Do:** define networks along these lines:
  - `edge`: portal, orchestrator (the published ports).
  - `backend` (`internal: true`, no egress): postgres, quantra-engine,
    market_data, orchestrator, runner, migrate, seeds, eod jobs.
  - `egress`: the md ingesters only (they need the internet and Postgres, so
    they join `backend` + `egress`).
  - ofelia: only on a network shared with the socket proxy (see S6).
  - Postgres, the engine and market_data must not be on `edge` or `egress`.
- **Done when:** from the portal container, `postgres:5432` and
  `quantra-engine:50051` are unreachable; from the engine container, the
  internet is unreachable; the full stack and the nightly e2e still pass.
  Update the compose parity check for the release file.

### [ ] S5. Authenticate traffic between services
- **Problem:** orchestrator → engine uses plaintext gRPC with no credentials
  (`engine/grpc_backend.py`, `runs/engine_batch.py`), and orchestrator →
  market_data uses HTTP with no credentials (`md/client.py`). Any container on
  the network can call the engine or market_data directly.
- **Do:**
  - First, rely on S4 (an internal network that only these services join).
  - Then add a shared service token (generated by `install.sh`, sent as a
    header, checked by market_data, compared in constant time).
  - Engine: ask upstream (`docs/engine-requests.md`) for a token or mTLS
    option; until then, keep it reachable only on `backend`.
- **Done when:** market_data rejects calls without the service token, and the
  engine is reachable only from the orchestrator and runner.

### [ ] S6. Take the raw Docker socket away from ofelia
- **Problem:** `docker-compose.yml:493` mounts `/var/run/docker.sock`. The
  `:ro` flag does not restrict the Docker API, so whoever controls that
  container controls the host.
- **Do:** put a socket proxy (e.g. `tecnativa/docker-socket-proxy`, pinned by
  digest) in front of the socket, allowing only `CONTAINERS`, `POST` and
  `EXEC` as ofelia's `job-run` needs, on its own internal network. Or move the
  schedule to host cron / systemd timers that run `docker compose run`.
- **Done when:** no service mounts `docker.sock` directly, and the scheduled
  jobs still fire.

### [ ] S7. Generate database passwords; never ship the defaults
- **Problem:** the defaults are public (`quantra`/`quantra`, `app_rw`/`app_rw`,
  etc.) in `.env.example`, `deploy/.env.example` and the compose fallbacks
  (`${POSTGRES_PASSWORD:-quantra}`).
- **Do:**
  - `deploy/install.sh` and the quickstart generate random passwords into `.env`.
  - Change the compose fallbacks to `${POSTGRES_PASSWORD:?set in .env}`, or
    have startup refuse the default values.
  - Document rotation (`backend/scripts/set_role_passwords.py`).
- **Done when:** a fresh install has unique random passwords for all 5 roles,
  and starting with the defaults fails or warns loudly.

---

## P3: hardening

### [ ] S8. Keep secrets out of container labels
- **Problem:** ofelia `job-run.*.environment` labels hold `FRED_API_KEY` and
  full DSNs, including the **superuser** DSN for the prune job
  (`docker-compose.yml:578`). Anyone who can run `docker inspect` can read them.
- **Do:** pass secrets with `env_file` / Docker secrets that the job containers
  read at start. Give the prune job a dedicated least-privilege role instead
  of the superuser.
- **Done when:** `docker inspect` shows no passwords or API keys in labels.

### [ ] S9. Cap download and unpacked sizes in the ingesters
- **Problem:** `response.read()` has no limit, and the Bank of England ZIP and
  Excel files are unpacked without a size cap (a zip-bomb risk if a source or
  its TLS is compromised).
- **Where:** `backend/services/md_ingester/src/quantra_md_ingester/connectors/*.py`,
  `_boe_zip.py`.
- **Do:** read with a byte cap (e.g. 50 MB), check each ZIP member's
  `file_size` and the total before extracting, and fail the source cleanly.
- **Done when:** unit tests with an oversized response and an oversized ZIP
  member fail with a clear error and no memory blow-up.

### [ ] S10. Add a Content-Security-Policy `script-src`
- **Problem:** the CSP only sets `frame-ancestors 'self'`, so an XSS (e.g. S3)
  has nothing to stop it.
- **Where:** `frontend/docker/nginx.conf`, `frontend/docker/entrypoint.sh`.
- **Do:** `default-src 'self'; script-src 'self'` (add
  `https://www.googletagmanager.com` only when `GA_MEASUREMENT_ID` is set,
  rendered by the entrypoint); `object-src 'none'; base-uri 'self'`. Check
  that Plotly and ECharts work without `unsafe-eval`.
- **Done when:** the portal loads with no CSP violations in the console, and
  the nightly e2e passes.

### [ ] S11. Upgrade the vulnerable dev dependencies
- **Problem:** vite, vitest (critical: UI server can read arbitrary files),
  tinypool, rollup, postcss, eslint chain. These only matter when running the
  dev server or the Vitest UI.
- **Do:** upgrade vite / vitest / @vitejs/plugin-react / eslint and the
  typescript-eslint packages; never run `vitest --ui` or `vite` bound to a
  non-loopback address.
- **Done when:** `npm audit` (all dependencies) reports 0 critical.

### [ ] S12. Add a dependency audit to CI
- **Do:** add `npm audit --omit=dev --audit-level=high` and
  `pip-audit` (on `uv export --frozen`) to `.github/workflows/ci.yml`.
  Dependabot is already configured.
- **Done when:** CI fails on a new high/critical CVE in production dependencies.

---

## Already checked and fine (no action)
- Orchestrator Origin/Host guards, body size limit, heavy-route concurrency
  limit (`auth/request_guards.py`).
- API keys stored as SHA-256 and compared with `compare_digest`;
  `single_user` is refused with `ENV=prod`.
- Dynamic SQL uses allowlisted fragments with bound values.
- No `eval`, `yaml.load` or `shell=True`; `pickle` is used only for internal
  pool IPC.
- No `dangerouslySetInnerHTML`; analytics is opt-in and sends the path only.
- pip-audit: 0 known vulnerabilities across 149 Python packages.
- The admin DB DSN is used only by `migrate` and the prune job (see S8 for the
  label leak).
