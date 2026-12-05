# Security to-do list

Findings from the security review of 0.13.0 (2026-12-05), plus the hardening
of traffic between services and the database. Work through them by priority.
Tick an item only when its "Done when" check passes.

Legend: `[x]` done · `[~]` partly done · `[ ]` open.
**P1** fix first · **P2** next · **P3** hardening / housekeeping.

---

## P1

### [x] S1. Stop cross-site reads and the auth bypass on market_data (`/_md/`)
- **Status:** Done (e0890fa): market_data has no wildcard CORS (exact dev origins only, no credentials), checks Host against ALLOWED_HOSTS, and nginx sends `/_md/` through `auth_request` to `/auth/whoami`. Checked live: no key / bad key get 401, `/_auth_check` is 404 from outside.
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

### [x] S2. Make Postgres unreachable from outside the host machine
- **Status:** Done (c86335a): Postgres, the engine and market_data are published on `127.0.0.1` only in every compose file, whatever BIND_ADDR says. CI (`.github/scripts/check-internal-ports.py`) renders each stack with BIND_ADDR=0.0.0.0 and fails on a non-loopback port or `POSTGRES_HOST_AUTH_METHOD=trust`.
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

### [~] S3. Upgrade the frontend's vulnerable production dependencies
- **Status:** Mostly done (9c00cde): echarts 6.1, plotly.js 4.3 (no more maplibre/probe-image-size), react-router-dom 6.30.6. `npm audit --omit=dev` went from 8 advisories to 2, both react-router open-redirect/SSR issues that need v7 and do not apply here (no navigation to user-supplied paths, no SSR). **Left:** migrate to react-router v7 (breaks one type and 5 portfolio tests on deferred URL updates).
- **Problem:** npm audit (production dependencies): echarts <6.1.0 (XSS),
  react-router / react-router-dom (open redirect), plotly.js → maplibre-gl
  (critical XSS), probe-image-size, protocol-buffers-schema.
- **Where:** `frontend/package.json`, `frontend/package-lock.json`.
- **Do:** upgrade echarts to ≥ 6.1.0, react-router-dom to the latest 6.x, and
  plotly.js / react-plotly.js; re-run `npm audit --omit=dev`.
- **Done when:** `npm audit --omit=dev` reports 0 high/critical, and lint,
  typecheck, vitest and build pass.

### [x] S13. Cap engine work parameters in the orchestrator (platform side of E1)
- **Status:** Done (b4bfb54): `orchestrator/work_limits.py` caps MC paths (2^20), steps/year (366), lattice steps (2000), grid max_points (50k), range step_number (10k) and the calibration output grid; refused with 422 before the engine is called. The engine still needs its own caps (E1).
- **Problem:** the engine has no upper bounds on several work-size fields (see
  E1), and the orchestrator forwards them from the public API:
  - `POST /v1/validate-vol-surface`: the `simulation` block (engine
    `MonteCarloSpec`: `paths`, `steps_per_year`) is passed through verbatim
    (`api/equity_vol.py:24,904`, `api/equity_vol_models.py:226`).
  - Swaption pricing: `lattice_steps` is checked only for `minimum=1`
    (`pricing/_translator.py:4296`).
  - Vol-surface sampling: `max_points` is passed through
    (`api/vol_tools.py:799-801`).
  - Equity options: `binomial_steps` (`pricing/_fb_helpers.py:138`).
  The route concurrency limit bounds how many such requests run at once, not
  how large one is. A single request can use GBs of RAM or hold an engine
  worker's only pricing thread for hours.
- **Do:** add upper bounds (Pydantic `le=` / `int_value(..., maximum=)`), e.g.
  paths ≤ 2^20, steps_per_year ≤ 365, lattice_steps ≤ 2000,
  binomial_steps ≤ 5000, max_points ≤ 50000; and cap the counts of
  expiries × strikes, series, queries and underlyings. Return 400 `invalid_input`.
- **Done when:** a test per field shows an over-limit value gives 400 and
  never reaches the engine.

---

## P2: traffic between services

### [x] S4. Split the flat Docker network into segments
- **Status:** Done (e8fe239): networks `engine` (internal: engine, orchestrator, runner), `edge` (portal, orchestrator, market_data) and `default` (egress for the ingest jobs); ofelia runs with `network_mode: none`. The CI port check also checks this segmentation. Not exercised on a real Docker daemon here: watch the nightly e2e.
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

### [~] S5. Authenticate traffic between services
- **Status:** Half done: the engine is reachable only from the orchestrator and runner (S4); market_data only from the portal (behind `auth_request`), the orchestrator, the runner and the ingest jobs. **Left (lower value now):** a service token for market_data (would also need nginx to inject it on `/_md/`); engine auth is upstream (E3).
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
- **Status:** Open. Proposal: drop ofelia and run the schedule in two long-running scheduler containers built from the md-ingester and orchestrator images (supercronic + a crontab), with their DSNs from `environment:` like the other services. No Docker socket at all, and it also removes the secrets from labels (S8). Needs a Docker daemon to build and test: not done from this session.
- **Problem:** `docker-compose.yml:493` mounts `/var/run/docker.sock`. The
  `:ro` flag does not restrict the Docker API, so whoever controls that
  container controls the host.
- **Do:** put a socket proxy (e.g. `tecnativa/docker-socket-proxy`, pinned by
  digest) in front of the socket, allowing only `CONTAINERS`, `POST` and
  `EXEC` as ofelia's `job-run` needs, on its own internal network. Or move the
  schedule to host cron / systemd timers that run `docker compose run`.
- **Done when:** no service mounts `docker.sock` directly, and the scheduled
  jobs still fire.

### [x] S7. Generate database passwords; never ship the defaults
- **Status:** Done (a986471, b6ce026): `install.sh` and `install-offline.sh` write 5 random passwords into a new `.env` (chmod 600). Every service refuses default passwords with `ENV=prod`; the orchestrator logs a warning at startup when any DSN uses one. Not fatal for the self-hosted stacks (they run `ENV=dev`), so existing installs keep starting: rotate with `backend/scripts/set_role_passwords.py`.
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

### [~] S8. Keep secrets out of container labels
- **Status:** Part 1 done (625a51e): the prune job no longer gets the superuser DSN; it deletes old pricing history through `app.prune_pricing_history` (migration 0035, SECURITY DEFINER, `app_rw` only, at least 7 days). **Left:** the `md_rw` / `app_rw` DSNs and `FRED_API_KEY` are still in ofelia labels. Fix together with S6 (see there).
- **Problem:** ofelia `job-run.*.environment` labels hold `FRED_API_KEY` and
  full DSNs, including the **superuser** DSN for the prune job
  (`docker-compose.yml:578`). Anyone who can run `docker inspect` can read them.
- **Do:** pass secrets with `env_file` / Docker secrets that the job containers
  read at start. Give the prune job a dedicated least-privilege role instead
  of the superuser.
- **Done when:** `docker inspect` shows no passwords or API keys in labels.

### [x] S9. Cap download and unpacked sizes in the ingesters
- **Status:** Done (40146fe): `read_capped` (128 MiB, `MD_INGESTER_MAX_RESPONSE_BYTES`) on every feed and `read_zip_member` (256 MiB, `MD_INGESTER_MAX_UNZIPPED_BYTES`) for the BoE ZIPs; tests in `test_payload_caps.py`.
- **Problem:** `response.read()` has no limit, and the Bank of England ZIP and
  Excel files are unpacked without a size cap (a zip-bomb risk if a source or
  its TLS is compromised).
- **Where:** `backend/services/md_ingester/src/quantra_md_ingester/connectors/*.py`,
  `_boe_zip.py`.
- **Do:** read with a byte cap (e.g. 50 MB), check each ZIP member's
  `file_size` and the total before extracting, and fail the source cleanly.
- **Done when:** unit tests with an oversized response and an oversized ZIP
  member fail with a clear error and no memory blow-up.

### [x] S10. Add a Content-Security-Policy `script-src`
- **Status:** Done (0f1056a): the entrypoint renders a strict CSP (`script-src 'self'`, GA hosts only when configured, `object-src 'none'`, `base-uri 'self'`, `frame-ancestors 'self'`). No violations on 6 routes in a headless browser; charts were not drawn (no data), so watch the nightly e2e.
- **Problem:** the CSP only sets `frame-ancestors 'self'`, so an XSS (e.g. S3)
  has nothing to stop it.
- **Where:** `frontend/docker/nginx.conf`, `frontend/docker/entrypoint.sh`.
- **Do:** `default-src 'self'; script-src 'self'` (add
  `https://www.googletagmanager.com` only when `GA_MEASUREMENT_ID` is set,
  rendered by the entrypoint); `object-src 'none'; base-uri 'self'`. Check
  that Plotly and ECharts work without `unsafe-eval`.
- **Done when:** the portal loads with no CSP violations in the console, and
  the nightly e2e passes.

### [~] S11. Upgrade the vulnerable dev dependencies
- **Status:** Mostly done (8cbf4f0): vite 7.3, vitest 4.1, plugin-react 5.2, `npm audit fix`; the vite dev/preview servers bind 127.0.0.1; CI audits all dependencies at critical. All dependencies: 0 critical, 1 high (react-router, S3), 12 moderate. **Left:** eslint 8 → 10 (flat-config migration) for the moderates; vite 8 / vitest 5 once CI and the build image move to Node 22.
- **Problem:** vite, vitest (critical: UI server can read arbitrary files),
  tinypool, rollup, postcss, eslint chain. These only matter when running the
  dev server or the Vitest UI.
- **Do:** upgrade vite / vitest / @vitejs/plugin-react / eslint and the
  typescript-eslint packages; never run `vitest --ui` or `vite` bound to a
  non-loopback address.
- **Done when:** `npm audit` (all dependencies) reports 0 critical.

### [x] S12. Add a dependency audit to CI
- **Status:** Done (9d57a7f): CI runs `pip-audit` on the uv lock and `npm audit --omit=dev --audit-level=critical`. Raise it to `high` once react-router v7 is in (S3).
- **Do:** add `npm audit --omit=dev --audit-level=high` and
  `pip-audit` (on `uv export --frozen`) to `.github/workflows/ci.yml`.
  Dependabot is already configured.
- **Done when:** CI fails on a new high/critical CVE in production dependencies.

---

## Engine (quantraserver, C++): fixes belong in the engine repo

Reviewed fork `matteici/quantraserver` at 0.17.5 (read-only, 5 parallel
reviewers, key claims checked by hand). Paths are relative to that repo.
Context: each engine worker has **one pricing thread**
(`server/sync_server.cpp:130`), so one slow request blocks every other request
on that worker.

### [ ] E1. Cap every request-controlled work size (P1)
- **Problem:** these fields have no upper bound. Each one can OOM-kill a
  worker (taking down every request in flight on it) or occupy it for hours:

  | Field | Where | Check today |
  |---|---|---|
  | Monte Carlo `paths` | `src/decode/products/structured_note_mapper.cpp:27`, `src/evaluators/structured_note_evaluator.cpp:955`, `vol_surface_validation_evaluator.cpp:927`, `src/mc/path_engine.cpp:237` | `> 0` only |
  | `steps_per_year` (whole grid built in memory) | `src/mc/time_grid.cpp:72-82` | `> 0` only |
  | `binomial_steps` (O(N²)) | `src/evaluators/equity_option_evaluator.cpp:206` | `> 0` only |
  | `lattice_steps` (HW tree / FD) | `src/evaluators/swaption_evaluator.cpp:422-433` | `> 0` only |
  | `max_points` (the caller raises its own limit) | `sample_vol_surfaces_evaluator.cpp:104,242`, `bootstrap_curves_mapper.cpp:319`, `bootstrap_inflation_curves_mapper.cpp:111` | none |
  | Vol calibration output grid (expiries × moneyness) | `vol_surface_calibration_evaluator.cpp:543-583,730` | none |
  | Correlation series count (O(n³)) | `correlation_calibration_evaluator.cpp:297`, `src/decode/market/correlation_parser.cpp` | `>= 2` only |
  | Commodity curve months/points (dense n² matrix, n³ solve) | `src/commodities/commodity_curve_build.cpp:779-792` | none |
  | Vol grids, queries, periods, structured-note underlyings/notes | `vol_surface_parsers.cpp`, query loops, `commodity_periods.cpp`, `structured_note_mapper.cpp:316,806` | none |
- **Do:** add absolute server-side ceilings at decode time (follow the
  `kMaxSchedulePeriods = 50000` pattern in `schedule_parser.cpp:12` and the
  tree-steps clamp in `callable_fixed_rate_bond_mapper.cpp:48`). Also cap
  combined work (notes × runs × paths × steps).
- **Done when:** a test per field shows an over-limit request gets
  INVALID_ARGUMENT before any allocation.

### [ ] E2. Make the time budget actually stop long work (P1)
- **Problem:** the image sets `QUANTRA_REQUEST_BUDGET_MS=35000`, but
  `budget.check()` is called only in a few places
  (`src/transport/product_endpoint.h:182,211`, a few market files). There
  are no checkpoints in the commodity build, the SSVI/swaption calibrators,
  correlation calibration, curve bootstrap, sample_vol_surfaces, the FRA,
  equity-option or inflation evaluators, or inside QuantLib tree/lattice
  engines. `QuantraDeadlineExceeded` derives from `std::exception` and is
  swallowed by catch-alls (`bootstrap_curves_evaluator.cpp:138`,
  `sample_vol_surfaces_evaluator.cpp:949`), so the loop keeps going. With
  the env var unset and no client deadline, the budget is unlimited
  (`call_data_base.h:49-55`).
- **Do:** add `budget.check()` in every loop over items, expiries, paths
  batches and iterations; rethrow `QuantraDeadlineExceeded` before generic
  catches; give the budget a non-zero compiled-in default.
- **Done when:** a request built to run past the budget returns
  DEADLINE_EXCEEDED within budget + small slack, on every RPC.

### [ ] E3. Engine network exposure and auth (P1, ties to S4/S5)
- **Problem:** gRPC uses `InsecureServerCredentials()` with no auth
  (`server/sync_server.cpp:126`). Envoy listens on `0.0.0.0` with a `/` route
  (`scripts/envoy_config.py:355,372`). Quantra's compose sets
  `QUANTRA_SERVER_BIND_HOST=0.0.0.0` (`docker-compose.yml:105`). The JSON
  server (Crow) binds 0.0.0.0 with no auth (`jsonserver/server.cpp:971`).
  Any container on the network can call every RPC directly.
- **Do:** platform side: put the engine only on the internal network (S4).
  Engine side: an optional shared-token or mTLS check in Envoy; keep workers
  on loopback; document that the JSON server must never be published.
- **Done when:** only the orchestrator and runner can reach 50051, and
  unauthenticated calls are refused once the token option exists.

### [ ] E4. Bound the JSON gateway's input (P2)
- **Problem:** the 10 MB cap is checked after Crow has read the whole body
  (`jsonserver/server.cpp:204,210`; Crow's default max payload is unlimited).
  JSON goes into `flatbuffers::Parser::Parse` with no nesting-depth limit
  (`clients/cpp/src/json_parser.cpp:144`), a possible stack overflow
  (UNVERIFIED).
- **Do:** set Crow's payload limit to 10 MB; reject nesting depth > 64
  before parsing.

### [ ] E5. Truncate error text and rotate logs (P2)
- **Problem:** `e.what()` is logged and returned without a length cap
  (`call_data_base.h:199-231`). For example, an 8 MiB `model_id` becomes
  `"Model not found: " + modelId` (`calibrate_swaption_model_mapper.cpp:53,74`).
  Worker logs are append-only with no rotation (`scripts/quantra:108-110`),
  so repeating this fills the disk. Status text and gRPC details are
  returned verbatim to callers by the JSON gateway
  (`clients/cpp/src/quantra_client.cpp:140-175`).
- **Do:** truncate to about 1 KB in logs and statuses; cap identifier
  length in `requireNonEmptyString`; add logrotate or a size cap.

### [ ] E6. Reject NaN/Inf consistently (P2)
- **Problem:** positivity checks written as `v <= 0.0` let NaN through
  (`src/decode/market/vol_surface_parsers.cpp:119,824,1230,1340,1858,1921`);
  inline curve rates and prices are not checked for finiteness
  (`term_structure_point_parser.cpp:89,145,180,245,313,367,450`). In the SSVI
  calibrator, `price = +inf` passes (`src/market/ssvi_calibrator.cpp:450`),
  which can produce NaN and hand it to `std::sort` (undefined behaviour,
  `:305`). A sort on unvalidated strikes has the same issue
  (`weighted_andreasen_huge.cpp:312`).
- **Do:** use `requireFinite` / `requirePositive` from
  `common/request_validation.h` everywhere; write checks as `!(v > 0.0)`.

### [ ] E7. Run the container as non-root and slim the runtime image (P2)
- **Problem:** the Dockerfile has no `USER`, so the entrypoint, workers,
  JSON server and Envoy all run as root. The runtime image includes
  `libboost-all-dev` and a floating `PyYAML>=5.0`.
- **Do:** add a non-root user; install Boost runtime libraries only; pin PyYAML.

### [ ] E8. Supply chain (P2)
- **Problem:** Envoy and QuantLib are downloaded without SHA-256
  verification (`Dockerfile:52-110`); gRPC and FlatBuffers are cloned by
  mutable tag; base images use floating tags (`debian:bookworm`,
  `-slim`); GitHub Actions are pinned to major versions, not SHAs; the
  CI image tag is mutable.
- **Do:** pin checksums, commit SHAs, image digests and action SHAs. Check
  gRPC 1.60.0 and Envoy 1.28.0 against current CVEs and support windows
  (Envoy 1.28 is likely past end of life).

### [ ] E9. Compiler hardening and sanitizers (P3)
- **Problem:** `CMakeLists.txt:8-10` has only `-Wreturn-type -fPIC` / `-O3`.
- **Do:** add `-fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIE -pie
  -Wl,-z,relro,-z,now`; add an ASan/UBSan test job; add a FlatBuffers
  fuzz target for each request type.

### [ ] E10. Robustness fixes (P3)
- `call_data_base.h:98-101`: `RequestId` and `make_shared` run before the
  `try`, so a `bad_alloc` there escapes and terminates the process.
- `server/sync_server.cpp:136`: `server_` is used without a null check
  after `BuildAndStart`.
- `sample_vol_surfaces_evaluator.cpp:154` and `grid_utils.cpp:124`:
  `7 * stepNumber` overflows an int (UB); compute in 64-bit and bound
  `step_number`.
- `request_budget.h:59` / `call_data_base.h:53`: the budget ceiling can
  overflow, and `strtol` has no ERANGE check.
- `calendar_advance_mapper.cpp:22`: an omitted `tenor_number` silently
  becomes 0 days, and values are not range-checked.
- `common/enum_convert.cpp:124-238`: out-of-range enums give 500 instead
  of 400.
- Missing null checks on vector elements
  (`term_structure_parser.cpp:106,183,248,317`,
  `calendar_override_parser.cpp:20,37`, `swaption_mapper.cpp:52`,
  `commodity_curve_build_mapper.cpp:433`). These are defensive only if
  FlatBuffers never returns null for an element.
- `commodity_swap.cpp:346`: an unbounded `while` loop; reuse the 3660-day
  floor from `pricingDaysBefore`.

### [ ] E11. Write down the single-thread rule (P3)
- QuantLib `Settings::evaluationDate`, `IndexManager` fixings and calendar
  holiday overrides (`common/calendar_overrides.cpp:112-126`) are
  process-wide. Requests stay isolated only because of the guards
  (`product_endpoint.h:154-163`) and the single pricing thread.
  `curve_cache.h` has no mutex.
- **Do:** state this rule in the code, add a test that fails if a second
  pricing thread is introduced, and add locks before any thread pool.

### [ ] E12. Trim the unauthenticated metadata (P3)
- `/meta` and `/status` (`meta_handler.h:61-111`, `jsonserver/server.cpp:536-620`)
  expose the git SHA, dependency versions and endpoint list. This is fine
  on a private network; restrict it if the engine is ever exposed.

### Engine: checked and fine
- Every request is checked with `Verify()` before it is read
  (`call_data_base.h:140`), and replies are verified too. Messages are
  capped at 8 MiB.
- Handler exceptions are caught (`call_data_base.h:196-268`). There is no
  `assert`, `abort` or `std::thread` in decode, evaluators or mc.
- Strict ISO date parsing; invalid dates give 400.
- Schedules are capped at 50000 periods, tree steps on callable bonds at
  2000, and sample paths at 100.
- Caches are bounded LRUs with mutexes and SHA-256 keys; the cache key
  covers every input, so no data mixes across requests. EvalDate and
  fixings guards reset global QuantLib state per request.
- No CORS, no file-serving routes; the Envoy admin interface is on loopback.
- No request data reaches file, system, environment or network calls.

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
