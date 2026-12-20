# CAMBER roadmap

This roadmap is organized by the building-analytics capability layers CAMBER is
built on: **ingest → semantic model → computation → FDD → M&V → storage →
reporting → integration → orchestration**. It is intentionally honest about what
exists today versus what is planned; dates are deliberately omitted in favor of
ordered phases. Contributions toward any item are welcome — see
[CONTRIBUTING.md](CONTRIBUTING.md).

## Released — v0.1.0

CAMBER 0.1.0 is **public and installable**: PyPI **`camber-toolkit`** (imports as `camber`),
a multi-arch container image at **`ghcr.io/yroussev/camber`**, and a GitHub release. **~634
tests**, CI on Python 3.10/3.11, runnable examples on public CC-BY datasets (LBNL FDD,
Building Data Genome 2).

0.1.0 shipped well beyond a minimal first cut — **most of the originally-planned Phase-1 and
Phase-2 work, and several capability tracks, landed in it** (kept below, marked `[x]`, as the
delivered record). What it includes, by layer:

- **Ingest** — per-point CSV, wide CSV, Project-Haystack `hisRead` (via an injectable
  transport seam + a phable hookup), SQL/historian (any DB-API), and **read-only network
  adapters: Modbus, MQTT/Sparkplug, BACnet (incl. experimental BACnet/SC), and OPC-UA** —
  read-only by construction, lazy-imported, historian-first posture
  ([SECURITY](docs/SECURITY.md), [INGEST-PROTOCOLS](docs/INGEST-PROTOCOLS.md)). Plus
  data-quality scoring + auditable cleaning, unit normalization, and a **sensor-health /
  data-trust gate** (physical bounds, cross-sensor consistency, drift-vs-reference, mapping
  confidence).
- **Semantic model** — vendor-neutral `Role` vocabulary, mapping provider, entity model +
  completeness validation; **Brick import/export and whole-site round-trip**.
- **FDD** — ASHRAE G36 + PNNL Re-tuning diagnostics; an **11-rule central-plant & hydronic
  library**; a **SOO conformance engine** + packaged G36 clause library; impact
  prioritization, **root-cause grouping**, fault-lifecycle tracking, **per-fault dollar
  economics**, and an accuracy benchmark across three LBNL equipment families with Wilson-CI
  methods validation.
- **M&V** — change-point (2P–5P + zero variants), LBNL TOWT, G14 fit stats + fractional
  savings uncertainty, CUSUM, weather normalization, **normalized annual savings**,
  **non-routine adjustment**, and **IPMVP Option-B retrofit isolation**; CalTRACK alignment +
  eemeter / LBNL-BETTER cross-checks.
- **Commissioning** — RCx / MBCx (`functional_test`, `before_after`, `track_measures`).
- **Money & compliance** — tariff engine + OpenEI URDB + bill validation + ECM NPV/IRR/SIR;
  demand & peak analytics; BPS / EUI compliance.
- **Domain analytics** — Std-55 comfort, IAQ/CO₂ ventilation, cost, carbon, water, load
  profiling, PV (+ pvlib bridge), psychrometrics (+ PsychroLib bridge), lighting.
- **Storage** — partitioned Parquet store with rollups/retention, **year-partition pruning,
  column projection, and a cached catalog**, validated to portfolio scale ([SCALE](docs/SCALE.md)).
- **Reporting / integration / API** — Std-211 audit with prioritized findings, a **portfolio
  rollup ranked by recoverable dollars**, findings→CMMS + notifier, a read-only HTTP API, and
  **viz charts** (load carpet, CUSUM, energy signature).
- **Config-driven runs** — a declarative JSON config runs a whole analysis without a script.
- **Distribution** — slim multi-stage Docker image + compose bundle, `.devcontainer`, a
  tag-driven release workflow (PyPI Trusted Publishing + GHCR), CI.

## Phase 0 — Launch — DONE ✅

- [x] Public GitHub repository (`yroussev/camber`).
- [x] **0.1.0 on PyPI** as `camber-toolkit` via Trusted Publishing (OIDC, no stored token),
      a multi-arch GHCR image, and a GitHub release — all from the tag-driven workflow.
- [x] Discussions enabled (all six categories); issue / PR / discussion templates in place.
- [~] Docs site, conda-forge, repo metadata, PEP-541 — all but PEP-541 are done; see
      **[Packaging & community — current status](#packaging--community--current-status)** below,
      which is the single place this is tracked.

## Delivered — v0.2.0

All five near-term 0.2 items shipped, plus a streaming/grid/carbon analytics tranche and several
platform items pulled forward from *Later — toward 1.0* / *Horizon*.

- [x] **ASHRAE 223P + richer Brick interop** — `interop.semantic223` (site↔223P RDF subset,
      minimal/full profiles) + a broadened role↔Brick map.
- [x] **ASHRAE 62.1 OA-rate + DCV verification** — `camber.ventilation` (VRP `assess_62_1`,
      `assess_dcv`) + rules and `Role.OA_AIRFLOW`.
- [x] **Continuous benchmarking in CI** — `eval.check_against_baseline` gates detector accuracy
      against a committed baseline (`--json`/`--gate`/`--tol`).
- [x] **Outbound integrations** — CMMS work-orders, notifiers (webhook/Slack/Teams/email), and
      findings/metrics export (`camber.integrate`).
- [x] **Interactive visualization MVP** — the `A → B → E → I` slice + a self-contained HTML
      assembler (`report.build_dashboard`).
- [x] **Real-time / streaming** — online M&V (`mandv.online`) + online FDD (`rules.online`).
- [x] **Predictive layer (forecasting)** — `camber.forecast` (seasonal-naïve + drift, backtest,
      learned-normal anomalies); no ML dependency. *(ML-assisted point mapping → 0.4.)*
- [x] **Grid-interactive (GEB)** — `camber.geb` (demand response, flexibility, carbon shift,
      operation-timing score) + **hourly/marginal Scope-2** (`camber.carbon_hourly`).
- [x] **Fault lifecycle at scale** — `camber.faultlifecycle` (persistent store, assignment/status
      workflow, SLA/aging).
- [x] **Plugin API** — `camber.plugins` (entry-point + in-process rules/adapters/reports).
- [~] **Packaged deployments** — reference Kubernetes manifests + a conda recipe *skeleton*
      (`deploy/`). The conda-forge feedstock went live on 2026-09-24; a hosted demo remains.

## Delivered — v0.3.0 (visualization depth)

Deepen the differentiator — *charts and faults are the same artifact* — into a full
**rules-as-a-chart-engine**, dependency-light (matplotlib + stdlib; interactivity is inlined
vanilla JS, no web framework). Continues the Visualizations build order past the MVP (A/B/E/I).

- [x] **Pattern D** — OAT cloud-shape scatter with classification + brush-back (`charts.oat_scatter`).
- [x] **Pattern G** — templated subsystem diagnostic scatters (`charts.diagnostic`).
- [x] **Pattern J** — rules as a chart engine: every rule renders its own evidence
      (`charts.evidence`; the `evidence()` hook), wired into the dashboard.
- [x] **Pattern C** — peer/cohort comparison + a cohort-deviation rule (`charts.cohort`,
      `rules.cohort`).
- [x] **Interactive linking** — a brush-able inline-SVG scatter (`report.linking`); box-select →
      linked timestamp readout.
- [~] **Packaging & community** — tracked in one place now: see
      **[Packaging & community — current status](#packaging--community--current-status)**.

Deferred to **0.4**: grounded agentic query & explanation (NL over the deterministic core, cited),
and ML-assisted point mapping — both behind an optional, provider-agnostic seam.

## Delivered — v0.4.0 (AI-assist: point mapping + grounded agent)

The two deferred AI-assist tracks, built dependency-light and provider-agnostic. Both are
**advisory-only** (never the source of truth, always auditable) and read-only toward the BAS.

- [x] **ML-assisted point mapping** — `camber.mapping_assist`: suggest roles for *unmapped* tags,
      advisory-only (a human-confirmed review list; never mutates a `MappingProvider`). A numpy/stdlib
      `FeatureSuggester` baseline (string + unit + physical-range fit), an optional scikit-learn
      `MLSuggester` behind the `[ml]` extra (no pretrained weights; trains on caller/synthetic labels),
      and an `LLMSuggester` over the agent seam whose proposals are validated + re-scored
      deterministically. See **[MAPPING-ASSIST.md](docs/MAPPING-ASSIST.md)**.
- [x] **Grounded agentic query & explanation** — `camber.agent`: cited explanations of findings and
      NL Q&A over the deterministic layers. A `Context` of citable `Fact`s (order-stable ids),
      number-traceability verification, a deterministic template fallback (fully useful with **no LLM
      wired**), and a fully **provider-agnostic** seam — no vendor named, no SDK, no network; an
      AST guard proves it. See **[AGENT.md](docs/AGENT.md)**.
- [~] **Packaging & community** — tracked in one place now: see
      **[Packaging & community — current status](#packaging--community--current-status)**.

## Delivered — v0.5.0 (deepen FDD + validation; agent CLI + portfolio)

Validation-led: prove the existing suite, then broaden equipment coverage and make the agent
reachable from the terminal.

- [x] **FDD accuracy — prove the whole suite** — `camber.faultlab` + `examples/synthetic_fdd`: a
      deterministic synthetic fault-injection harness scores **24 of 33 single-equipment rules** at
      100% TPR / 0% FPR (up from 2 in the LBNL benchmark), plus a **G36 FC1–FC15** engine harness;
      CI-gated against a committed baseline with an honest scored-vs-fixture coverage table. The
      real-data LBNL benchmark stays for external validity. See **[VALIDATION.md](docs/VALIDATION.md)**.
- [x] **Packaged / DX & refrigerant-side FDD** — new roles (compressor/DX/humidity/heat-pump/approach)
      + templates (**RTU, HeatPump/VRF, DOAS, FCU**) + rules (`compressor_short_cycle`,
      `compressor_staging`, `heatpump_defrost`, `filter_fouling`, `chiller_approach_fouling`). See
      **[FDD-DX.md](docs/FDD-DX.md)**.
- [x] **Agent CLI** — the `camber` console script gains `run` / `report` / `explain` / `ask` / `fleet`
      subcommands (legacy AHU charts under `charts`), with a vendor-neutral `--llm-cmd` seam. See
      **[CLI.md](docs/CLI.md)**.
- [x] **Portfolio triage** — `agent.facts_from_fleet` + multi-site context: grounded portfolio-wide
      Q&A ("which building is worst?").

## Delivered — v0.6.0 (validation & interop completeness)

A consolidation release — finish the validation and interop stories 0.5 opened.

- [x] **FDD hardening → 33/33** — the synthetic accuracy harness (`camber.faultlab`) now scores **every**
      single-equipment rule (fixture-only list empty), 100% TPR / 0% FPR, CI-gated.
      See **[VALIDATION.md](docs/VALIDATION.md)**.
- [x] **Interop round-trips** — Haystack tag→role **import** (`interop.roles_from_haystack` /
      `mapping_from_haystack`, closing the round-trip to Brick parity) + ASHRAE **223P** broadened from
      21 to **44 of 54 roles** (full plant/DX/refrigerant; status/command roles documented as unmapped).
      See **[ONTOLOGY.md](docs/ONTOLOGY.md)**.
- [x] **Broaden the real-data FDD benchmark (Tier 1)** — a hardened fetcher. The planned
      cooling-coil-valve leakage **severity sweep** turned out not to exist: the published leak files at
      010/025/040/050 % are byte-identical, so the benchmark scores the one leak run once.
- [~] **Second labeled dataset (Tier 2)** — a fault-labeled chiller dataset would give the first
      real-data validation of the refrigerant-side rules; **deferred pending a license-clean,
      fault-labeled validation dataset** suitable for clean-room use.

## Delivered — v0.7.0 (IPMVP Option D — calibrated simulation)

- [x] **IPMVP Option D — calibrated simulation** M&V — the last IPMVP boundary. A dependency-light numpy
      1R1C grey-box model (`mandv.rc_model`) calibrated to metered energy (grid-τ + OLS, gated by the
      existing G14 `fit_stats` / hourly-CV(RMSE) acceptance), run as-found vs as-corrected for a modeled
      pre-implementation saving with a G14 uncertainty band — refusing to claim a number when calibration
      fails the gate. **CAMBER now covers IPMVP Options A/B/C/D.** See **[OPTION-D.md](docs/OPTION-D.md)**.

## Delivered — v0.8.0 (cross-panel viz linking + pre-1.0 hardening)

- [x] **Cross-panel interactive linking** — a shared `window.CAMBER` selection bus lets a brush in the
      dashboard scatter propagate to every view: panels B (multitrend) and E (carpet) are inline SVG that
      shade the brushed time ranges / highlight the matching hour×date cells. Vanilla JS, single
      self-contained CSP-safe file. See **[VISUALIZATION.md](docs/VISUALIZATION.md)**.
- [x] **Pre-1.0 stress-test / hardening pass** — dependency-light adversarial generators found and fixed
      real robustness bugs (`load_csv` malformed input, every rule on degenerate frames, M&V degrade-not-
      raise, fleet O(N²)→O(N log N), mapping ReDoS) + a broad determinism sweep. See
      **[VALIDATION.md](docs/VALIDATION.md)**.

## Delivered — v0.9.0 (ingest robustness + BDG2 M&V validation)

- [x] **Ingest robustness across vendor formats** — one shared multi-format timestamp parser
      (`tsparse`: ISO / US / EU-dayfirst / BAS / epoch / Excel-serial) + value/status coercion
      (`coerce`: thousands, null tokens, extended On/Off/Open/Closed/Fault vocab) + named vendor
      **profiles** (`ingest.profiles`) + a **long/tall** CSV adapter + a synthetic per-vendor
      equivalence corpus. Fixes silent misparse traps (EU dates, meridiem-stripping). See
      **[INGEST-FORMATS.md](docs/INGEST-FORMATS.md)**.
- [x] **BDG2 real-data M&V validation** — the M&V analogue of the LBNL FDD benchmark: the ASHRAE G14
      baseline-model acceptance rate across ~2,044 real BDG2 meters (chilled water 36% vs electricity 8%,
      with Wilson CIs), gated in CI against a real committed baseline. See
      **[VALIDATION.md](docs/VALIDATION.md)**.

## Delivered — the 0.10–0.76 series

The named milestones above stop at 0.9 because everything since has landed *under* the Road-to-1.0
umbrella rather than as new milestones. `CHANGELOG.md` is the per-release record; the arcs were:

- **Drift detection** — the largest arc. Six families that ask "has this been *drifting* from its own
  frozen baseline?" rather than "is this value wrong now?": chiller (approach, CW range, tower, head
  pressure, subcooling, superheat, suction pressure), condenser, evaporator, pump/hydronic, AHU
  air-side, and VAV zone-terminal — each with a co-movement roll-up that localizes the drift, a
  frozen-baseline store with a freeze / accept-new-normal policy, and a physics simulator for ROC
  validation. **0.75–0.76** made the whole family reachable from a config and the CLI
  (`camber drift run|report|freeze|list|accept`), which is where it stopped being Python-only.
- **G36 Trim-and-Respond reset analytics** — reset compliance and effectiveness, the **rogue-zone
  census** (which zone monopolizes a reset and drags it), and its common-mode twin **cohort
  starvation**.
- **Topology-aware fleet analytics** — a served-by model populated from Brick / Haystack / naming,
  so fleet rules auto-scope per air handler instead of over the whole building.
- **A sustained real-data validation push** — AHU air-side, VAV zone-terminal, plant-level chiller
  and the generated G36 reset fleet, each scored and CI-gated, converting "synthetic-only" verdicts
  into real-data ones **and stating plainly which ones cannot be converted**. Culminating in
  `camber validate`, one credibility dossier.
- **IPMVP Option-D depth** — 2R2C thermal mass, multi-zone stacked-OLS calibration, an optional
  EnergyPlus cross-validator.
- **A weather-source track** — two keyless providers (NASA POWER's global grid, NOAA/ISD's real
  stations) plus a geocoder, so outdoor conditions can be fetched by address. No new dependency.
- **Platform** — a live web dashboard served by the read-only API (`camber serve`), a one-way
  cybersecure **edge forwarder**, and fault economics extended across the newer families.


## Released — 0.86–0.91 (2026-09-26 and 27)

Three stacked releases; `CHANGELOG.md` has the detail.

- **0.86 — open datasets and the portfolio lifecycle, steps 1–2.** `camber datasets`: seven pinned
  CC-BY / CC-BY-SA entries (the LBNL FDD sets and BDG2) with verified downloads, idempotent ingest
  into the store and label scoring; store-backed config runs. A portfolio workspace with facility
  lifecycle states, registry v2 with tombstones, an audit log and a single-writer lock; fault
  history, drift baselines and tickets keyed by `facility_id`, with `camber portfolio migrate`
  (#18). The catalog's data-issues audit shipped with it (#23–#31): every known problem in the
  published data is described with its evidence and handling, CAMBER's own mapping and assumption
  mistakes are fixed (fan-gated `outdoor_air_fraction` against each unit's own, possibly seasonal,
  minimum OA; the BDG2 cleaned meters; `rate_to_energy` gaps), and the LBNL / BDG2 benchmark
  baselines were refreshed with the maintainer's sign-off (#30).
- **0.87 — M&V that does not extrapolate silently (#20)** and the rebaselining foundations (#21,
  phase 21a): coverage grading that widens or declines extrapolated savings, lossless model
  serialisation, coefficient p-values and the DOE SEP validity verdict, backcast savings, an exact
  uncertainty kernel and multi-step non-routine event detection.
- **0.88 — the RCx report** (`camber report --layout rcx`) and its linked-issue layer, with rules
  that judge fan-on samples and evidence charts that match their verdicts.
- **0.89 — catalog release 2:** the research-only tier, manual-download entries, the `xlsx` extra,
  Brick grouping, one reconciled ingest design for real-building source layouts and 14 new entries
  (21 in all), with the first real labelled multi-zone VAV result in `docs/VALIDATION.md` (ORNL).
  Fixes #34 and #36.
- **0.90 — M&V rebaselining, the rest of #21:** SEP methods (forecast, backcast, standard
  conditions, chaining) with method selection that only proposes; the non-routine and static-factor
  adjustments ledger; versioned M&V baselines with an audited rebaseline policy and `camber mv`;
  the change-point + driver model on the config path; and a BDG2 savings benchmark with the
  published placebo result (bands carry model error only). #46–#49.
- **0.90.1 — patch:** nine fixes found on real data (#51–#59): UTC timestamps converted to the site
  time zone, autocorrelation on monthly and billing data, weather falling back to bias-corrected NASA
  POWER (whose client now requests UTC), sensor-trust and rule-verdict fixes, and billing-period series.
- **0.91 — real-data correctness:** the G36 engine gates on the supply fan, handles cooling-only
  AHUs, applies G36 ModeDelay / AlarmDelay and runs as the `g36_afdd` rule (#60); one
  equipment-class table and config topology (#61); chilled-water supply tracking with the plant
  linked as the upstream cause of warm supply air (#62); economizer, reheat and reset misreads
  (#63); RCx speed, plant weeks and G36 advice only with a declared sequence (#35, #32); VALIDATION
  cells (#33). Follow-ups: #65, #66, #67 (all fixed in 0.92).

## Next

Version numbers are given only where a release is already planned.

- **Dataset catalog, the remaining releases.** The next releases:
  - **0.92 — detection gaps on the complete catalog data** (released 2026-10-03):
    - plant detectors: boiler combustion-efficiency drift (#13), tower fouling from fan effort
      (#14) and the condenser-water bypass leak with two new roles (#15), scored on the LBNL plants
      in [PLANT-DETECTORS.md](docs/PLANT-DETECTORS.md);
    - sensor trust: a plant run gate, an OAT cross-check without a reference and chiller power as
      a run signal (#66); copied points and the mixed-air flow balance (#16);
    - the system-level ASHRAE 62.1 VRP, `Vot = Vou / Ev` per air handler (#17); the G36 SAT reset
      read as SAT falling with OAT (#65); the plant link reads FC13's own hours (#67);
    - days-weighted billing fits, the config billing path and weather fallbacks with an hour-of-day
      correction and Open-Meteo (#64);
    - benchmark target lists made explicit and the series fan-powered boxes scored (#11, #12);
      the synthetic baseline refreshed for `condenser_bypass_leak` with sign-off;
    - #50: the `lbnl-b59` meters as a data-issues teaching case, and two open meter datasets,
      `valladolid-uva` (the real-data SEP chaining case; results pending sign-off) and
      `cofactor-drammen`.
  - **0.93 — hardening from real data, and the refrigerant cluster** (released 2026-10-03).
    Closes #6, #37–#44, #68 and #70:
    - [x] #43 `night_weekend_setback` reads a fan cycling to hold the setback as a working setback;
    - [x] #42 `leaking_valve` allows for fan heat and judges each coil on its own leaving-air
      sensor (the new `heat_coil_leaving_temp` / `cool_coil_leaving_temp` roles);
    - [x] #44 `reheat_capacity_shortfall`, a VAV zone below setpoint with its reheat saturated;
    - [x] #41 `simultaneous_heat_cool` tells dehumidification with reheat from coil fighting;
    - [x] #37 DCV verification within the hour of day, with OA-damper and fan-speed fallbacks;
    - [x] #38 `co2_ventilation` leaves economizer hours out, and the `co2_ventilation_system` fleet
      rule;
    - [x] #68 daylight-saving day lengths, holiday calendars and a break-day driver for M&V;
    - [x] #70 the energy-units follow-ups (mv report, fleet EUI, trended gas volume, carbon);
    - [x] #39 `camber.refrigerant` (R-410A, R-744, R-134a, R-22, R-32 saturation);
    - [x] #40 DX / heat-pump charge and airflow rules, three-point water-source heat-pump rules and
      the `dx` / `source_loop` families;
    - [x] #6 the discharge-superheat drift detector;
    - the synthetic baseline refreshed for the six new single-equipment rules with sign-off.
  - **0.94** (released 2026-10-03) — bill-based M&V (#72): versioned billing baselines, calendarization, cost, and
    statistically selected degree-day bases; weather for non-public sites with privacy guardrails
    (#73).
  - **0.95 — bill-based M&V follow-ups and the portfolio lifecycle, steps 3–5** (released
    2026-10-03). Closes #74 and #18:
    - [x] #74 a searched rebaseline window of whole bills, an opt-in bill step test for trigger T1
      (calibrated to a 5% false-alarm rate per meter over 36 bills), and the degree-day model at
      the selected bases as a candidate in the SEP method proposal;
    - [x] #18 step 3: `camber facility offboard | archive | restore | purge` with verified export
      bundles, crash-safe swaps and `Portfolio.recover`;
    - [x] #18 step 4: `year=/month=` store partitions with `camber store migrate-partitions`, and
      `camber retention show | set | override | hold | release | apply` (roll up, verify, then
      prune; legal hold > facility override > default);
    - [x] #18 step 5: edge reconciliation, quarantine, device decommissioning, spool compaction
      and bucket lifecycle rules generated from the retention policy document;
    - [x] integration: the edge forwarder writes `year=/month=` keys (legacy keys still read),
      edge uses public audited `Portfolio.audit` / `note_edge_device`, and end-to-end tests
      drive the real offboard / archive / purge transitions. Fixes found on the way: repeated
      partition migration, late uploads into rolled-up months, archived-write refusal, and purge
      of quarantined uploads.
  - **0.96 — `camber lab`, BTS and the point-role suggester, report fixes** (released
    2026-10-03). Closes #75, #45, #76, #77 and #78:
    - [x] #77 `camber lab`, a loopback-only local catalog UI with fetch and ingest jobs, the
      research-only acknowledgement and workspace registration (`camber serve` stays GET-only);
    - [x] #75 the BTS catalog entry (three real buildings, Brick-labelled) and the
      `brick_streams` ingest adapter;
    - [x] #45 time-series evidence for point-role suggestion, evaluated on BTS with the names
      hidden, on real published point names and on synthetic vendor-style names (no gated
      benchmark);
    - [x] #76 a site-keyed fault run no longer resolves other sites' faults;
    - [x] #78 recommended actions follow the cause, trend-only reports are titled "Building
      analytics report", a trend viewer with one panel per unit, and linked PNNL Building
      Re-tuning references;
    - [x] integration: the trend viewer shows site time labelled with the facility's zone (a UTC
      toggle; UTC when no zone is recorded) and count units (`occupancy` in persons).
  - **0.97 — the PNNL re-tuning workbook** (released 2026-10-03).
    Closes #79, #80, #81, #82 and #83: 19 exercises, each with a page,
    an instructor key and an answer-key test on a synthetic stand-in (offline) and on the real
    catalog data (`-m network`):
    - [x] #79 the framework: curriculum map, exercise template, instructor page, answer-key
      harness, PNNL links from the reference registry, catalog `exercise` links served offline by
      `camber lab`, exercise config templates, and the worked example `air-economizer`;
    - [x] #80 the air side: supply-air reset, static pressure, heating and cooling, the
      economizer on a real unlabelled unit, and scheduling;
    - [x] #81 terminal units and ventilation: reheat and overcooling, one bad box, saturated
      reheat, DCV, and minimum outdoor air with the 62.1 system procedure;
    - [x] #82 the central plant: chiller efficiency, the cooling tower, chilled-water reset and
      pumping, the boiler plant, and sensor faults against equipment faults (plus the
      `lbnl-chiller` pump and DP roles);
    - [x] #83 data quality, energy charting, M&V baselines and the capstone;
    - [x] integration: the network tests ingest each run's subset into its own store, skip a
      manual dataset without local files, and list the files `CAMBER_WORKBOOK_FROM_DIR` needs.
  - **0.98 — hardening from the workbook** (released 2026-10-03). Closes #84, #85, #86, #87,
    #88, #89, #90, #91, #92, #93 and #94, built in
    three waves:
    - [x] #84 the air side: occupancy-gated damper census and `supply_air_control`, the share
      gate, and the measured fan heat in `leaking_valve`;
    - [x] #85 terminal units and ventilation: `actuator_stuck`, the reheat valve position and box
      fan heat, the heating shortfall graded on share, opt-in cohort grouping and normalisation,
      and the reheat-divergence repair advice;
    - [x] #86 the central plant: the chilled-water reset's sign and constant-flow plants, the
      learned pump VFD floor, boiler firing from the gas input, `roles_any_of`, and declared
      drift references;
    - [x] #87 sensor health: per-mode outliers on fan-less units (decision a), stray rows,
      clipped readings and scheduled status points;
    - [x] #88 the RCx report: cause-led issues, the "Checks not evaluated" table, M&V data
      sufficiency, and the "Verify on site" walk-down checklist;
    - [x] #89 references and the catalog: more PNNL re-tuning links, and `ornl-frp-vav`
      declares `actuator_stuck` as its scored detector;
    - [x] #90 the documented parameter registry (`camber rules params`, `docs/THRESHOLDS.md`,
      `docs/TUNING.md`) and YAML configs;
    - [x] #91 one 60 °F free-cooling high limit; #92 `site_elevation_ft` for derived wet-bulbs;
      #93 named fan-off hours and the opt-in `below_floor_fault_hours` in `dcv_verification`;
    - [x] approved benchmark decisions: S1 the calibrated `lbnl-sdahu` leak test (LBNL baseline
      moves), S2 the healthy synthetic chilled-water reset runs the right way (no key moves), S3
      `actuator_stuck` as a scored synthetic rule (46 scored rules, new TPR/FPR keys), S4 a
      declared, never-stored drift reference.
  - **0.99 — open-fdd interop and G36 heating at minimum OA** (released 2026-10-03).
    Builds #22 items 1–4 and closes #95:
    - [x] #22 item 1, the G36 cross-check: CAMBER `g36_afdd` against open-fdd's pandas and SQL
      engines (commit `32a6d44`, PyPI 4.4.9) on `lbnl-sdahu` and `lbnl-ddahu`, with a reusable
      harness, synthetic probes and committed results;
    - [x] #22 item 2, the importer: `camber interop openfdd` reads an open-fdd building package
      or its historian Parquet layout into a store or workspace;
    - [x] #22 item 3, a findings-exchange JSON (draft 0.1), engine-labelled;
    - [x] #22 item 4, a versioned open-fdd → CAMBER role crosswalk;
    - [x] #95 G36 heating (OS#1) needs the OA damper at its minimum, like free cooling (#94);
    - [x] integration: the cross-check re-run with #95, and a "For open-fdd users" entry point in
      `docs/ECOSYSTEM.md`.
  - **0.99.1 — patch:** `/facilities` and the trend viewer report the site zone of an
    open-fdd-ingested facility, including one ingested with 0.99.0 (#96).
  - **0.100 — follow-ups from 0.99** (released 2026-10-04). Closes #97–#104:
    - [x] #97 `g36_afdd` FC6 against a seasonal minimum OA, used by the `lbnl-ddahu` template;
    - [x] #98 `lbnl-ddahu` maps its cold-deck SAT setpoint (FC9, FC11 and FC13 evaluated);
    - [x] #99 `reheat_penalty` `box_type` caps the fan-heat estimate by box;
    - [x] #100 opt-in `coil_leak_drift` against the unit's own baseline (measured, not gated);
    - [x] #101 a member's equipment-level cause heads an RCx issue; the `lbnl-ddahu` and
      `lbnl-sdahu` templates run `free_cooling_missed`;
    - [x] #102 suggester vocabulary from public conventions and a weather-station guard;
    - [x] #103 setpoint-level grouping for the sensor-health outlier read, measured and rejected;
    - [x] #104 config runs resolve the facility time zone the way the read API does;
    - [x] integration: the open-fdd cross-check re-run on the merged code, and the suggester
      tables reconciled.
  - **0.101 — seasonal damper minimum, data-led role suggestions, walk-down follows the heading**
    (released 2026-10-04). Closes #105–#109:
    - [x] #105 `g36_afdd` takes a seasonal OA damper minimum (`oa_damper_min_by_month`), used by
      the `lbnl-ddahu` template (45 %, 28 % in June to August);
    - [x] #106 time-series suggester step 1: held-out names with their data, a setpoint guard and
      a range check without a unit;
    - [x] #107 the point-role suggester reads the data by default when a series is passed
      (`use_timeseries=False` opts out);
    - [x] #108 the walk-down's equipment item follows the cause that heads the RCx issue;
    - [x] #109 the open-fdd cross-check leaves the per-verdict list out of its JSON by default;
    - [x] integration: the open-fdd cross-check re-run on the merged code.
  - **0.102 — follow-ups from 0.101, docs charts, lab guide, lab access token** (released 2026-10-10). Closes #110–#121, #127:
    - [x] #110 the suggester's unitless range check no longer overturns a strong name on a dirty
      series (dropout zeros ignored; a strong name keeps at least 75 % of its score);
    - [x] #111 the `air-economizer` exercise teaches the economizer low-limit lockout; the capstone
      adopts it;
    - [x] #112 the RCx report ranks uncosted issues of one severity by confidence before the key.
    - [x] #113 sample charts and screenshots across the docs, rendered by `scripts/docs_figures.py`;
    - [x] #114–#117, #119 evidence charts shade what each rule flags, with role names and units;
    - [x] #118 a stuck supply-air sensor on a scheduled fan is flagged across fan-off spans;
    - [x] #120 `free_cooling_missed` is fan-gated; workbook answers updated;
    - [x] #121 `docs/LAB.md`, a step-by-step guide to `camber lab`;
    - [x] #127 `camber lab` requires a per-run access token on every route.
  - **0.103 — numpy 2, `camber serve` hardening, viewer and lab, reproducible stores, HW pump lockout** (released 2026-10-11). Closes #122–#126, #128–#130, #132, #133:
    - [x] #122 trend viewer: whole span with min/max thinning, date range, brush-to-zoom, honest time axis;
    - [x] #123, #125 lab: disk check, extras gating, remove / from-folder / force, evidence in its report;
    - [x] #124, #126 locks on plain stores and caches, a read-only shared cache, no ingest DtypeWarning;
    - [x] #128 `camber serve` Host allowlist (default on) and opt-in `--auth token`;
    - [x] #129 numpy>=2 (breaking) and numpy-2 dependency floors;
    - [x] #130 byte-reproducible store part files;
    - [x] #132 `hw_pump_summer_lockout`, a gated synthetic scenario;
    - [x] #133 a `synthetic` catalog kind and the `plant-lockout` exercise.
  - **0.104 — `camber serve` cross-site check, store locks, store verify/normalize, coarse-trend start counts, size-relative pump gates** (released 2026-10-17). Closes #134–#139, #141, #143, #150:
    - [x] #134 `camber serve` refuses cross-site requests; `--auth none`; token-by-default deprecation notice;
    - [x] #135 every plain-store write takes the store lock; `--lock-timeout`;
    - [x] #136 canonical edge parts; `camber store verify` / `normalize`;
    - [x] #137 two synthetic plant cases and the `plant-boiler-cycling` / `plant-chiller-staging` exercises;
    - [x] #138 README images render on PyPI;
    - [x] #139 flaky portfolio-migrate test;
    - [x] #141 a catalog rebuild no longer hides a racing write;
    - [x] #143 start counts on coarse trends; resampled run status no longer hides short cycling;
    - [x] #150 pump and loop drift gates scale to the pump; constant-speed pumps.
  - **0.105 — faithful CalTRACK 2.0, M&V names registry, TOWT RMV2.0, M&V data handling, hot-water pump drift, four synthetic exercises** (released 2026-10-17). Closes #144–#149, #151–#180:
    - [x] #144–#147 synthetic G36 VAV fleet, two-chiller plant, AHU maintenance and heat-pump entries with workbook exercises;
    - [x] #148, #149, #153 plant-rule context, duty-weighted HW pump lockout, neutral ok loop ΔT wording;
    - [x] #151 trust score checks the mixed-air order without airflow stations;
    - [x] #152 pump and loop drift on hot-water loops;
    - [x] #154, #155, #162, #165, #176–#178 TOWT: unseen-bin fallback, non-negative predictions, fixed knots and recency weighting, the RMV2.0 variant;
    - [x] #156, #166, #167, #170, #171 CalTRACK 2.0 Daily, Billing and Hourly; the look-alikes renamed;
    - [x] #157–#159, #168, #169 day coverage, DST fall-back hour, temperature screens at fit and prediction;
    - [x] #160, #161, #172, #173, #175 clearer fit errors; long-horizon forecast warning;
    - [x] #163, #174, #179 M&V names registry with industry-standard names and citations;
    - [x] #164 `lbnl-chiller` pump rules read pump data;
    - [x] #180 pump DP-reset rules judge only running hours.
  - **0.106 — rule fixes from the synthetic lab cases; drift wording that matches the verdict** (released 2026-10-17). Closes #181–#190:
    - [x] #181, #182 `filter_fouling` and `control_hunting` on fan-on samples; hunting resolution ceiling;
    - [x] #183 `chiller_staging_fleet` counts only chillers, declared capacity, sample counts renamed (breaking);
    - [x] #184 `cw_flow`, loop run gates, approach gate, tower drift on variable condenser flow, applicable-equipment scoring;
    - [x] #185 heat-pump rules: coarse trends, defrost, capacity verdict wording, staging while running;
    - [x] #186 G36 zone-fleet rules: `airflow_min_sp`, mixed heating/cooling hours, high heating loop, reset and cohort edges;
    - [x] #187, #189 `ok` drift findings name no fault;
    - [x] #188 the drift reference declines only the detectors it could run;
    - [x] #190 tower-approach and head-pressure drift say which way the signal moved.
  - **0.107 — RCx next phase, edge dedupe, audit fixes** (released 2026-10-17). Closes #142, #194–#225:
    - [x] #194 grounded generated prose with a cited fact index (off by default);
    - [x] #195 excess-outside-air cost;
    - [x] #196 AHU-to-VAV cause chains from the served-by topology;
    - [x] #197 direct PDF output (optional `pdf` extra);
    - [x] #142 byte-independent dedupe at landing; canonical forwarder parts;
    - [x] #198–#204 rule gating and ok wording (airflow, valves, CO2 occupancy, DX, tower, static reset);
    - [x] #205–#211, #225 M&V report and fleet report agree with `mv run`;
    - [x] #212–#218 lifecycle and legal holds on every path, crash-safe ingest swap, one-line CLI errors, server error bodies;
    - [x] #221 `camber serve` token auth by default on loopback;
    - [x] #219, #220, #222–#224 docs checked by tests: examples, CLI flags, references, API-stability ledger.
  - **0.108 — Audit II, 0.107 follow-ups, G36 fleet v3, three synthetic cases, sensor references** (released 2026-10-17). Closes #226, #228–#265, #267–#269:
    - [x] #226, #238, #239, #241 G36 fleet generator v3, box rules on the fleet, zone-fleet rule fixes, `rcx-cause-chains`;
    - [x] #228–#230, #233, #242–#249 edge: growing-month replace and merge, reconcile dedupe, inbox default, dead letters, BACnet and Haystack readers, config validation;
    - [x] #234–#237, #240 plant, heat-pump and boiler rule fixes;
    - [x] #250–#257 legal holds and lifecycle on every path, Brick and Haystack interop;
    - [x] #258–#265 charts and reports: evidence shading, UTF-8, escaping, carpets;
    - [x] #231, #232 a worked prose example; docstring citation check;
    - [x] #267–#269 sensor references for any point, cost-only inputs at risk, reset target naming; `air-excess-oa-cost`, `data-sensor-conditional`.
  - **0.109 — the 0.108 removals, edge high-water mark** (released 2026-10-24). Closes #266, #271, #272:
    - [x] #271 unknown edge-config keys refused;
    - [x] #272 the `*_g36_target` metric aliases removed;
    - [x] #266 a persisted per-point high-water mark, so a forwarder poll sends only what is new.
  - **0.109.1 — store fix** (released 2026-10-24). Closes #274: a concurrent reader never opens a half-written part.
  - **0.110 — an MCP server over a capability registry** (released 2026-10-25). Closes #275–#278:
    - [x] #275 the read-only capability registry, with the allowlist, NC/ND refusal, trust floor, caps and citation checks in one place;
    - [x] #276 no-persist runs (`persist=False`, `--no-persist`);
    - [x] #277 `camber mcp` over stdio, MCP 2026-07-28 and 2025-11-25;
    - [x] #278 13 read-only capabilities and 8 prompts.
  - **0.111 — the MCP server hardened by a five-round acceptance test** (released 2026-10-31). Closes #282–#293, #295–#304, #306–#318, #320, #321:
    - [x] #289–#293, #295–#304 the 0.110.0 findings: protocol, killable workers, paging, the trust floor, errors, redaction, notices;
    - [x] #306–#314 round 2: a fenced re-ingest, fact ids, validation, workers, judged samples, sensor references;
    - [x] #315–#318, #320, #321 rounds 3–5: config types, workers, fence edge cases, citations, gating.
  - **0.112 — `check_citations` judges what a sentence says, measured on 1,082 drafts** (released 2026-11-21). Closes #294, #319, #322, #324–#326, #328–#342:
    - [x] #294, #328, #332, #336, #338–#342 citation strength: facts the model sees, claims read against their facts, `not_judged`, never a checked claim;
    - [x] #319, #329, #334 research-only provenance in the stored part files;
    - [x] #322, #324–#326, #330, #331, #333, #335, #337 the 0.111 leftovers, the store lock, `structuredContent` hosts and page sizes.
  - **0.113 — `camber a2a`, an A2A server over the capability registry** (released 2026-12-06). Closes #323, #343; #280 phase 1:
    - [x] #280 phase 1: `camber a2a`, A2A 1.0 over JSON-RPC, the skills `rcx-report` and `findings`, the `grounded-facts` extension (provisional);
    - [x] #343 MCP errors and failed A2A tasks carry the notices that apply;
    - [x] #323 a stuck sensor no longer stops `camber report`;
    - [x] the LBNL RMV2.0 TOWT is the recommended hourly baseline (opt-in `model="towt_rmv2"`).
  - **0.114 — A2A streams and peers, the citation checker on a fresh batch, the RMV2.0 band** (released 2026-12-19). Closes #280, #346:
    - [x] #280 phase 2: SSE streams, per-peer tokens and facility scopes, the `mv-savings` and `sensor-trust` skills;
    - [x] #344 progress: 93 corpus gaps closed; held out, 0.5% of true cited sentences removed (target 10% met), 3.6% of false ones kept (target 1% at the upper bound not met);
    - [x] #346 RMV2.0's band and gate on its out-of-sample error, and an opt-in drift band for hourly savings.
- **open-fdd integration (#22):** items 1–4 are built for 0.99 (above), at the file and process
  boundary; the shared findings format and the crosswalk stay drafts until the open-fdd
  maintainers have reviewed them.
- **Next — 0.115:** the citation checker's false-kept target (#344: at most 1% at the 95% upper bound) and its 148 open corpus gaps. MCP Tasks (#279) is not scheduled yet.


## Road to 1.0

The capability surface is broad and now hardened; 1.0 is a consolidation, not new features.

- [x] **API stability + deprecation policy** (0.9.2) — public API surface settled: `__all__`
      across every subpackage + all 70 flat modules, a written contract + deprecation policy in
      **[API-STABILITY.md](docs/API-STABILITY.md)**, `camber._deprecation` machinery, and a
      snapshot test (`tests/test_public_api.py`) that fails on any unreviewed surface change.
- [x] **Docs completeness** pass (the MkDocs nav covers the published tree; internal notes excluded).
      Publishing the site is the one remaining owner action — see the status block below.
- [~] **Packaging & community** — see the status block below.
- [~] **Labeled chiller benchmark** — the plant-level chiller/tower detectors are now real-data-scored
      on the CC-BY LBNL chiller-plant subset (`fetch.py --chiller`); the refrigerant-side family stays
      synthetic-only pending a license-clean set with refrigerant points (carried from 0.6).
- [x] **Labeled multi-zone VAV fleet** — no vendorable real fleet exists, so the rogue/cohort/reset
      family is validated on a *generated* G36 Trim-&-Respond fleet (`camber.fleetlab` +
      `examples/fleet_fdd`), CI-gated, with correct-attribution scoring. See
      [VALIDATION.md](docs/VALIDATION.md).
- [x] **Option D depth** — a **2R2C** thermal-mass grey-box (`RC2Model`/`calibrate2`), **multi-zone**
      stacked-OLS calibration (`calibrate_zones`/`MultiZoneModel`), and an optional **EnergyPlus**
      `[energyplus]` cross-validator (`interop.energyplus.compare_option_d`, injectable runner) — all
      preserving the grid-nonlinear/OLS-linear/G14 invariant. See [docs/OPTION-D.md](docs/OPTION-D.md).

### Packaging & community — current status

This was previously restated in four places, each drifting out of date. It is tracked **here only**.

| Item | State |
|---|---|
| GitHub **Discussions** | **Enabled**, with all six categories created. Remaining: post the pinned welcome from `docs/dev/DISCUSSIONS-WELCOME.md`. |
| **conda-forge** | **Live** (2026-09-24) — `conda-forge/staged-recipes#34742` merged and [`camber-toolkit-feedstock`](https://github.com/conda-forge/camber-toolkit-feedstock) now builds `conda install -c conda-forge camber-toolkit`. New releases arrive as version-bump PRs on the feedstock; `deploy/conda/recipe.yaml` is a mirror of its recipe. (The staged-recipes `win_64` build is what caught the 0.74.1 cp1252 CLI bug.) |
| **PEP-541** `camber` name | **Filed** 2026-06-13 — `pypi/support#11042`, still open with the PyPI admins. `camber-toolkit` is the permanent distribution name either way. See `docs/dev/PEP-541-REQUEST.md`. |
| **MkDocs site** | **Live** at <https://yroussev.github.io/camber/> (2026-09-08). The push trigger on `pages.yml` is armed, so docs changes on `main` republish automatically. |
| Repo **description + topics** | **Set** (2026-09-08). |

Everything that was ours to finish is done except the Discussions welcome post; the only item waiting on
someone outside the repo is the PEP-541 request (a PyPI admin).


## Delivered in 0.1.0 — diagnosis depth & portfolio  *(originally Phase 1)*

Sharpen the "diagnosis, not just detection" edge and scale to many buildings — all shipped in
0.1.0.

- [x] **Root-cause grouping** — cluster co-occurring findings on an equipment into
      one likely root cause (e.g. SAT/overcooling → reheat → simultaneous H/C).
      (`rules.triage.group_findings`)
- [x] **Fleet / portfolio rollup** — cross-building summary: fault counts by
      severity per site, top fleet-wide findings, and cross-sectional EUI
      benchmarking (percentile vs peers). (`report.fleet`)
- [x] **M&V non-routine adjustment** — flag baseline anomalies (shutdowns, etc.) as
      residual outliers and optionally exclude them before refitting, so savings
      aren't corrupted. (`mandv.nonroutine`, `daily_changepoint_savings(exclude_non_routine=)`)
- [x] **Rule-library benchmark** — generalized multi-detector harness
      (`eval.benchmark`: per-detector confusion + correct-diagnosis) scores the
      detector suite across **three LBNL equipment families** — single-duct AHU,
      fan-coil unit, and dual-duct AHU (`examples/lbnl_fdd/benchmark.py`) — with the
      same rules and only the mapping config changing. It measures both the reach
      (100% TPR / 0% FPR on SDAHU + FCU dampers) and the honest limits (the
      modulating-valve leak under-fires; OA-fraction degrades on dual-duct AHUs).
- [x] **Config-driven runs** — a single declarative JSON config (source → mapping →
      equipment → rules → report) runs a whole analysis without a script
      (`camber.config`, `python -m camber.config run.json`).

## Delivered in 0.1.0 — breadth, rigor & distribution  *(originally Phase 2)*

Mature OSS integrated as **optional extras** rather than reinvented — see
[docs/ECOSYSTEM.md](docs/ECOSYSTEM.md) for the fork-vs-depend analysis. All of the below
shipped in 0.1.0; the two `[~]` items state their remainders inline.

- [~] **More ingest adapters** — *Shipped:* a SQL/historian reader (`camber.ingest.sql`),
      and **read-only network protocol adapters** — Modbus TCP (`[modbus]`, pymodbus),
      MQTT/Sparkplug streaming (`[mqtt]`, paho-mqtt), and BACnet incl. **experimental,
      cert-gated BACnet/SC** (`[bacnet]`, bacpypes3). Each is read-only *by construction*
      (AST-asserted no write/command service), lazy-imports its library, and uses an
      injectable client so the data-shaping cores are fully tested without a network. Posture,
      threat model, and BACnet/SC details in [docs/SECURITY.md](docs/SECURITY.md) +
      [docs/INGEST-PROTOCOLS.md](docs/INGEST-PROTOCOLS.md); historian/SQL/Haystack remains the
      recommended path (NIST SP 800-82). Now also an **OPC-UA** adapter (`[opcua]`, asyncua —
      LGPL kept as a dynamic-only dep): read-only value/history reads with a secure-by-design
      `OpcUaSecurity` config. The `[haystack]` client is now wired end-to-end through the
      transport seam: `parse_his_grid` consumes a native typed-client Grid (object `.rows`,
      `datetime`/`Number` values), and `phable_transport` is the one-line hookup for phable
      (pyhaystack via `client_transport`). The ingest layer is complete.
- [~] **Full ontology interop** — *Shipped:* whole-site Brick round-trip
      (`camber.interop.site_model`: `site_to_ttl` / `site_from_ttl` over Site→Equip→Point
      with relationships, reusing the existing role↔Brick maps; minimal parser default,
      rdflib optional) — beyond the prior point→role mapping. Remaining: richer Brick
      coverage and ASHRAE 223P mapping.
- [x] **M&V Option B + CalTRACK alignment** — weather-**normalized annual savings**
      (`camber.mandv.normalized`: project baseline + reporting models onto a typical year,
      difference the NAC, with a G14 Annex-B uncertainty band), and **retrofit isolation**
      (`camber.mandv.retrofit_isolation`): a generic `fit_driver_model` (affine OLS on a
      system's own driver — runtime, load, tons, or OAT — not just weather) feeds
      `isolation_savings` (sub-meter avoided energy + FSU + model-acceptance gate) and
      `isolation_normalized_savings` (normalized to a fixed reference driver set), reusing the
      same G14 machinery at the narrower Option-B boundary. CalTRACK terminology + eemeter
      cross-check documented in [docs/MANDV.md](docs/MANDV.md).
- [x] **Optional analytics backends** — `camber.interop.pvlib_bridge` (`[pv]`,
      BSD-3): GHI/DNI/DHI→plane-of-array transposition and temperature-aware PVWatts yield
      beyond `camber.pv`'s flat-PR monitoring, with a `compare_expected` that surfaces the
      temperature derate. `camber.interop.psychro` (`[psychro]`, MIT): exact ASHRAE
      psychrometrics (dew point, humidity ratio, enthalpy) plus `compare_wetbulb` validating
      the dep-free Stull wet-bulb (~±1 °F). Both lazy-imported; core stays dependency-free.
- [x] **Fault economics** — `camber.fault_economics`: converts a Finding's intensity
      metric (% of operating hours) plus equipment sizing into an estimated annual energy
      waste and prices it (`estimate_cost`/`cost_findings`), with per-archetype models
      (simultaneous-H/C & reheat gas, chiller kW/ton excess, cooling-tower approach, pump
      riding-the-curve, duct-static fan, boiler short-cycle). `rank_by_cost` orders faults by
      dollars across severity; `annotate_costs` feeds the existing severity-first prioritizer
      so it ranks within a tier by money. Triage-grade and fully transparent: every estimate
      carries its `basis` + `assumptions`, and returns *uncosted* (naming the missing input)
      rather than fabricating when sizing is absent. (Audit-grade savings remain the
      M&V/ECM track.)
- [~] **Visualization** — *Shipped:* `camber.charts.carpet` (load carpet — an hour-of-day
      × date heatmap that exposes occupancy bands, weekend setback, and stuck-on days at a
      glance), `camber.charts.cusum_chart` (the CUSUM savings/waste trajectory with optional
      control limits), and `camber.charts.energy_signature` (energy-vs-temperature scatter
      with the fitted change-point model and balance point(s) overlaid). All follow the
      draw-on-an-Axes convention. Portfolio rollup shipped too: `report.fleet` now ranks the
      fleet by estimated recoverable **dollars** (via `fault_economics`) alongside the
      cross-sectional EUI benchmark and fault rollup (text/HTML).
- [x] **Distribution & Docker** — multi-stage `Dockerfile` (slim, non-root `runtime`
      image serving the read-only API + a `test` stage proving the wheel); `docker compose`
      bundle (`api`/`tool`/`tests`); a tag-driven release workflow that publishes to PyPI via
      **Trusted Publishing (OIDC)** and pushes a **multi-arch image (amd64+arm64) to GHCR**,
      gated on the suite, then cuts a GitHub Release; a `.devcontainer`; and `DOCKER.md`.
- [x] **Scale** — tuned the store/readers for portfolio scale: **year-partition pruning**
      from the ts range (a one-month query across a multi-year store opens only the relevant
      year), **column projection** (`points()` reads only the catalog columns, `read_role_frame`
      only ts/role/value), and a **fast-path pivot** when observations are unique. A synthetic
      generator + benchmark (`python -m camber.store.bench`) and `tests/test_store_scale.py`
      prove pruning/projection mechanically; a single-equipment read stays ~flat as the
      portfolio grows. Plus a **cached catalog** (`_catalog.json`, invalidate-on-write +
      rebuild-on-read) so `points()` is served from an index instead of a partition scan
      (~22 ms warm vs a ~3.5 s rebuild), with writes kept cheap. See [docs/SCALE.md](docs/SCALE.md).

## Later — toward 1.0

(Continuous-benchmark CI and outbound integrations shipped in **0.2.0**. Real-time/streaming,
fault-lifecycle-at-scale, and the plugin API also landed in 0.2.0.)

- [x] **Interactive dashboards / web UI** — the self-contained HTML dashboard (A/B/E/I + evidence
      + a brush-able scatter) shipped in 0.2/0.3; a **live web UI** with cross-panel linking now
      ships too (`camber.api.ui`, `GET /ui` / `camber serve`) — vanilla-JS, polling, `window.CAMBER`
      linking. A live carpet panel + agent narration remain nice-to-haves.
- [x] **Agentic query & triage** — natural-language questions over the model and
      history, and plain-language fault explanations — strictly grounded in the
      deterministic layers, citing the rule + data behind every claim (never the
      source of truth, always auditable). Shipped in **0.4.0** (`camber.agent`), with a
      CLI + portfolio triage in **0.5.0**.
- [x] **Automated system optimization (ASO) hooks** — from diagnosis to suggested
      setpoint/sequence changes (advisory, human-in-the-loop). Shipped in **0.3.0**
      (`camber.aso` + `camber.actionplan`).
- [x] **Real-time / streaming** — online M&V + online FDD on live feeds (0.2.0).
- [x] **Fault lifecycle at scale** — persistent store + assignment/SLA/aging (0.2.0).
- [x] **Plugin API** — entry-point + in-process extension points (0.2.0).
- [~] **Packaged deployments** — reference Kubernetes manifests + a conda recipe skeleton (0.2.0);
      conda-forge feedstock live (2026-09-24). Remaining: a hosted demo.

## Visualizations

A capability area that cuts across ingest, FDD, M&V, and reporting. 0.1.0 shipped the first
**static chart primitives** (load carpet, CUSUM, energy signature); the **interactive MVP
(`A → B → E → I`) shipped in 0.2.0** and the rest of the catalog in 0.3.0. This section is the
fuller vision for what CAMBER's visual layer should become. It is a **clean-room distillation from public
building-analytics literature and tools** (e.g. PNNL Re-tuning, LBNL, and
university energy-dashboard work) — capabilities and ideas in our own
words, no copied code, assets, or text. A longer write-up with explicit sources is
maintained separately.

### Core design principle: fuse graphing and diagnostics

The differentiator versus legacy desktop trend tools is that **charts and faults are
the same artifact, viewed two ways**:

- **Every fault renders its own evidence chart.** A finding doesn't just say
  "simultaneous heating and cooling 14% of occupied hours" — it carries the trend
  that proves it, with the violating spans shaded. The chart *is* the audit evidence
  and the report figure.
- **Every chart surfaces the faults inside it.** Open any trend and the rule
  violations that fall within its window are annotated in place, so a chart you
  opened to browse becomes a chart that tells you what's wrong.

Around that core, the visual layer should also provide:

- **Portfolio-scale ranking** — surface the worst zones/equipment/buildings first,
  not a flat wall of plots; the chart grid is ordered by estimated impact.
- **Automated agent narration** — a plain-language caption for each chart/finding,
  grounded strictly in the deterministic rules and the data behind them (cite the
  rule and the series; never invent).
- **Interactive linking** — brushing a sub-cloud in a scatter filters the linked
  time-series, carpet, and calendar views to the same points; selection propagates
  across every view.
- **Transparent provenance** — show min/max/avg triples (not just an average that
  hides excursions) and data-quality guards on every view, so a viewer can always
  see how solid the underlying data is.
- **Continuous, not one-shot** — views refresh as new data lands; the same chart
  serves a one-time audit and ongoing monitoring.

### Pattern catalog

Each pattern: the problem it solves → what to build.

- **A. Ingest readiness & resampling ribbon.** *Problem:* raw BAS exports have
  clock drift, gaps, and mixed intervals, and a bare average hides excursions.
  *Build:* an ingest + time-correction + min/max/avg resampling step with a visible
  before/after "readiness ribbon" showing what was corrected, and min/max/avg
  carried as first-class triples downstream.
- **B. Synchronized multi-trend with fault overlay.** *Problem:* operators need to
  read several points on one time axis and see where rules tripped. *Build:* core
  synchronized multi-trend time-series with a fault-annotation overlay (shaded
  violation spans linked back to the rules that produced them) and shareable
  chart-state URLs.
- **C. Peer / cohort comparison.** *Problem:* one unit looks fine until you compare
  it to its siblings. *Build:* concurrent peer comparison as small multiples with
  statistical outlier ranking, scaling out to the portfolio; this enables
  cohort-deviation rules ("this VAV runs unlike its 40 peers").
- **D. X-Y scatter vs OAT ("cloud shape").** *Problem:* the shape of energy/airflow
  against outdoor temperature reveals control behavior a time-series buries.
  *Build:* regression / X-Y scatter against OAT with automatic shape classification,
  change-point detection, and brush-back-to-time (select a cloud region → see when
  it happened).
- **E. Carpet / heatmap.** *Problem:* schedule and time-of-day problems are invisible
  in a line plot. *Build:* a time-of-day × date × value carpet/heatmap with an
  expected-schedule overlay and a difference mode (actual − scheduled, unit −
  cohort, or pre − post).
- **F. Load profiles & load-duration curves.** *Problem:* base load and peaks drive
  cost but aren't obvious from raw trends. *Build:* load profiles and load-duration
  curves with base-load/peak annotation and translation to cost.
- **G. Templated subsystem diagnostic scatters.** *Problem:* each subsystem has an
  expected signature (economizer, SAT/HW/CHW reset, valve/damper travel, no
  simultaneous heat-cool). *Build:* templated diagnostic scatters with the expected
  template overlaid and violations shaded — each doubles as rule evidence (a
  renderer for the rule) and as a report figure.
- **H. M&V baseline, savings & continuous tracking.** *Problem:* a savings number
  without uncertainty isn't defensible, and savings erode silently. *Build:* M&V
  baseline regression and savings with uncertainty (CV(RMSE)/NMBE, error bars),
  evolving into continuous/CUSUM M&V where savings erosion is itself an FDD signal.
- **I. Data organization, quality & filtering.** *Problem:* analytics on bad data is
  worse than none. *Build:* a data-quality dashboard (coverage %, gap map,
  frozen-sensor and out-of-range flags, an overall readiness score) plus semantic
  auto-grouping (Brick/Haystack), used as **hard guards** on FDD — a rule that can't
  trust its inputs declines to fire.
- **J. Rule-based FDD as a chart engine.** *Problem:* findings need to be
  trustworthy, ranked, and explainable. *Build:* rule-based FDD where every rule
  emits its own evidence chart (patterns B/D/E/G are the renderers), ranked by
  estimated energy/cost/comfort impact, with agentic root-cause synthesis layered on
  top of the transparent deterministic rules and config-not-code rule authoring.

### Prioritized build order

**A → B → E → D → I → G → C → J → H → F.**

The **MVP slice is A → B → E → I**: get data in cleanly with visible readiness (A),
give operators the synchronized fault-annotated trend (B) and the carpet view that
exposes schedule problems (E), and gate all of it on a data-quality dashboard (I).
That slice already delivers the fuse-graphing-and-diagnostics principle end to end;
the remaining patterns deepen comparison (C, D), turn rules into a chart engine (G,
J), and extend into M&V and load economics (H, F).

**Status:** A/B/E/I shipped in **0.2.0**. **0.3 completes the catalog** — D (OAT cloud-shape
scatter), G (templated diagnostic scatters), J (rules as a chart engine — every rule renders its
evidence, wired into the dashboard and the Std-211 audit), C (peer/cohort comparison + a
cohort-deviation rule), H (M&V baseline/savings with G14 uncertainty), F (load profiles &
load-duration curves) — plus interactive linking (a brush-able inline-SVG scatter). All ten
patterns A–J are now built.

## Capability tracks — delivered in 0.1.0

Tracks beyond the original phased plan, each consistent with CAMBER's contract —
vendor-neutral via the `Role` model, clean-room and citable, dependency-light, and
every rule shipping a synthetic fixture that proves detection. **All shipped in 0.1.0**
(the two `[~]` items state their remainders inline).

### Diagnostic breadth

- [x] **Central plant & hydronic rule library** — FDD at the plant, where the largest
      kWh/therms hide. *Shipped:* chiller efficiency (kW/ton), chiller staging/cycling
      (single + a multi-chiller fleet over-staging census), cooling-tower approach,
      condenser-water reset, CHW & HW pump operation (riding-the-curve + VFD-minimum),
      CHW reset + low-ΔT, boiler summer-lockout, boiler short-cycling, and HW-loop
      low-ΔT — 11 rules, each citing ASHRAE/PNNL plant guidance with a synthetic fixture.
- [~] **IAQ & ventilation analytics** — the air-quality axis alongside Std-55 thermal
      comfort. *Shipped:* CO₂-based ventilation adequacy (`camber.iaq` / `co2_ventilation`
      rule) — under-ventilation (elevated occupied CO₂) and over-ventilation (CO₂ near
      outdoor), differential to measured/assumed outdoor CO₂; a zone-level ASHRAE 62.1 VRP
      check and DCV verification (0.1.0), with DCV rebuilt in **0.82.0** to judge only
      occupied, non-economizing samples and to join zone CO₂ to the serving air handler's OA
      (`dcv_system_verification`). Remaining: a **system-level** 62.1 VRP (multiple-zone
      `Vot = Vou/Ev`, mode-aware `Ez`, OA estimated from temperatures when there is no flow
      station) — the shipped check compares an air handler's OA to one zone's requirement.
- [x] **Demand & peak analytics** — `camber.demand`: peak demand + drivers (hour/day,
      coincident peak hour, peakiness), load factor, baseload, night/weekend
      baseload-anomaly detection, and peak-shave demand-charge value. Deeper than the
      load-profiling basics.

### Commissioning workflow (the "C" in CAMBER)

- [x] **Sequence-of-Operations conformance engine** — encode a sequence of operations
      (or ASHRAE G36 itself) as a machine-checkable spec and auto-verify
      operated-vs-designed behavior from trends. Shipped: a declarative clause engine
      (`camber.soo`) — gated predicates over roles, JSON-authorable (`examples/soo/`),
      reporting per-clause conformance % with time-based persistence and emitting
      Findings; a packaged ASHRAE G36 clause library (`camber.soo_library`); and an
      optional `soo` section in config-driven runs (library or JSON spec per class).
- [x] **RCx / MBCx workflow + functional-test automation** — `camber.rcx`:
      `functional_test` (score a Functional Performance Test from trend data: a pass-rate
      over the intervals meeting an expected response), `before_after` (the MBCx
      persistence check — did a measure's metric move, and significantly, across the
      intervention date), and `track_measures` (a measure register grading each fix to a
      lifecycle status: verified / regressed / inconclusive / insufficient). Cites ASHRAE
      Guideline 0 / G36.

### Foundations & credibility

- [x] **Sensor health & data-trust layer** — sensor faults are not equipment faults;
      this gates FDD so a rule that cannot trust its inputs declines to fire. Shipped:
      `camber.sensorhealth` (role-aware physical bounds, cross-sensor physical-consistency
      like mixed-air temperature ordering, and a per-role trust roll-up with a
      `trusted_roles` gate built on the ingest quality stats) wired into the rule runner
      and config (`trust_gate`); `camber.sensordrift` (bias / drift-per-month / tracking
      correlation vs an independent reference — validating the OAT/OSA sensor against
      external weather such as NASA POWER, a station, or a TMY series; the weather fetch
      itself now ships as `camber.weather_source`, dependency-light with an injectable
      transport, spanning **two keyless providers** — NASA POWER (global reanalysis grid)
      and NOAA/ISD (real weather stations, via `oat_reference_isd`) — see
      [docs/WEATHER.md](docs/WEATHER.md)); and
      `camber.mapping_confidence` (how surely each BAS tag resolved to its role — alias
      vs pattern, ambiguity, physical data-fit — to focus onboarding review).
- [x] **Methods validation & scientific credibility** — `camber.validation` adds Wilson
      score confidence intervals to the FDD-accuracy rates (`metrics_with_ci` over
      `eval.Confusion`) and a `check_determinism` reproducibility harness; the LBNL
      cross-equipment benchmark now publishes its accuracy *with* CIs, and
      [docs/VALIDATION.md](docs/VALIDATION.md) is the methods write-up (validation
      philosophy, labeled-data accuracy, open-fdd cross-validation, M&V/eemeter check,
      uncertainty + reproducibility). `camber validate` (`camber.dossier`) now aggregates all
      four validation tracks into one text/HTML/JSON credibility artifact (a versioned,
      diff-able release attachment). Remaining (Phase 3): continuous-benchmark CI.

### Money & compliance

- [x] **Tariff & financial analytics** — a native utility-rate engine (`camber.tariff`:
      TOU energy + tiers, TOU/flat demand, ratchet, fixed → monthly + annual bill) and
      OpenEI URDB fetch/map (`camber.interop.openei`), with an optional NREL-PySAM bridge
      (`[tariff]` extra) for full-fidelity URDB billing; **bill recalculation/validation**
      against actual invoices (`validate_bill`); and **ECM payback / NPV / IRR / SIR**
      (`camber.finance`, dependency-free).
- [x] **Building Performance Standards (BPS) compliance** — `camber.bps`: `site_eui`
      (per-fuel energy → kBtu/ft²/yr) and `emissions_intensity` (→ kgCO₂e/ft²/yr) compute
      the metric; `assess_bps` / `assess_eui` check it against a supplied limit (compliant?,
      margin, % of limit, over-amount, penalty exposure at a $/unit-over rate). Limits are
      caller-supplied (no hard-coded legal values); motivated by laws like NYC LL97 and
      ENERGY STAR / bEQ targets.

## Horizon (beyond 1.0 — research / exploratory)

Directions worth tracking but not yet committed; each needs validation and likely
collaboration.

- [~] **Predictive / ML layer** — load forecasting + learned-normal anomaly detection shipped in
      0.2.0 (`camber.forecast`, no ML dep); ML-assisted point mapping (auto-tagging) → **0.4**.
- [x] **Grid-interactive (GEB)** — demand-response, load-shed/flex quantification, and TOU /
      carbon-aware operation analytics (0.2.0, `camber.geb`).
- [x] **Measured carbon & Scope-2 hourly** — marginal/hourly emissions accounting against a
      supplied grid signal (0.2.0, `camber.carbon_hourly`).
- [ ] **Closed-loop control** — beyond advisory ASO, supervised write-back of
      optimized sequences (with strong guardrails and audit).
- [ ] **Multi-tenant / SaaS** — auth, tenancy, and an authenticated API if the
      project grows a hosted offering.
- [ ] **Standards leadership** — contribute rule content and mappings back to the
      public commons (Brick/Haystack/223P, ASHRAE G36 test cases).

## Cross-cutting (ongoing)

- **Clean-room & citable.** Every method cites a public standard; no proprietary
  code or text. New rules ship with a synthetic fixture proving detection.
- **Honest results.** Report uncertainty and limitations; never overstate a fit or
  a saving.
- **Dependency-light.** stdlib + numpy/pandas/pyarrow/matplotlib; discuss before
  adding a dependency.
- **Docs & onboarding.** Keep README/ARCHITECTURE/CONTRIBUTING current as layers
  land.

> This roadmap is a living document and will shift with use and contributions.
> Have a need that isn't here? Open a feature request.
