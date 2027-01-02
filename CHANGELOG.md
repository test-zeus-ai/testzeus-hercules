# Changelog

## 2.4.1 (2027-01-02)

- **Ollama's cloud models no longer pass as local**: Ollama serves them from the local address but runs them on its own
  servers, so with `egress.policy: local` prompts left the machine, and with `hybrid-text` screenshots did too. Hercules
  now refuses them under `local` and sends them no screenshots under `hybrid-text`, in runs and in `hercules doctor`,
  also when a short name resolves to one or when it was copied or built under another name. If you use `local` with
  Ollama, check that your model is not a cloud model. See [Modes and privacy](docs/guide/modes-and-privacy.md#egress-policy).
- **`hybrid-text` keeps every screenshot here**: with any hosted language model, an accessibility check still sent it a
  picture of each image without alt text, to suggest one. It now suggests a placeholder from the file name instead.
- **Sauce Labs app tests use your region**: a native app run made elsewhere and then exported or sent to Sauce Labs
  always connected to `us-west-1`, also when the account (and the uploaded app) was in `eu-central-1` or `us-east-4`.
  It now uses the configured region, or the configured `hub_url`, and so does a run made on Sauce Labs once a region is
  set. After a change of region the test asks for the app again, since an app id is known only in the data center it was
  uploaded to.
- **Dates in YAML specs stay as written**: `hercules import openapi` skipped an operation when an example in its
  body was a date without quotes (`example: 2026-01-15`), sent a date-time in a path or query as
  `2026-01-15 10:30:00+00:00`, and read a clock time (`10:30`) as the number 630. A YAML spec now gives the same
  cases as the same spec in JSON, and the schema check of a run reads dates the same way.
- **Free text under `Feature:` in a runnable `.feature` file**: a description such as "As a user ..." between the
  `Feature:` line and the first `Background` or `Scenario` is now skipped. It used to be an error.
- **A plan points at the step the model could not name**: lint now warns about the step itself (`unsupported_step`),
  instead of only about a later step that needed its value. The run still carries the step out, deciding on the page.
- **Dependency updates**: langchain-core 1.9.8 and Appium-Python-Client 6.8.4 in the lock file; React Query 5.109.0 for
  the UI.

## 2.4.0 (2027-01-02)

- **Desktop tests (limited preview, off by default)**: `hercules run` can test a document in the computer's own text
  editor: open, edit, save, close and reopen it, then check the editor and the file separately. The environment names
  it with `desktop: {"profile": "native-editor"}`; install the `desktop` extra and set `HERCULES_DESKTOP=1`. It starts only
  from a terminal with the tester present, works on the run's own document only, and stops for good when the tester
  presses Stop or uses another window. GNOME Text Editor, TextEdit and Notepad have passed their trials on hosted
  machines; Notepad's ran on Windows Server, not on a Windows 11 PC yet. See
  [Desktop testing](docs/guide/desktop-testing.md).
- **`hercules run` starts on Windows**: it crashed while loading, before it read the case.
- **WebRouter 0.20**: the optional `webrouter` extra now accepts WebRouter 0.20 (`webrouter>=0.17,<0.21`), after review:
  the calls Hercules makes are unchanged. 0.20 also installs `webrouter-data-driven`, WebRouter's own routing tables, which
  Hercules does not use. WebRouter is still never installed unless you ask for `testzeus-hercules[webrouter]`.
- **Dependency updates**: MCP SDK 2.4.1, Starlette 1.11.2, LangGraph 1.3.6, langchain-core 1.9.7 and
  Appium-Python-Client 6.8.0 in the lock file; React Query 5.108.11, Vite 8.4.6 and its React plugin 6.4.0 for the UI;
  and `action-gh-release` 3.1.1 for releases.

## 2.3.4 (2026-12-30)

- **Exported API queries send what the run sent**: when an API step used a value saved by an earlier step in its
  query, the Playwright (Python and TypeScript) and Appium exports sent a list as one text (`ids=[1,2]`), null as
  `null` and an object as JSON. They now send what the run sends: one parameter per item (`ids=1&ids=2`), an empty
  value for null, and the same text for an object. A list with no items also removes the parameter of that name from
  the address, as in the run. In TypeScript a saved number JavaScript cannot tell apart (`2.0` from `2`) is still
  sent as JavaScript writes it, and an integer above 2^53 is rounded. Export the run again to get the corrected code.
- **Coding agents see why a resource could not be read**: with version 2.4 of the MCP SDK, which a new install
  gets, opening a run's file that does not exist answered only "Internal server error". The Hercules MCP server
  gives the reason again: the file is missing, the address is wrong, or the daemon cannot be reached. The tools,
  `hercules_check_env` included, now also say why when the daemon cannot be started (a Hercules home that cannot be
  created, for example), and a daemon error is no longer reported as a missing file.
- **Dependency updates**: Playwright 1.66.1, MCP SDK 2.4.0, Starlette 1.11.1, pypdf 7.4.2 (security fixes),
  LangGraph 1.3.5 and Appium-Python-Client 6.7.11 in the lock file; React Query 5.108.9 and TypeScript 7.1.2 for the
  UI; and `action-gh-release` 3.1.0 for releases.

## 2.3.3 (2026-12-30)

- **Rule tags reach their scenarios**: `hercules import v1` passes the tags on a `Rule` to the scenarios under it,
  in the order Gherkin uses, and a comment after a tag line (`@smoke #todo`) is no longer read as tags, there or
  in a runnable `.feature` file. `@a@b` now gives two tags, as in Gherkin.
- **The environment picker keeps tag-line comments working**: choosing an environment for a feature puts
  `@env:<name>` before a comment on the tag line, not after it, and an `@env:` inside a comment no longer counts
  as the chosen environment.
- **Exported request bodies send what the run sent**: for an API step with a URL-encoded body, a list, null or
  object gave a Playwright Test (TypeScript) file that did not compile, and Python code that left the null field
  out or sent the list as one text. Values saved by an earlier step, placeholders in field names, whole decimals
  such as `2.0` and a form written as text were also sent differently, or not at all. In JSON bodies too,
  placeholders in field names are now filled in, and `${name}` sends a saved value as text, as the run does.
  Export the run again to get the corrected code.
- **One Content-Type per form**: a form step that sets its own `content-type` header in lower case no longer
  sends a second, default one.
- **An unsure decision is not asked twice**: when the decider is not sure which element a step means, Hercules
  waits a moment and looks at the page again, but asks again only if the page changed (or a call for the first
  answer had failed). Such a step used to ask the same question up to three times, and up to three more after
  the step was read again.
- **WebRouter's `kernel` backend opens a session**: `hercules cloud run <run> --cloud webrouter` could not open a
  session on `kernel` and failed before it reached Kernel, because the exported `conftest.py` set `timeout`, which
  WebRouter does not take for Kernel. It now sets Kernel's idle limit, `idle_timeout`: the session ends after 30
  minutes with no client connected. `hercules cloud run` writes the corrected `conftest.py` itself; write a project
  saved with `hercules cloud bundle` again.

## 2.3.2 (2026-12-22)

- **A lighter daemon**: `hercules serve` no longer loads the run engine (LangGraph, LangChain, SQLAlchemy,
  Playwright) into its own process. It only plans and supervises; each run already is a separate worker, which
  loads what it needs. The daemon starts sooner and with about half the memory. Playwright is still loaded the
  first time a device profile is looked up (mobile web); listing the devices no longer holds up other requests.
- **Runs start a little sooner**: SQLAlchemy is loaded by the first SQL step, not by every run.
- **The run list stays fast as history grows**: it reads an index instead of sorting every run. An existing
  `.hercules` database gets the index when the daemon next starts; earlier versions still open it.
- **A smaller package**: the UI's fonts ship as woff2 only; the older woff copies no supported browser asks for
  are gone.

## 2.3.1 (2026-12-22)

- **Imported API cases check the right schema**: `hercules import openapi` pointed a case's schema
  check at a place in the spec that does not exist when the operation's 2xx response is a shared one
  (`$ref: '#/components/responses/...'`) or uses a `+json` media type such as `application/hal+json`,
  so the check failed even when the API answered exactly as the spec says. The pointer now names where
  the response is written, with the media type the spec uses; every pointer that worked before is
  unchanged. Re-import to fix cases imported earlier (#253; fix by @yuga-hashimoto in #254, with #255).

- **Hearth's licence**: the docs now say Hearth is Apache-2.0, as its repository is (by @Shahalt1, #252).

- **WebRouter 0.19**: the optional `webrouter` extra now accepts WebRouter 0.19 (`webrouter>=0.17,<0.20`),
  after review: the calls Hercules makes are unchanged, and 0.19 installs two fewer vendor SDKs. WebRouter
  is still never installed unless you ask for `testzeus-hercules[webrouter]`.

- **Dependencies**: PyYAML 6.0.5 (CVE-2026-142207), LangGraph, langchain-core, uvicorn 0.58, pypdf 7.4,
  jsonpath-ng 1.18, the Appium client and mypy; vite and the React types in the UI; docutils 0.23.2
  (CVE-2026-144963, CVE-2026-144966; a development tool only) (#248, #247).

## 2.3.0 (2026-12-20)

- **The UI speaks Simplified Chinese**: pick English or
  简体中文 in the sidebar (a globe when it is collapsed) or under Settings; the choice is remembered,
  and the first visit follows the browser's language. Every screen's own labels are translated; case
  names, steps, readings, findings, logs and model text never are (#228, requested by @19863333636).

- **A click is applied once**: a click or key press that reached the page but reported an error
  (the page kept busy past the time limit) was tried again by recovery or by reading the step again
  on the page, so one "Check in" counted twice and later readings were off by one. When
  Playwright's call log shows the input was sent, the action now counts as done: it is never
  repeated, the page is let settle so a late effect (a handler that fetches, then renders) shows,
  and the step gets a note. A click that failed before anything was sent (the element hidden,
  covered or moving) is retried as before. Failed clicks and key presses now say which it was
  (`ActionResult.dispatched`) (#245, reported by @YaoAnthony).

- **Check WebRouter's local Chromium before a run**: `hercules cloud check webrouter --launch`
  starts a temporary Chromium through WebRouter's `local` backend, checks that Playwright connects
  over CDP and closes it, so a bad `CHROME_PATH` shows up before an export or run. Hosted backends
  are refused, so no cloud session starts. WebRouter stays an opt-in extra. By @yogev-nimble (#240).

- **Remote CDP docs**: a run on a remote browser opens a fresh context, so a signed-in case needs
  its own sign-in or `storage_state`; the guide also says who stops a separately started browser.
  By @laotoutou (#241).

- **Dependencies**: Playwright 1.66, LangGraph 1.3, langchain-core, uvicorn, pypdf and the Appium
  client (#244); UI dependency patches, with jsdom held at 31.2 until Vitest reads its Blobs (#243);
  `softprops/action-gh-release` 3.0.6 (#242).

## 2.2.0 (2026-12-12)

- **A run's browser can be a remote Chromium over CDP, such as Browser Use**: set
  `HERCULES_CDP_ENDPOINT` (or v1's `CDP_ENDPOINT_URL`) to a CDP address, for example
  `wss://connect.browser-use.com?apiKey=...`, and `hercules run` connects to that browser instead
  of launching one. The run's viewport, context options and video still apply. Firefox, WebKit
  and launch-only options are refused. The address is treated as a secret and never logged.
  The `local` egress policy allows only a browser on this machine or in `egress.local_hosts`.
  Explore's reproduction uses the same browser. Browser Use docs by @gregpr07 (#165).

## 2.1.0 (2026-12-12)

- **A failure category for a case that does not match the app**: a run whose case asks for a field,
  page or behaviour the app does not have is now classified `case_mismatch`, not `test_fragility`
  (MANUAL_TESTING_FINDINGS #8). `test_fragility` now means an unstable test: an ambiguous or changed
  label, an unclear step, or timing. The category is still the model's pick; reports, JUnit and the
  run-result schema carry the new value.

- **`--no-telemetry` works after a command's action**: `hercules cloud check saucelabs --no-telemetry`
  and the same flag after any action of `cloud`, `explore` and `import` failed with "unrecognized
  arguments". The flag is now accepted after any command or action (MANUAL_TESTING_FINDINGS #7).

- **`hercules doctor` shows why a model server refused the account**: when the server answers
  401, 402, 403 or 429 (a wrong key, no credits, the plan, or a rate limit), the tool-calling and
  images checks now show the server's own message (clipped to one line) and suggest an account fix,
  not an upgrade of the model server. A server that rejects the feature itself still gets the
  upgrade hint (MANUAL_TESTING_FINDINGS #2). The API key and any `llm.headers` value a server echoes
  back in that message are masked, so doctor output stays safe to share.

- **Dependency updates**: `playwright` 1.65.3 (its driver's `cross-spawn` security fix),
  `langchain-core` 1.9.2, `langgraph` 1.2.25, `httpx` 0.29.0 (the core range now allows `<0.30`),
  `uvicorn` 0.55.0, `sqlalchemy` 2.1.10, `pypdf` 7.3.0, `jsonpath-ng` 1.17.0 (range now `<1.18`),
  `Appium-Python-Client` 6.7.0, and `black` 26.12.0 and `coverage` 7.18.0 for development. The
  tester UI moves to `vite` 8.4.1, `vitest` 5.1.2, `@tanstack/react-query` 5.108.6 and patch
  releases of its fonts. CI uses `astral-sh/setup-uv` 10.4.2, `actions/setup-node` 7.2.0 and
  `softprops/action-gh-release` 3.0.5.

- **Hercules is now licensed under Apache 2.0**: the licence changes from AGPL-3.0 to the
  Apache License, Version 2.0, for the package, the UI package and the Docker image labels.
  Releases made before this change stay under the licence they shipped with.

- **WebRouter as a cloud for web tests (command line)**: `hercules cloud run <run> --cloud webrouter` runs
  a passed web run in a Chromium session opened through [WebRouter](https://github.com/Nimbleway/webrouter),
  on its `local` backend (a Chromium on your machine, no key) or a cloud backend (Steel, Browserbase,
  Hyperbrowser, Anchor, Kernel). Install it with `pip install 'testzeus-hercules[webrouter]'` and connect
  it with `hercules cloud connect webrouter --backend local`, or set `WEBROUTER_BROWSER` and
  `WEBROUTER_BROWSER_KEY`. The exported `conftest.py` connects over CDP and releases the session when the
  run ends, passed, failed or stopped. `hercules cloud check webrouter` opens no session. Chromium only.
  WebRouter is **opt-in only**: it is not part of the default install, the `cloud` extra or the Docker image,
  and Hercules never imports it itself. The extra and the exported `requirements.txt` allow only the reviewed
  releases (`webrouter>=0.17,<0.19`). The backend must be one of the six above, so the key is never handed
  to another provider. Session links are kept only when they are plain `http(s)` links without credentials,
  and errors from opening or connecting to a session never show its addresses. The `local` backend ignores
  `HERCULES_CLOUD_WS_ENDPOINT`, so a run allowed under the `local` egress policy stays on this machine.

- **A cloud run stopped at its time limit is asked to stop first**: the test gets SIGTERM and 5 seconds to
  end its cloud session before it is killed. A cancelled run now gets the same: SIGTERM, 5 seconds, then
  its whole process group is killed, so a teardown that hangs cannot keep a billed session open.

- **Known advisories in `orjson`, which Hercules does not use itself**: `orjson` comes in only through
  `langsmith` and `langgraph-sdk`. It has three advisories (PYSEC-2026-4403, -4405, -4406) that affect
  every release up to 3.13.0, and no fixed version exists yet. Hercules never calls `orjson`, and
  LangSmith tracing, its main user, stays off unless you set `LANGSMITH_TRACING`. The dependency audit
  ignores exactly these three IDs until a fix ships ([#237](https://github.com/test-zeus-ai/testzeus-hercules/issues/237)).

## 2.0.3 (2026-12-01)

- **Hearth, the free self-hosted farm, is a built-in cloud**: [Hearth](https://testzeus.com/hearth) is
  TestZeus's open-source farm for your own Kubernetes cluster (Playwright browsers, Selenium,
  iOS simulators and Android emulators, with live view and video). It is the first cloud and the
  recommended one. Connect it with `hercules cloud connect hearth --url https://FARM` (the key on
  standard input) or on the Integrations screen, or set `HEARTH_URL`, `HEARTH_KEY` and the optional
  `HEARTH_POOL`. Web runs connect to the farm's Playwright endpoint, native app runs use its Appium hub
  (`"cloud": "hearth"`, apps uploaded to the farm as `hearth:app:<sha256>`), and `hercules cloud check`
  warns when no pool of the farm runs this Hercules's Playwright version. Each session is named
  after the case, and a cloud run links to its page on the farm (live view, video). A farm on this machine may be
  used under the `local` egress policy. New guide: [Run your tests on Hearth](docs/guide/hearth.md),
  with links to the [Hearth repository](https://github.com/test-zeus-ai/testzeus-hearth).

## 2.0.2 (2026-11-30)

- **`hercules mcp` runs on MCP SDK 2.x**: the server was ported to the SDK's new handler API
  (`mcp>=2.3.0,<3`). Tools, resources, progress and elicitation behave as before, and tool
  arguments are still checked against each tool's schema.
- **Dependency updates**: `PyYAML` 6.0.4, `Appium-Python-Client` 6.x (the `cloud` extra now
  allows `<7`), `isort` 9 and `twine` 7 for development, and the tester UI's
  `@tanstack/react-query` 5.108.3 and `ding` 0.0.9. CI uses `astral-sh/setup-uv` 10.4.0.

## 2.0.1 (2026-11-23)

- **API and SQL steps work in the default install**: JSONPath and OpenAPI checking are core
  dependencies now. In 2.0.0 they were in the `api` extra, so `headers`, `json_path` and
  `openapi` checks and `save` values failed with `jsonpath_ng is not installed` after a plain
  `pip install` or `uvx testzeus-hercules`. The `api` extra stays as an empty alias.
- **`hercules explore reverify` runs plans as made**: a kept case whose plan had lint errors
  waited for a plan review nobody could answer and was reported inconclusive without running.

## 2.0.0 (2026-11-23)

Hercules v2 replaces v1: a new engine, command line, configuration and test format.
See [Migrating from v1](docs/guide/migrating-from-v1.md).

- **Command line**: `hercules` with `setup`, `doctor`, `run`, `plan`, `serve`, `ui`, `mcp`,
  `init`, `import`, `export` and `version`.
- **Models**: any OpenAI-compatible endpoint: a local server (Ollama, mlx-vlm, mlx-lm,
  LM Studio, llama.cpp, vLLM), a hosted API or a LiteLLM proxy. Extra request fields,
  headers and cache control per endpoint; `hercules doctor` measures what the endpoint
  supports. Hardware tiers pick a local model and budgets from the machine's memory.
- **Modes**: hybrid (the default when an OpenRouter key is configured: the LLM reads the
  steps, JEV makes the decisions, with zero data retention requested and a per-decision
  fallback to the LLM) and pure (the LLM does everything, or a local Clef server
  decides). Egress policies `local`, `hybrid-text` and `hybrid`.
- **No coded deciders**: every step reading and every decision comes from a model;
  code only executes structured payloads and checks what the page shows.
- **Engine**: LangGraph run and step graphs; Set-of-Mark perception over frames and
  shadow roots; page settling; a confidence gate; bounded recovery and re-reading;
  strict verdicts with an assertion ledger (unverified fails).
- **Daemon and UI**: `hercules serve` (loopback, token, SQLite queue, one worker process
  per run), a React tester UI with live screencast, pause, step, skip, retry, approvals,
  edit and take over, checkpoints and resume after a crash.
- **Environment tools for coding agents**: the MCP server gains `hercules_list_environments`,
  `hercules_get_environment`, `hercules_create_environment`, `hercules_update_environment` (an
  edit made meanwhile in the UI is read again, not overwritten) and
  `hercules_delete_environment` (refused while saved cases run in it, unless the user
  confirms). Secret values never go through them: an environment names its secrets, and their
  values stay in the tester UI or the shell.
- **Folder tools for coding agents**: the MCP server gains `hercules_list_folders`,
  `hercules_get_folder`, `hercules_create_folder`, `hercules_update_folder` (rename or move),
  `hercules_delete_folder` and `hercules_run_folder` (every ready case of a folder as one
  batch, like the UI's folder run); `hercules_list_runs` takes `batch` to follow it.
- **Notifications in the UI**: a toast when a run ends (one per folder run), when a run waits
  for an approval (it stays until the run moves on) and when an Explore session ends; while the
  page is in the background, a desktop notification and a count in the tab title. All on, with
  a chime, by default; `ui.notifications` in config.yaml turns any of them off. Runs started
  with `hercules run` do not go through the UI.
- **Case folders**: cases in folders under `.hercules/cases/` (up to 8 deep), shown as a
  tree on the Cases screen with make, rename, move and delete, and **Run folder**, which
  queues one run per case as a batch.
- **Coding agents**: `hercules mcp` and `hercules init --agent claude|codex|cursor`.
- **Tests beyond the UI**: structured API and read-only SQL steps; accessibility, visual
  baseline and layout checks with fixes verified in the page (axe-core bundled).
- **Importers**: v1 projects, OpenAPI 3.x specs and requirement documents.
- **Security scans**: `hercules scan` and `security` steps run the nuclei scanner (an
  optional external tool; `hercules scan --install` downloads a pinned, checksum-checked
  release) against the app under test only: its base URL, or an OpenAPI spec's operations
  sent to it. Intrusive, denial-of-service and fuzzing templates need an explicit opt-in.
  Findings at or above `fail_on` fail the step; they are evidence, counted in `run.json`
  (`security`), JUnit and the UI. Credentials are masked in the command, the output and
  the findings. `hercules doctor` reports the scanner. Replaces the v1 security tools.
- **Export as code**: a passed run becomes a Playwright Test (TypeScript) or pytest-playwright
  (Python) file, or a framework-neutral automation spec (`RunResult.automation`): the actions
  it took, locators proven unique on the live page (frames and shadow DOM included), values
  with secrets as environment references, its checks, API and SQL calls. `hercules export`,
  the `hercules_export_code` MCP tool, `GET /api/runs/{id}/export` and an "Export as code"
  button in the UI. Checks a model judged and steps that cannot be written faithfully are
  kept as TODO comments and listed for review.
- **Plan phase**: before the browser starts, the case becomes an explicit plan
  (`plan.json`, schema `cases/schemas/plan.schema.json`): per step its actions, success
  criteria (author: the case's words; inferred: the model's expectation) with a check form
  evaluated on the settled page, needs and risk flags. The plan comes from the same
  whole-case reading (one structured call per part, cached); the decider audits its
  coverage and gaps are read again; lint reports the model's findings (stray brackets,
  markup in values, ambiguous references) and facts (missing secrets, credentials in URLs,
  unresolved placeholders, query steps with no connection, unconfirmed risky steps).
  Strict mode (`--strict`, `plan.strict`) stops a run with lint errors before the browser
  starts. Review: `plan_review: ask` (the default for drafts) waits in
  `needs_plan_approval`; approve, edit or reject in the UI or with `hercules_approve`;
  approved plans are reused until the case or the model changes. During the run author
  criteria fail their step, unmet inferred ones drive a recovery and are then warnings, and
  every plan change is recorded as an amendment. `hercules plan`, `hercules run --plan`,
  the `hercules_plan` MCP tool, `POST /api/plans`, `GET /api/runs/{id}/plan` and
  `/plan/diff`, a Plan tab in the UI; exports assert author criteria and note inferred
  ones. The daemon's `steps_done` counts finished steps.
- **Evidence**: screenshots, Set-of-Mark images, observations, decisions, step readings,
  console and network logs, `junit.xml` and `run.json` per run.
- **Test clouds**: BrowserStack, Sauce Labs and TestMu AI (formerly LambdaTest). Connect them
  on the tester UI's Integrations screen or with `hercules cloud connect` (keys saved in
  `~/.hercules/clouds.env`, mode 600; environment variables win). Run a passed run's exported
  test on a cloud from the run page or with `hercules cloud run`: web tests in the cloud's
  browsers (Sauce Labs through `saucectl`), native app tests on its devices, with the
  session's status and link on the run page. `hercules cloud bundle` and the UI's download
  write the test as a project with the cloud's CI configuration (`browserstack.yml`,
  `.sauce/config.yml`, `hyperexecute.yaml`). Native app runs on TestMu AI. The `cloud` extra
  installs the runner tools.
- **Telemetry**: anonymous events sent to PostHog (no person profiles, no GeoIP), on by
  default. Opt out with `--no-telemetry` on any command, `HERCULES_TELEMETRY=0`,
  `DO_NOT_TRACK=1` or `hercules setup --telemetry off`.
- **Install in one line**: `uvx testzeus-hercules` installs the `hercules` command, the
  browsers you choose and runs setup; a prompt in the docs lets a coding agent do the same.
  Python 3.13 to 3.15.
- **Browsers**: Chromium, Chrome, Edge, Firefox and WebKit, with Playwright's launch and
  context options (locale, time zone, signed-in state, headers, proxy, ...) in environments,
  exported code and cloud runs. Mobile web on Playwright device profiles; native Android and
  iOS apps through Appium.
- **Exploratory testing**: `hercules explore`, time-boxed bug hunts with reproduced findings.
- **Packaging and releases**: SPDX licence metadata; releases from version tags only, after the
  packages are checked and installed on every supported Python and the test suite passes;
  PyPI trusted publishing with attestations; the Docker image for amd64 and arm64 on Docker
  Hub (`testzeus/hercules`) with SBOM and provenance. CI runs the tests on every pull request.
