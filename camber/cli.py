"""Command-line entry point for CAMBER.

Subcommands:

    camber run     <config.json> [--out DIR]        # run a config, print/write findings
                                                     # (a .yaml / .yml config needs [yaml])
    camber report  <config.json> --out site.html    # run + write an HTML audit report
                   [--layout audit|rcx|<plugin>]    # rcx: the printable RCx layout
                                                     # (rcx --out x.pdf needs [pdf])
    camber explain <config.json> [--no-strict]      # grounded plain-language explanation of
                                                     # findings
    camber ask "<question>" --config <config.json> [--llm-cmd CMD]   # grounded Q&A over the run
    camber fleet   '<glob>' [--ask Q] [--out f.html] [--llm-cmd CMD] # portfolio rollup + triage
    camber charts  (--csv F | --demo reheat) [--ahu N] [--out DIR]   # the legacy AHU HeC charts
    camber validate [--html d.html] [--json d.json] [--full]         # validation dossier
    camber serve   <store> [--host H] [--port P] [--allow-host N] [--auth A]  # read API + /ui
    camber datasets list|info|fetch|ingest|status|provenance|remove|config|score # dataset catalog
    camber rules   params [RULE] [--json|--yaml]      # tunable thresholds + calibration (0.98)
    camber lab     [--workspace W | --store S] [--dir D] [--port P]   # local catalog UI (0.96)
    camber portfolio init|adopt|status|audit|migrate                  # portfolio workspace
    camber facility add|list|show|rename|activate|suspend|resume|     # facility lifecycle
                    offboard|restore|archive|purge|export|bundles
    camber retention show|set|override|hold|release|apply             # retention policy (0.95)
    camber store migrate-partitions STORE [--apply --yes]             # year= -> year=/month=
    camber store verify|normalize STORE [--facility ID]               # canonical parts (0.104)
    camber edge    run|send-once|status|selftest|requeue|compact|decommission    # edge forwarder
    camber edge    reconcile|land|quarantine|record-retirement|bucket-rules  # edge landing

The agent subcommands (`explain`, `ask`) are grounded and useful with **no LLM** (deterministic
templates). To wire a model, pass ``--llm-cmd`` a shell command that reads the prompt on stdin and
writes the completion to stdout — a vendor-neutral seam (no provider is named or imported). The
subprocess wrapper lives here, not in ``camber.agent``, so that package stays pure.

    # legacy invocation still works via the charts subcommand:
    python -m camber.cli charts --demo reheat --ahu 1 --out out/
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import signal
import sys

__all__ = [
    "main",
]

# --------------------------------------------------------------------------- LLM seam
# (vendor-neutral)


def _subprocess_client(cmd: str):
    """Wrap a shell command as an agent ``complete`` callable: prompt on stdin, completion on
    stdout.

    Kept in the CLI (not camber.agent) so the agent package imports no subprocess / does no I/O.
    """
    import subprocess

    from .agent import client_from_callable

    def _complete(prompt: str, **_opts) -> str:
        proc = subprocess.run(cmd, shell=True, input=prompt, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"--llm-cmd failed ({proc.returncode}): {proc.stderr.strip()}")
        return proc.stdout

    return client_from_callable(_complete)


def _client_from_args(args):
    cmd = getattr(args, "llm_cmd", None)
    return _subprocess_client(cmd) if cmd else None


# --------------------------------------------------------------------------- findings helpers


def _print_findings(findings) -> None:
    order = {"fault": 0, "warn": 1, "info": 2, "ok": 3}
    for f in sorted(findings, key=lambda x: order.get(x.severity, 9)):
        if f.severity in ("fault", "warn"):
            print(f"  [{f.severity:5s}] {f.equip:12s} {f.rule:26s} {f.summary}")
    n = {s: sum(1 for f in findings if f.severity == s) for s in ("fault", "warn", "info", "ok")}
    print(
        f"\n{len(findings)} findings — {n['fault']} fault, {n['warn']} warn, "
        f"{n['info']} info, {n['ok']} ok"
    )


# --------------------------------------------------------------------------- subcommands


def _cmd_run(args) -> int:
    from .config import _unknown_keys_note, load_config, run_config_file

    try:  # 0.111 (#304): a key no run reads is a warning; a broken config fails below as before
        note = _unknown_keys_note(load_config(args.config))
    except Exception:  # noqa: BLE001
        note = None
    if note:
        print(f"warning: {args.config}: {note}", file=sys.stderr)

    res = run_config_file(args.config, persist=not getattr(args, "no_persist", False))
    print(f"Site '{res.site}': {res.equipment} equipment, {len(res.rules_run)} rules run")
    _print_findings(res.findings)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        path = os.path.join(args.out, "findings.json")
        json.dump(
            [f.as_dict() for f in res.findings],
            open(path, "w", encoding="utf-8"),
            indent=2,
            default=str,
        )
        print(f"wrote {path}")
        _record(res, {path: "report"})
    if res.faults is not None:
        f = res.faults
        print(
            f"faults: {len(f['new'])} new, {len(f['ongoing'])} ongoing, "
            f"{len(f['reopened'])} reopened, {len(f['absent'])} absent -> {f['store']}"
            + ("" if f.get("persisted", True) else " (not saved: --no-persist)")
        )
        # ---- 0.96 (#76): site-keyed faults whose site can't be told are never auto-resolved
        if f.get("unscoped"):
            print(
                f"faults: {len(f['unscoped'])} open fault(s) of unknown site left untouched "
                "(never auto-resolved; see docs/FAULT-LIFECYCLE.md)"
            )
    return 0


def _record(res, paths: dict) -> None:
    """List a command's output files in the facility's workspace manifest (no-op outside one)."""
    from .config import _FacilityCtx, _record_outputs

    if getattr(res, "workspace", None) and getattr(res, "persisted", True):
        _record_outputs(_FacilityCtx(res.facility_id, res.workspace, res.site), paths)


def _cmd_report(args) -> int:
    from .config import load_config, run_config

    cfg = load_config(args.config)
    base = os.path.dirname(os.path.abspath(args.config))
    layout = args.layout or str((cfg.get("report") or {}).get("layout") or "audit")
    if layout == "rcx":
        return _report_rcx(args, cfg, base)
    extra = [
        flag
        for flag, val in (
            ("--prose", getattr(args, "prose", None)),
            ("--prose-prompts", getattr(args, "prose_prompts", None)),
            ("--llm-cmd", getattr(args, "llm_cmd", None)),
        )
        if val
    ]
    if extra:  # 0.107 (#194): only the rcx layout has prose slots
        print(f"error: {', '.join(extra)} is for --layout rcx", file=sys.stderr)
        return 2
    if _is_pdf(args.out):  # 0.107 (#197): only the rcx layout has print rules to render
        print(
            f"error: PDF output is for --layout rcx; the {layout} layout writes .html "
            "(print it from a browser)",
            file=sys.stderr,
        )
        return 2
    res = run_config(cfg, base_dir=base, persist=not getattr(args, "no_persist", False))
    if layout == "audit":
        html = _audit_html(res, cfg, base)
    else:
        html = _plugin_report(layout, res)
        if html is None:
            return 2
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(html)
    print(f"wrote {args.out}  ({len(res.findings)} findings, layout {layout})")
    _record(res, {args.out: "report"})
    return 0


def _audit_html(res, cfg, base) -> str:
    from .report.audit import _run_html

    return _run_html(res, cfg, base)


def _plugin_report(layout: str, res):
    """Render a report layout named by a ``camber.reports`` plugin; ``None`` when unknown."""
    from .plugins import PluginRegistry

    reg = PluginRegistry().load_entrypoints(kinds=["reports"])
    try:
        obj = reg.get("reports", layout)
    except KeyError:
        known = ", ".join(["audit", "rcx", *sorted(reg.reports())])
        print(f"unknown report layout {layout!r} (known: {known})", file=sys.stderr)
        return None
    for meth in ("to_html", "render"):
        fn = getattr(obj, meth, None)
        if callable(fn):
            return str(fn(res))
    return str(obj(res))


def _is_pdf(path) -> bool:
    """True when an output path asks for PDF (``.pdf``, any case)."""
    return str(path).lower().endswith(".pdf")


def _report_rcx(args, cfg, base) -> int:
    from .config import run_config
    from .report.rcx import (
        MissingPdfExtra,
        RcxOptions,
        _weasyprint,
        build_rcx_report,
        load_notes,
        notes_template,
    )

    pdf = _is_pdf(args.out)
    if pdf:  # 0.107 (#197): fail before the run, not after it
        try:
            _weasyprint()
        except MissingPdfExtra as e:
            print(f"error: {e}", file=sys.stderr)
            return 2

    rep_cfg = dict(cfg.get("report") or {})
    rcx_cfg = dict(rep_cfg.get("rcx") or {})
    if args.week:
        rcx_cfg["week"] = args.week
    if args.paper:
        rcx_cfg["paper"] = args.paper
    if args.lifecycle:
        rcx_cfg["lifecycle"] = True
    rep_cfg["rcx"] = rcx_cfg
    options = RcxOptions.from_config(rep_cfg, base_dir=base)
    if getattr(args, "prose", None):  # 0.107 (#194): the flag beats report.rcx.prose
        options.prose = args.prose
    notes_path = args.notes or rcx_cfg.get("notes")
    if notes_path and not os.path.isabs(notes_path) and not args.notes:
        notes_path = os.path.join(base, notes_path)
    res = run_config(cfg, base_dir=base, persist=not getattr(args, "no_persist", False))
    rep = build_rcx_report(
        res, options=options, notes=load_notes(notes_path), client=_client_from_args(args)
    )
    if pdf:
        try:
            rep.to_pdf(args.out)
        except ValueError as e:  # a malformed SOURCE_DATE_EPOCH
            print(f"error: {e}", file=sys.stderr)
            return 2
    else:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(rep.to_html())
    k = rep.kpis
    dollars = f"${k['annual_cost_usd']:,.0f}/yr costed" if k["n_costed"] else "no costed issues"
    print(
        f"wrote {args.out}  (rcx: {k['n_issues']} issues, {dollars}, "
        f"{k['n_conditional']} conditional, {k['n_declined']} declined checks)"
    )
    w = rep.week
    if w is not None:
        print("week: " + (w.explanation if not w.declined else f"declined -- {w.reason}"))
    if rep.orphans:
        print(f"{len(rep.orphans)} engineer note(s) matched no slot -> Appendix E")
    if rep.prose_enabled:
        shown = sum(1 for v in rep.prose.values() if v["status"] == "rendered")
        fell = sum(1 for v in rep.prose.values() if v["status"] == "fallback")
        print(f"prose: {shown} slot(s) shown, {fell} fell back to the standard text (Appendix A)")
    written = {args.out: "report"}
    if getattr(args, "prose_prompts", None):
        from .report.rcx import prose_prompts

        prompts = prose_prompts(rep)
        with open(args.prose_prompts, "w", encoding="utf-8") as fh:
            json.dump(prompts, fh, indent=2)
        print(f"wrote {args.prose_prompts}  ({len(prompts)} prose slots)")
        written[args.prose_prompts] = "report"
    if args.notes_template:
        with open(args.notes_template, "w", encoding="utf-8") as fh:
            json.dump(notes_template(rep), fh, indent=2)
        print(f"wrote {args.notes_template}  ({len(rep.slots())} note slots)")
        written[args.notes_template] = "report"
    _record(res, written)
    return 0


def _cmd_validate(args) -> int:
    from .dossier import build_dossier

    dossier = build_dossier(full=args.full)
    print(dossier.to_text())
    if args.json:
        json.dump(dossier.as_dict(), open(args.json, "w", encoding="utf-8"), indent=2)
        print(f"wrote {args.json}")
    if args.html:
        open(args.html, "w", encoding="utf-8").write(dossier.to_html())
        print(f"wrote {args.html}")
    return 0


def _port(value: str) -> int:
    """argparse ``type`` for ``--port`` (``serve``, ``lab``; 0.107, #217): an integer 0-65535
    (0 binds an ephemeral port). Anything else is a usage error (exit 2), not a bind traceback."""
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"not a port number: {value!r}") from None
    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError(f"port must be from 0 to 65535 (got {port})")
    return port


def _cmd_serve(args) -> int:  # pragma: no cover - blocking server loop
    from .api.server import _store_problem, serve
    from .store import ParquetStore

    problem = _store_problem(args.store)  # 0.107 (#217): never serve a mistyped path as empty
    if problem is not None:
        print(f"error: {problem}", file=sys.stderr)
        return 1
    # no --allow-host: None, so make_server reads CAMBER_API_ALLOWED_HOSTS
    allowed = list(args.allow_host) if args.allow_host else None
    try:
        serve(
            ParquetStore(args.store),
            host=args.host,
            port=args.port,
            allowed_hosts=allowed,
            auth=args.auth,
            access_token=os.environ.get("CAMBER_API_TOKEN") or None,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"error: cannot bind {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 2
    return 0


def _unit_interval(value: str) -> float:
    """argparse ``type`` for ``--min-trust`` (``mcp``, 0.110): a number from 0 to 1."""
    try:
        x = float(value)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"not a number: {value!r}") from None
    if not 0.0 <= x <= 1.0:
        raise argparse.ArgumentTypeError(f"must be from 0 to 1 (got {value})")
    return x


def _one_line_errors(parser):
    """Make ``parser`` report a usage mistake as one line on stderr (exit 2), not the usage block
    and the error (``mcp``, 0.111, #315: docs/CLI.md promises one line); ``-h`` shows the usage."""

    def error(message):
        parser.exit(2, f"{parser.prog}: error: {message} (see {parser.prog} -h)\n")

    parser.error = error
    return parser


def _whole_number(low: int, high: int):
    """argparse ``type``: an integer from ``low`` to ``high`` written in ASCII digits
    (``mcp --max-concurrent``, 0.111; the upper bound and the digits #309)."""

    def parse(value: str) -> int:
        if not re.fullmatch(r"-?[0-9]+", str(value)):
            raise argparse.ArgumentTypeError(f"not a whole number: {value!r}")
        if len(value) > 12 or not low <= int(value) <= high:
            raise argparse.ArgumentTypeError(f"must be from {low} to {high} (got {value})")
        return int(value)

    return parse


def _cmd_mcp(args) -> int:  # pragma: no cover - blocking stdio loop (run in a subprocess)
    from .mcp import launch

    return launch(
        args.store,
        allow=args.allow,
        allow_all_active=args.allow_all_active,
        config=args.config,
        min_trust=args.min_trust,
        max_concurrent=args.max_concurrent,
        max_queued=args.max_queued,
    )


def _cmd_a2a(args) -> int:  # pragma: no cover - blocking server loop (run in a subprocess)
    from .a2a import launch

    return launch(
        args.store,
        allow=args.allow,
        allow_all_active=args.allow_all_active,
        config=args.config,
        min_trust=args.min_trust,
        host=args.host,
        port=args.port,
        allowed_hosts=args.allow_host,
        max_concurrent=args.max_concurrent,
        max_queued=args.max_queued,
        peers=args.peers,
    )


def _cmd_explain(args) -> int:
    from .agent import explain
    from .config import run_config_file

    res = run_config_file(args.config)
    g = explain(res.findings, client=_client_from_args(args), strict=not args.no_strict)
    print(g.text)
    print(f"\n[{g.source}; grounded={g.grounded}; {len(g.cited)} citations]")
    return 0


def _cmd_ask(args) -> int:
    from .agent import ask, build_context
    from .config import run_config_file

    res = run_config_file(args.config)
    ctx = build_context(run=res)
    g = ask(args.question, ctx, client=_client_from_args(args), strict=not args.no_strict)
    print(g.text)
    print(f"\n[{g.source}; grounded={g.grounded}; {len(g.cited)} citations]")
    return 0


def _cmd_fleet(args) -> int:
    import glob as _glob

    from .config import load_config, run_config_file
    from .energy_units import UnitSystem
    from .report.fleet import build_fleet_report

    paths = sorted(_glob.glob(args.glob))
    if not paths:
        print(f"no config files matched: {args.glob}", file=sys.stderr)
        return 2
    buildings, systems = [], set()
    for p in paths:
        res = run_config_file(p)
        us = UnitSystem.from_config(load_config(p))  # 0.93 (#70): the fleet's unit system
        systems.add(None if us is None else us.system)
        buildings.append(
            {"site": res.site or os.path.basename(p), "eui": None, "findings": res.findings}
        )
    units = None
    if len(systems) == 1:
        units = next(iter(systems))
    elif systems - {None}:
        print(
            f"the configs name different unit systems {sorted(map(str, systems))}; the fleet "
            "report keeps kBtu/ft2/yr",
            file=sys.stderr,
        )
    fr = build_fleet_report(buildings, units=units)
    print(fr.to_text())
    if args.out:
        open(args.out, "w", encoding="utf-8").write(fr.to_html_document())
        print(f"\nwrote {args.out}")
    if args.ask:
        from .agent import ask, build_context

        g = ask(
            args.ask,
            build_context(fleet=fr),
            client=_client_from_args(args),
            strict=not args.no_strict,
        )
        print(f"\nQ: {args.ask}\n{g.text}\n[{g.source}; grounded={g.grounded}]")
    return 0


def _cmd_charts(args) -> int:
    """The legacy AHU heating-vs-cooling scatter/timeseries charts."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    from .charts.scatter import ahu_hec_scatter
    from .charts.timeseries import ahu_hec_timeseries

    if args.demo:
        from .synth import make_ahu_trends

        df = make_ahu_trends(fault=args.demo, ahu_id=args.ahu or 1)
    else:
        from .io import load_csv

        df = load_csv(args.csv, timestamp_col=args.timestamp_col, resample=args.resample)

    if args.ahu:
        ids = [args.ahu]
    else:
        from .points import count_equipment

        ids = list(range(1, count_equipment(df.columns, "AHU") + 1))
    if not ids:
        print("No AHU equipment found (need columns like AHU1_HeC, AHU1_CC).", file=sys.stderr)
        return 2

    os.makedirs(args.out, exist_ok=True)
    summary = []
    for i in ids:
        ax, m = ahu_hec_scatter(df, i, threshold=args.threshold, occupied_only=args.occupied_only)
        ax.figure.tight_layout()
        ax.figure.savefig(os.path.join(args.out, f"AHU{i}_HeC_scatter.png"), dpi=120)
        plt.close(ax.figure)
        ax2 = ahu_hec_timeseries(df, i, threshold=args.threshold)
        ax2.figure.tight_layout()
        ax2.figure.savefig(os.path.join(args.out, f"AHU{i}_HeC_timeseries.png"), dpi=120)
        plt.close(ax2.figure)
        summary.append(m.as_dict())
        print(
            f"AHU{i}: simultaneous H/C = {m.simultaneous_pct:.1f}% "
            f"({m.simultaneous_pct_oat_gt_65:.1f}% at OAT>65°F), n={m.n_considered}"
        )

    with open(os.path.join(args.out, "hec_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(f"Wrote {len(ids) * 2} charts + hec_summary.json to {args.out}/")
    return 0


def _cmd_bacnet_discover(args) -> int:  # pragma: no cover - drives a live BACnet network
    """Discover a BACnet network (read-only) and bootstrap a role mapping."""
    import json as _json

    from .ingest.bacnet_client import BacnetClientConfig, discover_default
    from .ingest.bacnet_discovery import discovery_to_inventory, to_rows
    from .interop.bacnet import roles_from_bacnet

    cfg = BacnetClientConfig.from_file(args.config) if args.config else BacnetClientConfig()
    if args.local_address:
        cfg.local_address = args.local_address
    if args.instance is not None:
        cfg.local_device_id = args.instance
    if args.timeout is not None:
        cfg.timeout = args.timeout
    if args.range_low is not None and args.range_high is not None:
        cfg.device_range = (args.range_low, args.range_high)
    if args.device:
        cfg.known_addresses = tuple(args.device)  # unicast discovery, skips broadcast Who-Is

    devices = discover_default(cfg)
    objs = [o for d in devices for o in d.objects]
    rows = to_rows(discovery_to_inventory(devices))
    roles = roles_from_bacnet(objs)
    print(
        f"discovered {len(devices)} device(s), {len(objs)} object(s); "
        f"bootstrapped {len(roles)} role mapping(s)"
    )
    if args.out:
        payload = {"inventory": rows, "roles": {n: r.value for n, r in roles.items()}}
        with open(args.out, "w", encoding="utf-8") as fh:
            _json.dump(payload, fh, indent=2, default=str)
        print(f"wrote {args.out}")
    return 0


def _edge_retired(fwd) -> bool:
    """0.95 (#18): refuse to forward from a decommissioned device's spool (prints why)."""
    retired = fwd.spool.retirement()
    if retired is None:
        return False
    print(
        f"error: this edge device was decommissioned at {retired.get('retired_at', '?')} "
        f"(spool {fwd.spool.root}); it no longer forwards",
        file=sys.stderr,
    )
    return True


def _cmd_edge_run(args) -> int:
    from .edge.config import build_forwarder, load_config

    cfg = load_config(args.config)
    fwd = build_forwarder(cfg)
    if _edge_retired(fwd):
        return 1
    print(f"edge: forwarding facility '{cfg.facility_id}' every {cfg.interval:.0f}s (one-way)")
    fwd.run(cfg.interval)
    return 0


def _cmd_edge_send_once(args) -> int:
    from .edge.config import build_forwarder, load_config

    cfg = load_config(args.config)
    fwd = build_forwarder(cfg)
    if _edge_retired(fwd):
        return 1
    res = fwd.poll_once()
    print(
        f"edge: facility '{res.facility_id}' rows={res.rows} parts={res.spooled} "
        f"forwarded={res.forwarded} window={res.window}"
    )
    return 0


def _edge_high_water(cfg) -> dict:
    """0.109 (#266): the forwarder's high-water state for ``edge status`` (reads only)."""
    from .edge.high_water import config_fingerprint, read_high_water

    hw = read_high_water(cfg.spool_dir)
    if hw["state"] == "ok":
        hw["stale"] = hw.pop("fingerprint") != config_fingerprint(cfg)
        marks = hw["marks"]
        hw["points"] = len(marks)
        if marks:
            oldest = min(marks, key=lambda p: marks[p]["ts"])
            newest = max(marks, key=lambda p: marks[p]["ts"])
            hw["oldest"] = {"point": oldest, **marks[oldest]}
            hw["newest"] = {"point": newest, **marks[newest]}
    return hw


def _print_edge_high_water(hw: dict) -> None:
    if hw["state"] == "missing":
        print("  high-water: none yet (the next poll reads the whole source window)")
    elif hw["state"] == "unreadable":
        print(
            f"  high-water: UNREADABLE ({hw['error']}); the next poll reads the whole source "
            "window and rewrites it"
        )
    elif hw["stale"]:
        print(
            f"  high-water: {hw['points']} point(s), STALE (the source or config changed); the "
            "next poll resets it and reads the whole source window"
        )
    elif not hw["points"]:
        print(f"  high-water: no point acknowledged yet ({hw['inflight']} part(s) in flight)")
    else:
        old, new = hw["oldest"], hw["newest"]
        print(
            f"  high-water: {hw['points']} point(s) acknowledged up to {new['ts']} "
            f"({new['point']}); the oldest mark is {old['ts']} ({old['point']}); "
            f"{hw['inflight']} part(s) in flight"
        )


def _cmd_edge_status(args) -> int:
    from .edge.config import load_config
    from .edge.spool import Spool

    cfg = load_config(args.config)
    spool = Spool(
        cfg.spool_dir, max_bytes=cfg.spool_max_bytes, dead_letter_after=cfg.dead_letter_after
    )
    count, nbytes = spool.depth()
    stuck = spool.stuck()  # 0.108 (#245): batches that failed delivery, and dead letters
    dead = spool.dead_letters()
    retired = spool.retirement()
    auth = spool.auth_failing()  # 0.108: the sink refuses this device's credentials
    high_water = _edge_high_water(cfg)
    if getattr(args, "json", False):
        import dataclasses

        print(
            json.dumps(
                {
                    "spool_dir": cfg.spool_dir,
                    "pending": count,
                    "bytes": nbytes,
                    "stuck": [dataclasses.asdict(e) for e in stuck],
                    "dead": dead,
                    "retired": retired,
                    "auth_failing": auth,
                    "high_water": high_water,
                },
                indent=2,
                default=str,
            )
        )
        return 0
    print(f"edge spool '{cfg.spool_dir}': {count} batch(es) pending, {nbytes} bytes queued")
    _print_edge_high_water(high_water)
    if auth:
        print(
            f"  AUTH FAILING since {auth.get('since', '?')} ({auth.get('failures', '?')} "
            f"failure(s), last {auth.get('last', '?')}: {auth.get('error', '')}); check the "
            "presigned URL template, broker or keys -- batches stay queued"
        )
    if stuck:
        head = stuck[0]
        print(
            f"  STUCK: {len(stuck)} batch(es) failed delivery; the oldest, {head.key}, queued "
            f"{head.enqueued_ts}, after {head.attempts} attempt(s)"
            + (f" ({head.rejects} rejected)" if head.rejects else "")
            + (f": {head.last_error}" if head.last_error else "")
        )
    if dead:
        print(
            f"  DEAD: {len(dead)} batch(es) rejected permanently and kept in "
            f"{os.path.join(cfg.spool_dir, 'dead')}; fix the cause, then `camber edge requeue`"
        )
        for rec in dead[: args.limit]:
            print(f"    {rec.get('key')}  ({rec.get('dead_at', '?')}: {rec.get('error', '')})")
    if retired is not None:  # 0.95 (#18): shown only for a decommissioned device
        print(
            f"  RETIRED at {retired.get('retired_at', '?')} (device "
            f"{retired.get('device_id', '?')}); `edge run` / `send-once` refuse this spool"
        )
    return 0


def _cmd_edge_requeue(args) -> int:
    """0.108 (#245): send dead-lettered batches again, once the cause of the rejection is fixed."""
    from .edge.config import load_config
    from .edge.spool import Spool, SpoolRetired

    cfg = load_config(args.config)
    spool = Spool(
        cfg.spool_dir, max_bytes=cfg.spool_max_bytes, dead_letter_after=cfg.dead_letter_after
    )
    dead = spool.dead_letters()
    chosen = [r for r in dead if not args.key or r.get("key") in set(args.key)]
    if args.key:
        missing = sorted(set(args.key) - {r.get("key") for r in dead})
        if missing:
            print(f"error: not dead-lettered: {', '.join(missing)}", file=sys.stderr)
            return 1
    if not args.apply:
        print(f"edge requeue (dry run; --apply to queue them): {len(chosen)} dead batch(es)")
        for rec in chosen:
            print(f"  {rec.get('key')}  ({rec.get('error', '')})")
        return 0
    try:
        done = spool.requeue_dead(keys=args.key or None)
    except SpoolRetired as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(f"edge requeue: {len(done)} batch(es) queued again; the next poll sends them")
    return 0


# ---- 0.95 edge lifecycle (#18 step 5): compaction ------------------------------------------------
def _cmd_edge_compact(args) -> int:
    """Rewrite the spool journal to its pending batches (crash-safe; never drops one)."""
    from .edge.config import load_config
    from .edge.spool import Spool
    from .portfolio import PortfolioLocked

    cfg = load_config(args.config)
    spool = Spool(cfg.spool_dir, max_bytes=cfg.spool_max_bytes, lock_timeout=args.lock_timeout)
    try:
        res = spool.compact(dry_run=args.dry_run)
    except PortfolioLocked as e:
        print(f"error: spool is busy: {e}", file=sys.stderr)
        return 1
    if args.json:
        import dataclasses

        print(json.dumps(dataclasses.asdict(res), indent=2))
        return 0
    verb = "would compact" if args.dry_run else "compacted"
    print(
        f"edge spool '{cfg.spool_dir}': {verb} journal {res.records_before} -> "
        f"{res.records_after} record(s), {res.bytes_before} -> {res.bytes_after} bytes; "
        f"{res.pending} batch(es) still pending (none dropped)"
    )
    if res.torn:
        print(f"  dropped {res.torn} torn journal line(s) (a crash mid-append)")
    if res.missing_payloads:
        print(f"  {len(res.missing_payloads)} committed batch(es) already delivered (payload gone)")
    for label, files in (("orphan payload", res.orphan_payloads), ("tmp file", res.tmp_files)):
        if files:
            print(
                f"  {len(files)} {label}(s) with no journal record (an enqueue interrupted before "
                f"its commit); kept, inspect by hand: {', '.join(files[:5])}"
            )
    return 0


def _cmd_edge_selftest(args) -> int:
    """Dry-run through an in-memory sink: prove read-only + build the batches without any egress.

    0.108 (#242): it runs on a temporary spool, so the configured spool (a backlog waiting for the
    link to return) is never drained, acked or written; a retired spool is refused."""
    import dataclasses
    import shutil
    import tempfile

    from .edge.config import build_forwarder, load_config
    from .edge.sink import collect_sink
    from .edge.spool import read_retirement

    cfg = load_config(args.config)
    retired = read_retirement(cfg.spool_dir)
    if retired is not None:
        print(
            f"error: this edge device was decommissioned at {retired.get('retired_at', '?')} "
            f"(spool {cfg.spool_dir}); it no longer forwards, so there is nothing to test",
            file=sys.stderr,
        )
        return 1
    sink, log = collect_sink()
    scratch = tempfile.mkdtemp(prefix="camber-edge-selftest-")
    try:
        fwd = build_forwarder(dataclasses.replace(cfg, spool_dir=scratch), sink=sink)
        res = fwd.poll_once()
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    print(f"edge selftest: would send {len(log)} object(s); rows={res.rows}")
    for obj in log:
        print(f"  {obj['key']} ({len(obj['data'])} bytes)")
    print(
        "no real sink touched, and the configured spool was not read or changed (a temporary "
        "spool was used); no BAS write path exists (see docs/EDGE-DEPLOY.md)."
    )
    return 0


# ---------------------------------------------------------------------- store / cache lock wait
#
# 0.104 (#135): the commands that take a store or dataset-cache lock accept --lock-timeout SECONDS
# (0 = fail at once). Without it the wait is $CAMBER_LOCK_TIMEOUT, else 30 s.


def _lock_seconds(value: str) -> float:
    """argparse type for --lock-timeout: a number of seconds >= 0."""
    from .portfolio._lock import parse_lock_timeout

    try:
        return parse_lock_timeout(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _add_lock_timeout(p, what: str = "the store or dataset-cache lock") -> None:
    p.add_argument(
        "--lock-timeout",
        dest="lock_timeout",
        type=_lock_seconds,
        default=None,
        metavar="SECONDS",
        help=f"seconds to wait for {what} another process holds (0: fail at once; "
        "default $CAMBER_LOCK_TIMEOUT, else 30)",
    )


def _nonneg_int(text: str) -> int:
    """argparse type: an integer >= 0 (0.107, #215)."""
    try:
        n = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from None
    if n < 0:
        raise argparse.ArgumentTypeError(f"must be >= 0, not {n}")
    return n


def _lock_scoped(fn):
    """Run ``fn`` with its ``--lock-timeout`` as the store / cache lock wait; a bad
    ``$CAMBER_LOCK_TIMEOUT`` is a usage error (exit 2) before anything runs."""

    def wrapped(args) -> int:
        from .portfolio._lock import default_lock_timeout, lock_wait

        with lock_wait(getattr(args, "lock_timeout", None)):
            try:
                default_lock_timeout()
            except ValueError as e:
                print(f"error: {e}", file=sys.stderr)
                return 2
            return fn(args)

    wrapped.__name__ = fn.__name__
    return wrapped


# --------------------------------------------------------------------------- datasets subcommands
#
# The open dataset catalog (camber.datasets). Exit codes: 2 = checksum mismatch (a changed upstream
# file is never accepted), 3 = licence gate (research-only data needs --accept-noncommercial),
# 4 = not enough disk. Imports stay lazy so `camber --help` never pays for them.

_DS_EXIT_CHECKSUM, _DS_EXIT_LICENCE, _DS_EXIT_DISK = 2, 3, 4


def _ds_entries(args, *, include_research: bool):
    from . import datasets as ds

    if getattr(args, "all", False):
        return ds.catalog(licence="all" if include_research else "commercial")
    return [ds.get(i) for i in args.ids]


def _ds_errors(fn):
    """Map catalog errors onto the documented exit codes, printing the reason."""

    def wrapped(args) -> int:
        from .datasets._archive import UnsafeArchive
        from .datasets._fetch import ChecksumMismatch, FetchError, InsufficientSpace
        from .datasets._paths import CacheReadOnly
        from .datasets._readers import MissingExtra
        from .portfolio._lock import LockHeld

        try:
            return fn(args)
        except ChecksumMismatch as e:
            print(f"error: {e}", file=sys.stderr)
            return _DS_EXIT_CHECKSUM
        except (LockHeld, CacheReadOnly) as e:  # 0.103 (#124): a busy or read-only cache/store
            print(f"error: {e}", file=sys.stderr)
            return 1
        except PermissionError as e:
            print(f"error: {e}", file=sys.stderr)
            return _DS_EXIT_LICENCE
        except InsufficientSpace as e:
            print(f"error: {e}", file=sys.stderr)
            return _DS_EXIT_DISK
        except KeyError as e:  # 0.107 (#214): the message, not the quoted repr
            print(f"error: {e.args[0] if e.args else e}", file=sys.stderr)
            return 1
        except (FetchError, UnsafeArchive, MissingExtra, FileNotFoundError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1

    wrapped.__name__ = fn.__name__
    return wrapped


def _ds_workspace(store):
    """The portfolio workspace a ``--store`` belongs to (``None``: a standalone store)."""
    if not store:
        return None
    from .store.facilities import _workspace_of_store

    return _workspace_of_store(os.path.abspath(store))


def _ds_need_reason(args, what: str) -> None:
    """0.107 (#212): a dataset write into a workspace's store is audited, so it needs --reason."""
    if _ds_workspace(args.store) is not None and not (args.reason or "").strip():
        raise ValueError(
            f"{args.store} belongs to a portfolio workspace: `camber datasets {what}` there "
            "needs --reason (every workspace change is audited)"
        )


def _mb(n) -> str:
    from .datasets._fetch import human_bytes

    return human_bytes(n or 0)


@_ds_errors
def _cmd_datasets_list(args) -> int:
    from . import datasets as ds

    rows = ds.catalog(licence=args.licence, kind=args.kind, labeled=True if args.labeled else None)
    if args.json:
        print(json.dumps([e.as_dict() for e in rows], indent=2))
        return 0
    head = f"{'id':14s} {'tier':13s} {'licence':16s} {'kind':9s} {'labels':6s} {'default':>9s}"
    print(f"{head}  title")
    for e in rows:
        print(
            f"{e.id:14s} {_ds_tier(e):13s} {e.licence:16s} {e.kind:9s} "
            f"{'yes' if e.labeled_faults else 'no':6s} "
            f"{'generated' if e.synthetic else _mb(e.download_bytes()):>9s}  "
            f"{e.title}{' [manual download]' if e.manual else ''}"
            f"{' [synthetic: generated locally]' if e.synthetic else ''}"
            # 0.111 (#304): an optional extra the data needs, before anyone fetches it
            f"{''.join(f' [needs {x}]' for x in e.requires_extras)}"
        )
    print(f"\n{len(rows)} dataset(s). `camber datasets info <id>` for details and citation.")
    if any(e.synthetic for e in rows):  # 0.103 (#133)
        print(
            "synthetic: CAMBER generates the data on this computer (nothing is downloaded); it "
            "describes no real building."
        )
    extras = sorted({x for e in rows for x in e.requires_extras})
    if extras:
        print(
            "needs <extra>: reading the data needs an optional extra: "
            + "; ".join(f'pip install "camber-toolkit[{x}]"' for x in extras)
        )
    if any(e.research_only for e in rows):
        print(
            "research-only: NC/ND licence (or a stated access reason; see `datasets info`) -- "
            "fetch needs --accept-noncommercial (recorded), and every report built from it "
            "carries a non-commercial / do-not-redistribute banner."
        )
    return 0


def _extra_state(name: str) -> str:
    """Whether a dataset's optional extra is installed, and how to add it when it is not."""
    import importlib.util

    from .datasets._readers import EXTRAS

    module, hint = EXTRAS.get(name, (name, f'pip install "camber-toolkit[{name}]"'))
    if importlib.util.find_spec(module) is not None:
        return "installed"
    return f"not installed: {hint}"


def _ds_tier(e) -> str:
    """The licence tier shown by `datasets list`: ``open`` or ``research-only``."""
    return "research-only" if e.research_only else "open"


@_ds_errors
def _cmd_datasets_info(args) -> int:
    from . import datasets as ds

    e = ds.get(args.id)
    if args.json:
        print(json.dumps(e.as_dict(), indent=2))
        return 0
    print(f"{e.title}  [{e.id}]\n\n{e.summary}\n")
    print(f"publisher : {e.publisher}")
    print(
        f"licence   : {e.licence} (tier: {_ds_tier(e)})"
        + ("  share-alike" if e.share_alike else "")
    )
    if e.research_only:
        print(
            "            research / non-commercial use only; no redistribution. Fetch needs "
            "--accept-noncommercial."
        )
    if e.access_reason:
        print(f"            held research-only although the licence is open: {e.access_reason}")
    print(f"source    : {e.landing_url}")
    if e.manual:
        print(f"download  : manual -- {e.manual_instructions}")
        print(f"            then: camber datasets ingest {e.id} --from-dir DIR --store STORE")
    if e.exercise:  # 0.97 (#79): the workbook exercise that uses this dataset
        from .lab._docs import exercise_url

        print(f"exercise  : {exercise_url(e.exercise)}")
    print(f"cite      : {e.citation}")
    if e.dois:
        print(f"doi       : {', '.join(e.dois)}")
    print(f"kind      : {e.kind}; labelled faults: {'yes' if e.labeled_faults else 'no'}")
    for x in e.requires_extras:  # 0.111 (#304): said before a fetch, not only at ingest
        print(f"needs     : the {x!r} extra ({_extra_state(x)})")
    if e.synthetic:  # 0.103 (#133)
        gen = e.generator or {}
        print(
            f"            synthetic: generated locally by CAMBER (generator {gen.get('name')}, "
            f"seed {gen.get('seed')}); `fetch` generates it, nothing is downloaded, and it "
            "describes no real building"
        )
    if e.equipment:
        print(f"equipment : {e.equipment}")
    if e.teaches:
        print("teaches   : " + "; ".join(e.teaches))
    print("\nsubsets (download / estimated store size):")
    for name, sub in e.subsets.items():
        nruns = len(e.runs(name)) if e.ingest.get("runs") else 0
        runs = f", {nruns} run(s)" if nruns else ""
        store = e.store_bytes(name)
        print(
            f"  {name:8s} {_mb(e.download_bytes(name)):>9s} / {_mb(store) if store else '?':>9s}"
            f"{runs} -- {sub.get('description', '')}"
        )
    rules = (e.suggested_analyses or {}).get("rules")
    if rules:
        print("\nsuggested rules: " + ", ".join(rules))
    if e.data_issues:
        print("\ndata issues in the published data, and how CAMBER handles them:")
        for i in e.data_issues:
            doc = i.get("contradicts") or {}
            print(
                f"  [{i['handling']}] {i['title']}  ({i['id']}; columns: {', '.join(i['columns'])})"
            )
            print(f"      evidence: {i['evidence']}")
            print(f"      contradicts: {doc.get('document', '')} ({doc.get('citation', '')})")
            print(f"      handling: {i['handling_note']}")
        print("  (`camber datasets ingest --no-corrections` ingests the published data as-is)")
    if e.known_issues:
        print("\nknown issues:")
        for k in e.known_issues:
            print(f"  - {k}")
    return 0


def _store_space_warning(e, subset, store) -> str | None:
    """A warning when the store's filesystem has less free space than the subset's estimate."""
    import shutil

    est = e.store_bytes(subset)
    if not est:
        return None
    probe = os.path.abspath(store)
    while probe and not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            break
        probe = parent
    try:
        free = shutil.disk_usage(probe).free
    except OSError:  # pragma: no cover - unreadable mount
        return None
    if free < est:
        return (
            f"{e.id} ({subset or 'default'}) needs about {_mb(est)} in the store but only "
            f"{_mb(free)} is free at {probe}"
        )
    return None


def _progress_printer():
    import time

    state = {"t": 0.0}

    def cb(name, done, total):
        now = time.monotonic()
        if done != total and now - state["t"] < 0.5:
            return
        state["t"] = now
        tot = f"/{_mb(total)}" if total else ""
        end = "\n" if total and done >= total else ""
        print(f"\r  {name}: {_mb(done)}{tot}", end=end, file=sys.stderr, flush=True)

    return cb


@_ds_errors
@_lock_scoped
def _cmd_datasets_fetch(args) -> int:
    from . import datasets as ds

    if not args.all and not args.ids:
        print("error: name dataset id(s) or pass --all", file=sys.stderr)
        return 1
    if args.all and args.licence == "all" and not args.accept_noncommercial:
        print(
            "error: --all --licence all includes research-only (NC/ND) datasets; add "
            "--accept-noncommercial to acknowledge their licences, or drop --licence all to "
            "fetch the open tier only",
            file=sys.stderr,
        )
        return _DS_EXIT_LICENCE
    entries = _ds_entries(args, include_research=args.licence == "all")
    # the licence gate runs for every named dataset before anything is downloaded
    blocked = [e.id for e in entries if e.research_only and not args.accept_noncommercial]
    if blocked:
        print(
            f"error: {', '.join(blocked)}: research / non-commercial use only (NC/ND licence) and "
            "may not be redistributed; pass --accept-noncommercial to acknowledge the licence "
            "(recorded in acknowledgements.json). Nothing was downloaded.",
            file=sys.stderr,
        )
        return _DS_EXIT_LICENCE
    manual = [e.id for e in entries if e.manual]
    if manual and not args.all:
        print(
            f"error: {', '.join(manual)}: manual download -- CAMBER does not fetch it (see "
            "`camber datasets info <id>`); download the files yourself, then run "
            "`camber datasets ingest <id> --from-dir DIR --store STORE`. Nothing was downloaded.",
            file=sys.stderr,
        )
        return 1
    if args.all and args.accept_noncommercial and args.licence != "all":
        print("note: --all fetches the open tier only; add --licence all for research-only data")
    for e in entries:
        if e.manual:
            print(f"skipping {e.id}: manual download (`camber datasets info {e.id}`)")
            continue
        if e.synthetic:  # 0.103 (#133)
            print(f"generating {e.id} (synthetic: CAMBER generates it, nothing is downloaded)")
        else:
            print(
                f"fetching {e.id} ({args.subset or 'default'}, "
                f"{_mb(e.download_bytes(args.subset))})"
            )
        res = ds.fetch(
            e.id,
            subset=args.subset,
            data_dir=args.dir,
            accept_noncommercial=args.accept_noncommercial,
            progress=None if args.quiet else _progress_printer(),
        )
        for f in res.files:
            if f.get("generated"):
                state = "already generated" if f["skipped"] else "generated"
            else:
                state = "verified (already present)" if f["skipped"] else "downloaded + verified"
            print(f"  {f['name']}: {state}, sha256 {f['sha256'][:12]}…")
        for w in res.warnings:
            print(f"  warning: {w}")
        if res.acknowledged:
            print(f"  licence acknowledged: {e.licence} (research / non-commercial use only)")
        print(f"  licence: {e.licence}. Please cite: {res.citation}\n")
    return 0


@_ds_errors
@_lock_scoped
def _cmd_datasets_ingest(args) -> int:
    from . import datasets as ds

    if not args.all and not args.ids:
        print("error: name dataset id(s) or pass --all", file=sys.stderr)
        return 1
    if args.from_dir and args.all:
        print("error: --from-dir takes named dataset id(s), not --all", file=sys.stderr)
        return 1
    _ds_need_reason(args, "ingest")
    sname = args.subset or "default"
    entries = _ds_entries(args, include_research=True)
    if args.all:  # only what has been fetched for this subset
        fetched = {r["id"] for r in ds.status(data_dir=args.dir) if r["fetched"].get(sname)}
        entries = [e for e in entries if e.id in fetched and sname in e.subsets]
    corrections = not args.no_corrections
    for e in entries:
        warn = _store_space_warning(e, args.subset, args.store)
        if warn:
            print(f"warning: {warn}", file=sys.stderr)
        res = ds.ingest(
            e.id,
            args.store,
            subset=args.subset,
            data_dir=args.dir,
            force=args.force,
            progress=None if args.quiet else (lambda m: print(f"  {m}", file=sys.stderr)),
            corrections=corrections,
            accept_noncommercial=args.accept_noncommercial,
            from_dir=args.from_dir,
            reason=args.reason,
        )
        if res.skipped:
            print(f"{e.id}: up to date in {res.store} ({', '.join(res.facilities)}) -- skipped")
            continue
        mode = "" if corrections else " (published data as-is: fix quirks skipped)"
        print(
            f"{e.id}: ingested {res.rows:,} rows, {res.equipment} equipment into "
            f"{', '.join(res.facilities)} ({res.store}){mode}"
        )
        if e.research_only:
            why = f" (held research-only: {e.access_reason})" if e.access_reason else ""
            print(
                f"  {e.licence}{why}: research / non-commercial use only, redistribution "
                "prohibited; every report built from it carries that banner"
            )
        for n in res.notes:
            print(f"  quirk {n}")
        for w in res.warnings:
            print(f"  warning: {w}")
    return 0


@_ds_errors
def _cmd_datasets_status(args) -> int:
    from . import datasets as ds

    rows = ds.status(data_dir=args.dir, store=args.store)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    for r in rows:
        got = [s for s, ok in r["fetched"].items() if ok]
        fetched = ",".join(got) if got else "-"
        ing = ", ".join(r["ingested"]) if r["ingested"] else "-"
        print(
            f"{r['id']:14s} fetched: {fetched:14s} on disk: {_mb(r['bytes_on_disk']):>9s}  "
            f"ingested: {ing}"
        )
    return 0


_PROV_STATES = {
    "marked": "provenance in every part",
    "missing": "no provenance (ingested before 0.112; `camber datasets ingest --force` adds it)",
    "mixed": "provenance in some parts only",
    "own": "own data (no catalog dataset)",
    "empty": "no part files",
}


@_ds_errors
def _cmd_datasets_provenance(args) -> int:
    """0.112 (#319): which facilities' part files carry the catalog dataset provenance."""
    from .datasets._ops import store_provenance

    rows = store_provenance(args.store)
    if args.missing:
        rows = [r for r in rows if r["state"] in ("missing", "mixed")]
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    if not rows:
        print("every facility's part files carry provenance" if args.missing else "no facility")
        return 0
    for r in rows:
        ro = set(r["research_only_datasets"])
        ids = ", ".join(d + (" research-only" if d in ro else "") for d in r["datasets"])
        ids = f" [{ids}]" if ids else ""
        # #334: what makes a facility research-only without naming a dataset, as --json says
        if r["unreadable_marks"]:
            ids += " [mark unreadable: counts as research-only]"
        if r["unchecked"]:
            ids += " [not all files could be checked: counts as research-only]"
        print(
            f"{r['facility_id']:32s} {r['marked']:>6d}/{r['parts']:<6d} "
            f"{_PROV_STATES[r['state']]}{ids}"
        )
    return 0


@_ds_errors
@_lock_scoped
def _cmd_datasets_remove(args) -> int:
    from . import datasets as ds

    if args.purge_store and _ds_workspace(args.store) is not None:
        # 0.107 (#212): purging from a workspace is audited and confirmed, like every deletion
        _ds_need_reason(args, "remove --purge-store")
        _confirmed(args, args.id, action="--purge-store from a workspace")
    res = ds.remove(
        args.id,
        data_dir=args.dir,
        store=args.store,
        purge_store=args.purge_store,
        reason=args.reason,
    )
    print(f"{args.id}: freed {_mb(res['freed_bytes'])}")
    if res["facilities_dropped"]:
        print(f"  dropped from the store: {', '.join(res['facilities_dropped'])}")
    return 0


def _cmd_rules_params(args) -> int:
    """0.98 (#90): every tunable rule parameter with its default, basis and calibration."""
    from .rules import param_docs as pd

    known = pd.documented_rules()
    if args.rule and args.rule not in known:
        print(
            f"error: unknown rule {args.rule!r} (camber rules params lists them)", file=sys.stderr
        )
        return 2
    rules = [args.rule] if args.rule else known
    if args.format == "json":
        doc = {"rules": [pd.describe(r) for r in rules], "config": pd.config_snippet(rules)}
        print(json.dumps(doc, indent=2, ensure_ascii=False))
        return 0
    if args.format == "yaml":
        print(pd.snippet_yaml(rules), end="")
        return 0
    print(pd.render_text(rules))
    print("Ready-to-paste config (keep only the params you change; --yaml adds the notes):")
    print(json.dumps(pd.config_snippet(rules), indent=2, ensure_ascii=False))
    return 0


@_ds_errors
def _cmd_datasets_config(args) -> int:
    from . import datasets as ds
    from ._yaml import is_yaml_path

    fmt = args.format or ("yaml" if args.out and is_yaml_path(args.out) else "json")
    from .datasets._ops import require_ingested

    # 0.107 (#218): a "ready-to-run" config file only for a dataset that is in the store; a
    # template printed for a look still prints, with a warning
    try:
        require_ingested(ds.get(args.id), args.store, args.facility)
    except ValueError as e:
        if args.out:
            raise
        print(f"warning: {e}", file=sys.stderr)
    cfg = ds.config_template(
        args.id,
        args.store,
        facility_id=args.facility,
        out=args.out,
        exercise=args.exercise,
        format=fmt,
    )
    if args.out:
        print(f"wrote {args.out} (facility {cfg['source']['facility_id']})")
        print(f"next: camber report {args.out} --out report.html")
    elif fmt == "yaml":
        from ._yaml import dump_yaml

        print(dump_yaml(cfg), end="")
    else:
        print(json.dumps(cfg, indent=2))
    return 0


@_ds_errors
def _cmd_datasets_score(args) -> int:
    from . import datasets as ds

    res = ds.score(args.id, args.store, findings=args.findings, facility_id=args.facility)
    if args.json:
        print(json.dumps(res, indent=2, default=str))
        return 0
    o = res["overall"]
    print(
        f"{res['dataset_id']} ({res['facility_id']}, subset {res['subset']}): {res['n']} scenarios"
    )
    print(
        f"overall detection: TPR {o['tpr']:.0%} [{o['tpr_ci'][0]:.0%}-{o['tpr_ci'][1]:.0%}]  "
        f"FPR {o['fpr']:.0%} [{o['fpr_ci'][0]:.0%}-{o['fpr_ci'][1]:.0%}]  "
        f"accuracy {o['accuracy']:.0%}"
    )
    cd = res["correct_diagnosis"]
    if cd == cd:
        print(f"correct diagnosis (right detector for the fault): {cd:.0%}")
    for name, c in res["per_detector"].items():
        print(
            f"  {name:22s} TPR {c['tpr']:.0%} [{c['tpr_ci'][0]:.0%}-{c['tpr_ci'][1]:.0%}]  "
            f"FPR {c['fpr']:.0%} [{c['fpr_ci'][0]:.0%}-{c['fpr_ci'][1]:.0%}]  (n={c['n']})"
        )
    for r in res["records"]:
        print(f"  {r['equip']:36s} truth={r['truth'] or 'fault-free':14s} fired={r['fired']}")
    return 0


# --------------------------------------------------------------------------- lab (0.96, #77)
#
# `camber lab`: the loopback-only catalog UI (camber.lab). It binds 127.0.0.1 only -- there is no
# --host. A workspace (--workspace, $CAMBER_PORTFOLIO, the current dir, or a --store that belongs
# to one) makes dataset facilities follow the lifecycle; otherwise a plain store (default
# ./lab_store).


def _lab_target(args):
    """``(store, workspace)`` for `camber lab` -- exactly one is set."""
    from .portfolio import find_workspace
    from .store.facilities import _workspace_of_store

    if args.store and args.workspace:
        raise ValueError("pass --workspace or --store, not both")
    if args.store:
        ws = _workspace_of_store(os.path.abspath(args.store))
        return (None, ws) if ws else (args.store, None)
    ws = find_workspace(args.workspace)
    if args.workspace and ws is None:
        raise FileNotFoundError(
            f"{args.workspace} is not a portfolio workspace (create one with "
            "`camber portfolio init <root>`, or pass --store for a plain store)"
        )
    return (None, ws) if ws else ("lab_store", None)


@_lock_scoped
def _cmd_lab(args) -> int:
    from .lab import LabApp, announce, make_lab_server
    from .lab._auth import remove_launch_file
    from .lab._server import PortInUse

    app = None
    try:
        store, ws = _lab_target(args)
        app = LabApp(
            store=store,
            workspace=ws,
            data_dir=args.dir,
            docs_dir=args.docs,
            lock_timeout=args.lock_timeout,
        )
        httpd = make_lab_server(app, port=args.port)
    except PortInUse as e:  # 0.103 (#123): say what to do, not just the errno
        print(f"error: {e}", file=sys.stderr)
        if app is not None:
            app.close()
        return 1
    except (ValueError, FileNotFoundError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        if app is not None:
            app.close()
        return 1
    where = f"workspace {app.portfolio.root}" if app.portfolio is not None else f"store {store}"
    print(f"camber lab: {where}; dataset cache {app.data_dir}", flush=True)
    # 0.102 (#127): every route needs the access token, so the launch URL carries it. It goes
    # to this terminal and a 0600 launch file only -- no browser is started, so it is never on
    # a command line where `ps` would show it to other users.
    launch = announce(app)
    try:  # pragma: no cover - blocking server loop
        httpd.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover
        pass
    finally:
        httpd.server_close()
        app.close()
        remove_launch_file(launch, app.launch_url())
    return 0


# --------------------------------------------------------------------------- portfolio + facility
#
# Mutating commands take the workspace's single-writer lock *without waiting* (a second concurrent
# admin command is refused with the holder's pid@host) and require --reason, which is audited with
# the OS user. Until CAMBER has authentication, write access to the workspace is admin.

# ----- 0.95 (#18 steps 3-4): offboard / restore / archive / purge, retention, store partitions.
# Destructive commands are dry runs unless --apply; --apply then needs a confirmation (--yes, or
# the typed facility id: --confirm ID or an interactive prompt; purge accepts only the typed id).

_CASCADE = ("offboard", "restore", "archive", "purge")


# --------------------------------------------------------------------------- weather audit (0.94)


def _cmd_weather_audit(args) -> int:
    """Print what CAMBER sent to weather and price services (docs/WEATHER.md#privacy)."""
    import glob

    from .portfolio import find_workspace
    from .portfolio._state import state_dir
    from .weather_privacy import AUDIT_FILE, default_weather_dir, read_weather_audit

    paths: list = []
    if args.file:
        paths.append(args.file)
    if args.cache_dir:
        paths.append(os.path.join(args.cache_dir, AUDIT_FILE))
    ws = find_workspace(args.workspace)
    if args.facility:
        if ws is None:
            print(
                "error: --facility reads state/<facility_id>/ in a portfolio workspace: pass "
                "--workspace PATH or set CAMBER_PORTFOLIO",
                file=sys.stderr,
            )
            return 1
        paths.append(os.path.join(state_dir(ws, args.facility), AUDIT_FILE))
    elif ws is not None and not paths:
        paths += sorted(glob.glob(os.path.join(ws, "state", "*", AUDIT_FILE)))
    if not paths:
        paths.append(os.path.join(default_weather_dir(), AUDIT_FILE))
    rows = read_weather_audit(paths, since=args.since, facility_id=args.facility)
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for r in rows:
        who = f" [{r['facility_id']}]" if r.get("facility_id") else ""
        sent = "SENT " if r.get("sent") else "local"
        err = f"  ! {r['error']}" if r.get("error") else ""
        print(
            f"{r.get('ts', '?')}  {r.get('service', '?'):10s} {r.get('privacy', '?'):7s} "
            f"{sent} {r.get('cache', '?'):4s}{who}  {r.get('url', '')}"
            f"  ({r.get('purpose') or '-'}){err}"
        )
    n_sent = sum(1 for r in rows if r.get("sent"))
    print(
        f"\n{len(rows)} request(s), {n_sent} sent, {len(rows) - n_sent} served locally; "
        f"from {', '.join(paths)}"
    )
    return 0


def _pf_errors(fn):
    """Print lifecycle / lock / lookup errors as ``error: ...`` with exit code 1 (2 = later)."""

    def wrapped(args) -> int:
        from .portfolio import LifecycleError, PortfolioLocked

        try:
            return fn(args)
        except NotImplementedError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        except (PortfolioLocked, LifecycleError, FileNotFoundError, ValueError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        except KeyError as e:
            print(f"error: {e.args[0] if e.args else e}", file=sys.stderr)
            return 1

    wrapped.__name__ = fn.__name__
    return wrapped


def _portfolio(args):
    from .portfolio import Portfolio, find_workspace

    ws = find_workspace(getattr(args, "workspace", None))
    if ws is None:
        where = getattr(args, "workspace", None) or os.environ.get("CAMBER_PORTFOLIO")
        hint = f"{where} is not a portfolio workspace" if where else "no portfolio workspace"
        raise FileNotFoundError(
            f"{hint}: pass --workspace PATH or set CAMBER_PORTFOLIO "
            "(create one with `camber portfolio init <root>`)"
        )
    return Portfolio(ws)


@_pf_errors
def _cmd_portfolio_init(args) -> int:
    from .portfolio import Portfolio, is_workspace

    existed = is_workspace(args.root)
    pf = Portfolio.init(args.root)
    verb = "already a workspace" if existed else "created workspace"
    print(f"{verb}: {pf.root}\n  store: {pf.store_root}")
    if not existed:
        print(f"next: export CAMBER_PORTFOLIO={pf.root}; camber facility add <name> --reason ...")
    return 0


@_pf_errors
def _cmd_portfolio_adopt(args) -> int:
    from .portfolio import Portfolio

    pf = Portfolio.adopt(args.store, args.root, reason=args.reason)
    n = len(pf.facilities())
    print(f"adopted {pf.store_root} into workspace {pf.root} ({n} facilities, nothing moved)")
    return 0


@_pf_errors
def _cmd_portfolio_status(args) -> int:
    st = _portfolio(args).status()
    if args.json:
        print(json.dumps(st, indent=2, default=str))
        return 0
    print(f"workspace : {st['root']}  (schema {st['schema_version']})")
    print(f"store     : {st['store']}")
    counts = ", ".join(f"{k} {v}" for k, v in st["by_state"].items() if v) or "none"
    print(f"facilities: {st['facilities']} ({counts})")
    if st["unregistered"]:
        print(f"  unregistered store partitions (read as active): {', '.join(st['unregistered'])}")
    if st["tombstoned"]:
        print(f"tombstoned: {', '.join(st['tombstoned'])}")
    if st["tombstoned_with_data"]:
        print(
            "  data still stored under tombstoned ids (dropped from the registry only): "
            + ", ".join(st["tombstoned_with_data"])
        )
    print(f"legal holds: {', '.join(st['legal_holds']) or 'none'}")
    print(f"lock      : {'held by ' + st['locked_by'] if st['locked_by'] else 'free'}")
    print(f"audit     : {st['audit_records']} record(s)")
    print("retention defaults (`camber retention apply` enforces them):")
    for cls, rule in st["retention_defaults"].items():
        print(f"  {cls:16s} {', '.join(f'{k}={v}' for k, v in rule.items())}")
    return 0


def _audit_line(r: dict) -> str:
    move = ""
    if (r.get("from_state") or r.get("to_state")) and r.get("from_state") != r.get("to_state"):
        move = f" [{r.get('from_state') or '-'} -> {r.get('to_state') or '-'}]"
    d = r.get("details") or {}
    if "from" in d and "to" in d:
        move += f" [{d['from']!r} -> {d['to']!r}]"
    fid = f" {r['facility_id']}" if r.get("facility_id") else ""
    return (
        f"{r.get('ts', '?')}  {r.get('actor', '?')}@{r.get('host', '?')}  "
        f"{r.get('action', '?')}{fid}{move}  reason: {r.get('reason') or '-'}"
    )


@_pf_errors
def _cmd_portfolio_audit(args) -> int:
    rows = _portfolio(args).audit_log(facility_id=args.facility)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    for r in rows:
        print(_audit_line(r))
    print(f"\n{len(rows)} record(s).")
    return 0


def _print_migration(r: dict) -> None:
    head = "dry run -- nothing written" if r.get("dry_run") else "apply"
    print(f"portfolio migrate ({head}): {r['workspace']}")
    if not r["sources"] and not r["configs"]:
        print("  no legacy files given: pass fault/baseline store paths or --config CFG")
    for s in r["sources"]:
        fac = f" -> {', '.join(s['facilities'])}" if s["facilities"] else ""
        print(f"  [{s['status']:12s}] {s['kind'] or '?':9s} {s['path']} ({s['records']} rec){fac}")
    for c in r["configs"]:
        who = c["facility_id"] or f"UNRESOLVED ({c['problem']})"
        print(f"  config {c['config']} -> {who}")
    if r["labels"]:
        print("site labels:")
        for label, row in sorted(r["labels"].items()):
            if row["problem"]:
                cands = f": {', '.join(row['candidates'])}" if row["candidates"] else ""
                to = f"CANNOT MAP ({row['problem']}{cands})"
            else:
                to = f"{row['facility_id']}  (via {row['via']})"
            print(f"  {label!r:36s} {row['records']:4d} record(s) -> {to}")
    for fid, c in r["facilities"].items():
        parts = [f"{c.get(k, 0)} {k}" for k in ("faults", "baselines", "reports") if c.get(k)]
        extra = f", {c['merged']} merged" if c.get("merged") else ""
        extra += f", {c['skipped']} already migrated" if c.get("skipped") else ""
        print(f"  {fid}: {', '.join(parts) or 'nothing new'}{extra}")
    for m in r["merged"]:
        print(f"  merged {m['facility_id']} {m['equip']} ({m['kind']}): kept {m['kept']}")
    if r["problems"]:
        print("\ncannot migrate -- nothing will be written until these are resolved:")
        for p in r["problems"]:
            cands = f" (candidates: {', '.join(p['candidates'])})" if p.get("candidates") else ""
            print(f"  {p['what']}: {p['problem']}{cands}")
        print('resolve a label explicitly with --map "SITE=FACILITY_ID"; ambiguous labels are')
        print("never guessed, and ids of removed (tombstoned) facilities are never reused.")


@_pf_errors
def _cmd_portfolio_migrate(args) -> int:
    pf = _portfolio(args)
    if args.apply and not (args.reason or "").strip():
        raise ValueError("--apply needs --reason (every portfolio change is audited)")
    r = pf.migrate(
        args.paths, configs=args.config, mapping=args.map, apply=args.apply, reason=args.reason
    )
    if args.json:
        print(json.dumps(r, indent=2, default=str))
    else:
        _print_migration(r)
        if r["blocked"]:
            print("\nexit 1: plan blocked")
        elif r.get("dry_run"):
            print("\nplan is clean; re-run with --apply --reason ... to carry it out")
        elif r.get("changed"):
            print(f"\nmigrated; {len(r['stubs'])} legacy file(s) now redirect to state/<id>/")
        else:
            print("\nnothing to do: already migrated")
    return 1 if r["blocked"] else 0


@_pf_errors
def _cmd_facility_add(args) -> int:
    pf = _portfolio(args)
    e = pf.add_facility(
        args.name,
        reason=args.reason,
        facility_id=args.id,
        owner=args.owner,
        tags=args.tag or (),
        activate=args.activate,
        **({"private": True} if getattr(args, "private", False) else {}),
    )
    fid = e["facility_id"]
    print(f"added {fid} ({e['display_name']}) -- {e['state']}")
    if e.get("private"):
        print("private: weather requests default to offline (docs/WEATHER.md#privacy)")
    if e["state"] == "provisioning":
        print(f"next: camber facility activate {fid} --reason ...")
    return 0


@_pf_errors
def _cmd_facility_list(args) -> int:
    rows = _portfolio(args).facilities(state=args.state)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    print(f"{'facility_id':28s} {'state':13s} {'owner':16s} display name")
    for fid, e in rows.items():
        flag = "" if e.get("registered", True) else "  (unregistered)"
        print(f"{fid:28s} {e['state']:13s} {(e.get('owner') or '-'):16s} {e['display_name']}{flag}")
    print(f"\n{len(rows)} facilit{'y' if len(rows) == 1 else 'ies'}.")
    return 0


@_pf_errors
def _cmd_facility_show(args) -> int:
    from .portfolio import allowed_actions

    pf = _portfolio(args)
    e = pf.facility(args.id)
    info = {
        "facility_id": args.id,
        **e,
        "has_data": args.id in pf.store.facilities(),
        "allowed_actions": allowed_actions(e["state"]),
        "legal_hold": args.id in pf.legal_holds(),
        "retention": pf.effective_retention(args.id),
        "state_dir": pf.state_dir(args.id),
        "manifest": pf.manifest(args.id),
        "bundles": pf.bundles(args.id),
        "audit": pf.audit_log(facility_id=args.id),
    }
    if args.json:
        print(json.dumps(info, indent=2, default=str))
        return 0
    for k in ("facility_id", "display_name", "name", "state", "created_at", "state_changed_at"):
        print(f"{k:17s}: {info.get(k) if info.get(k) is not None else '-'}")
    print(f"{'owner':17s}: {info.get('owner') or '-'}")
    print(f"{'tags':17s}: {', '.join(info.get('portfolio') or []) or '-'}")
    print(f"{'has data':17s}: {'yes' if info['has_data'] else 'no'}")
    print(f"{'legal hold':17s}: {'yes' if info['legal_hold'] else 'no'}")
    if info.get("private"):
        print(f"{'private':17s}: yes (weather requests default to offline)")
    print(f"{'allowed actions':17s}: {', '.join(info['allowed_actions']) or 'none'}")
    if info.get("offboarding"):
        print(f"{'grace ends':17s}: {info['offboarding'].get('grace_until')}")
    if info.get("archive"):
        a = info["archive"]
        print(f"{'archived':17s}: {a.get('archived_at')} (bundle {a.get('bundle')})")
    for b in info["bundles"]:
        print(f"{'bundle':17s}: {b['bundle_id']} ({b.get('kind')})")
    print("retention:")
    for cls, r in info["retention"].items():
        rule = ", ".join(f"{k}={v}" for k, v in r["rule"].items())
        print(f"  {cls:16s} {rule}  ({r['source']})")
    man = info["manifest"]
    print(f"state ({info['state_dir']}):")
    rows = [(k, v) for k, v in (man.get("files") or {}).items()]
    rows += [(k, v) for k, v in (man.get("external") or {}).items()]
    for rel, e in rows:
        size = "missing" if e.get("missing") else f"{e.get('bytes')} B"
        print(f"  {e.get('kind', '?'):10s} {rel}  ({size}, sha256 {str(e.get('sha256'))[:12]})")
    if not rows:
        print("  none")
    print("audit:")
    for r in info["audit"]:
        print(f"  {_audit_line(r)}")
    return 0


@_pf_errors
def _cmd_facility_rename(args) -> int:
    e = _portfolio(args).rename(args.id, args.display_name, reason=args.reason)
    print(f"{args.id}: display name is now {e['display_name']!r}")
    return 0


@_pf_errors
def _cmd_facility_private(args) -> int:
    e = _portfolio(args).set_private(args.id, not args.off, reason=args.reason)
    if e.get("private"):
        print(f"{args.id}: private -- weather requests default to offline")
    else:
        print(f"{args.id}: not private -- weather requests follow the config")
    return 0


@_pf_errors
def _cmd_facility_transition(args) -> int:
    r = _portfolio(args).transition(args.id, args.facility_cmd, reason=args.reason)
    print(f"{r['facility_id']}: {r['from_state']} -> {r['to_state']}")
    return 0


def _confirmed(args, what: str, *, typed_only: bool = False, action: str = "--apply") -> None:
    """Raise ``ValueError`` unless ``action`` (``--apply``) is confirmed (``--yes``,
    ``--confirm ID`` or a typed answer on an interactive terminal). ``typed_only`` refuses
    ``--yes`` (purge)."""
    typed = getattr(args, "confirm", None)
    if typed is not None:
        if typed != what:
            raise ValueError(f"--confirm {typed!r} does not match {what!r}; nothing changed")
        return
    if getattr(args, "yes", False) and not typed_only:
        return
    if sys.stdin is not None and sys.stdin.isatty():
        answer = input(f"type {what} to confirm (anything else aborts): ").strip()
        if answer == what:
            return
        raise ValueError("confirmation did not match; nothing changed")
    need = f"--confirm {what}" if typed_only else f"--yes (or --confirm {what})"
    extra = " (--yes is not enough for an irreversible purge)" if typed_only else ""
    raise ValueError(f"{action} needs confirmation: pass {need}{extra}")


def _need_apply_reason(args) -> str:
    if args.apply and not (args.reason or "").strip():
        raise ValueError("--apply needs --reason (every portfolio change is audited)")
    return args.reason if (args.reason or "").strip() else "(dry run)"


def _print_cascade(r: dict) -> None:
    head = "dry run -- nothing changed" if r.get("dry_run") else "done"
    print(f"{r['action']} {r['facility_id']}: {r['from_state']} -> {r['to_state']}  ({head})")
    if r.get("grace_until"):
        print(f"  grace period ends : {r['grace_until']}")
    if r.get("skip_grace"):
        print("  grace period      : skipped (--skip-grace, audited)")
    exp = r.get("export")
    if exp:
        print(
            f"  footprint         : {exp['files']} file(s), {exp['bytes']} B, "
            f"{exp['store_rows']} stored row(s)"
        )
    if r.get("bundle"):
        print(f"  bundle            : {r['bundle']}")
    elif r["action"] in ("offboard", "archive") and r.get("dry_run"):
        print("  bundle            : a new verified export bundle is written first")
    if r.get("counts"):
        c = r["counts"]
        print(f"  bundle holds      : {c['files']} file(s), {c['store_rows']} stored row(s)")
    for path in r.get("deletes") or []:
        print(f"  deletes           : {path}")
    ext = r.get("deletes_external")
    if isinstance(ext, list):
        for path in ext:
            print(f"  deletes (report)  : {path}")
    for k in r.get("kept_external") or []:
        print(f"  kept in place     : {k['path']} ({k['kind']}; may be shared)")
    for b in r.get("bundles") or []:
        print(f"  deletes bundle    : {b}")
    if r.get("restored"):
        rs = r["restored"]
        print(
            f"  restored          : {rs['store']} store, {rs['rollups']} rollup, {rs['state']} "
            f"state, {rs['external']} external file(s); checksums verified"
        )
        for p in rs.get("external_skipped") or []:
            print(f"  not restored      : {p} (the path is taken)")


@_pf_errors
def _cmd_facility_cascade(args) -> int:
    verb = args.facility_cmd
    pf = _portfolio(args)
    reason = _need_apply_reason(args)
    kw: dict = {}
    if verb == "archive":
        kw["skip_grace"] = args.skip_grace
    if verb == "restore" and args.bundle:
        kw["bundle"] = args.bundle
    if args.apply:
        pf.facility(args.id)  # an unknown id fails before any prompt
        _confirmed(args, args.id, typed_only=verb == "purge")
        if verb == "purge":
            kw["confirm"] = args.id
    r = getattr(pf, verb)(args.id, reason=reason, apply=args.apply, **kw)
    if args.json:
        print(json.dumps(r, indent=2, default=str))
    else:
        _print_cascade(r)
        if r.get("dry_run"):
            conf = f"--confirm {args.id}" if verb == "purge" else "--yes"
            print(f"\nre-run with --apply --reason ... {conf} to carry it out")
    return 0


@_pf_errors
def _cmd_facility_export(args) -> int:
    man = _portfolio(args).export(args.id, reason=args.reason)
    c = man["counts"]
    print(
        f"exported {args.id} -> archive/{args.id}/{man['bundle_id']} ({c['files']} file(s), "
        f"{c['store_rows']} stored row(s), sha256 manifest verified)"
    )
    return 0


@_pf_errors
def _cmd_facility_bundles(args) -> int:
    rows = _portfolio(args).bundles(args.id, verify=args.verify)
    if args.json:
        print(json.dumps(rows, indent=2, default=str))
        return 0
    bad = 0
    for b in rows:
        c = b.get("counts") or {}
        ver = ""
        if "verify" in b:
            ok = b["verify"]["ok"]
            bad += 0 if ok else 1
            ver = "  verified" if ok else "  FAILED: " + "; ".join(b["verify"]["problems"][:3])
        print(
            f"{b['bundle_id']:32s} {b.get('kind') or '?':9s} {c.get('files', '?')} file(s), "
            f"{c.get('store_rows', '?')} row(s){ver}"
        )
    print(f"\n{len(rows)} bundle(s).")
    return 1 if bad else 0


# ----- 0.95 (#18 step 4): retention and store partitions ----------------------------------------


def _print_rule(rule: dict) -> str:
    return ", ".join(f"{k}={v}" for k, v in rule.items() if k not in ("source", "min_age_days"))


@_pf_errors
def _cmd_retention_show(args) -> int:
    pf = _portfolio(args)
    doc = pf.retention_policy()
    if args.facility:
        pf.facility(args.facility)
        eff = pf.effective_retention(args.facility)
        if args.json:
            print(json.dumps(eff, indent=2))
            return 0
        held = " (LEGAL HOLD: nothing is deleted)" if args.facility in doc["legal_holds"] else ""
        print(f"retention for {args.facility}{held}:")
        for cls, r in eff.items():
            print(f"  {cls:16s} {_print_rule(r['rule']):40s} ({r['source']})")
        return 0
    if args.json:
        print(json.dumps(doc, indent=2))
        return 0
    print("portfolio defaults:")
    for cls, r in doc["defaults"].items():
        print(f"  {cls:16s} {_print_rule(r)}")
    overrides = {
        f: {c: r for c, r in v["rules"].items() if r["source"] == "facility"}
        for f, v in doc["facilities"].items()
    }
    rows = [(f, c, r) for f, v in overrides.items() for c, r in v.items()]
    print("facility overrides:" + ("" if rows else " none"))
    for f, c, r in rows:
        print(f"  {f:28s} {c:16s} {_print_rule(r)}")
    print(f"legal holds: {', '.join(doc['legal_holds']) or 'none'}")
    print("precedence: legal hold > facility override > portfolio default; audit is never deleted")
    return 0


@_pf_errors
def _cmd_retention_set(args) -> int:
    from .portfolio._retention import parse_rule_args

    new = _portfolio(args).set_retention(
        args.data_class, parse_rule_args(args.rule), reason=args.reason
    )
    print(f"default {args.data_class}: {_print_rule(new)}")
    return 0


@_pf_errors
def _cmd_retention_override(args) -> int:
    from .portfolio._retention import parse_rule_args

    if args.clear == bool(args.rule):
        raise ValueError("give KEY=VALUE rule(s) or --clear (one of them)")
    eff = _portfolio(args).set_retention_override(
        args.id,
        args.data_class,
        None if args.clear else parse_rule_args(args.rule),
        reason=args.reason,
    )
    r = eff[args.data_class]
    print(f"{args.id} {args.data_class}: {_print_rule(r['rule'])} ({r['source']})")
    return 0


@_pf_errors
def _cmd_retention_hold(args) -> int:
    pf = _portfolio(args)
    if args.retention_cmd == "hold":
        h = pf.hold(args.id, reason=args.reason)
        print(
            f"{args.id}: legal hold since {h['since']} -- nothing of it is deleted until released"
        )
    else:
        had = pf.release_hold(args.id, reason=args.reason)
        print(f"{args.id}: " + ("hold released" if had else "was not held"))
    return 0


def _print_retention(r: dict) -> None:
    head = "dry run -- nothing changed" if r.get("dry_run") else "applied"
    print(f"retention apply as of {r['now']} ({head})")
    for fid, fp in r["facilities"].items():
        if fp["held"]:
            print(f"  {fid}: LEGAL HOLD -- skipped")
            continue
        parts = []
        if fp["raw"]:
            rows = sum(p["rows"] for p in fp["raw"])
            parts.append(
                f"{len(fp['raw'])} raw partition(s) ({rows} rows) -> roll up, verify, prune"
            )
        for k in ("hourly", "daily"):
            if fp[k]:
                parts.append(f"{len(fp[k])} {k} rollup partition(s)")
        if fp["findings"]:
            parts.append(f"{len(fp['findings'])} closed fault(s)")
        for k, label in (("drift_versions", "drift"), ("mv_versions", "M&V")):
            if fp[k]:
                parts.append(f"{fp[k]} superseded {label} baseline version(s)")
        rep = [x for x in fp["reports"] if x["unchanged"]]
        if rep:
            parts.append(f"{len(rep)} old report(s)")
        if fp["weather_audit_lines"]:
            parts.append(f"{fp['weather_audit_lines']} weather-audit line(s)")
        for x in fp["reports"]:
            if not x["unchanged"]:
                print(f"  {fid}: keeping {x['path']} (changed since CAMBER wrote it)")
        for leg in fp["skipped_legacy"]:
            print(
                f"  {fid}: year {leg['year']} holds year-only files (straddling the cutoff, or "
                "beside month partitions); run `camber store migrate-partitions` first"
            )
        if parts:
            print(f"  {fid}: " + "; ".join(parts))
    for fid in r.get("archive_due") or []:
        print(f"  {fid}: offboarding grace period ended -> archive")
    for p in r.get("problems") or []:
        print(f"  ! {p}")
    if not r["changes"]:
        print("  nothing to do")


@_pf_errors
def _cmd_retention_apply(args) -> int:
    from .portfolio import Portfolio, PortfolioLocked

    pf = _portfolio(args)
    if args.apply:
        _need_apply_reason(args)
        _confirmed(args, args.facility or "apply")
        pf = Portfolio(pf.root, lock_timeout=args.wait)
    try:
        r = pf.apply_retention(
            apply=args.apply, facility_id=args.facility, now=args.now, reason=args.reason
        )
    except PortfolioLocked as e:
        print(f"error: {e} -- try again later", file=sys.stderr)
        return 75  # EX_TEMPFAIL: a cron run simply retries next time
    if args.json:
        print(json.dumps(r, indent=2, default=str))
    else:
        _print_retention(r)
        if r["dry_run"] and r["changes"]:
            print("\nre-run with --apply --reason ... --yes to carry it out")
    return 1 if r.get("problems") else 0


@_lock_scoped
def _cmd_store_migrate_partitions(args) -> int:
    from .store import ParquetStore

    if args.apply and not args.yes:
        print("error: --apply needs --yes (the store is rewritten in place)", file=sys.stderr)
        return 1
    try:
        r = ParquetStore(args.store).migrate_partitions(apply=args.apply, reason=args.reason)
    except (ValueError, OSError, RuntimeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(r, indent=2))
        return 0
    head = "dry run -- nothing changed" if r["dry_run"] else "applied"
    print(f"migrate-partitions {r['store']} ({head})")
    for p in r["partitions"]:
        print(f"  {p['facility_id']} year={p['year']}: {p['files']} file(s), {p['rows']} rows")
    if not r["partitions"]:
        print("  every partition is already year=/month=")
    elif r["dry_run"]:
        print("\nre-run with --apply --yes (and --reason inside a workspace) to convert them")
    return 0


def _cmd_store_verify(args) -> int:
    """Report which part files are canonical (read-only, no lock); exit 1 on an unreadable part,
    or with --strict on any non-canonical one."""
    from .store import _normalize

    try:
        r = _normalize.verify(args.store, facility_id=args.facility)
    except OSError as e:  # #337: a path inside the store by its store-relative name only
        where = os.path.relpath(e.filename, args.store) if isinstance(e.filename, str) else ""
        where = "" if where in ("", ".") or where.startswith("..") else f": {where}"
        print(f"error: {e.strerror or e}{where}", file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    c = r["counts"]
    left, empty = r["leftovers"], r["empty_facilities"]
    bad = not r["ok"] or (args.strict and (c["noncanonical"] > 0 or bool(left) or bool(empty)))
    if args.json:
        print(json.dumps(r, indent=2))
        return 1 if bad else 0
    print(f"store verify {r['store']} ({', '.join(r['stores'])}; read-only)")
    print(
        f"  {c['parts']} part(s): {c['canonical']} canonical, {c['noncanonical']} not canonical, "
        f"{c['unreadable']} unreadable"
    )
    print(
        f"  by origin: {c['legacy']} legacy (pre-0.103, no layout marker), {c['edge']} edge, "
        f"{c['rollup']} rollup; {c['bytes']} bytes"
    )
    shown = [p for p in r["parts"] if not p["canonical"]]
    for p in shown[: args.limit]:
        why = p["error"] or "; ".join(p["problems"])
        print(f"  {p['store']}/{p['path']} [{p['origin']}]: {why}")
    if len(shown) > args.limit:
        print(f"  ... and {len(shown) - args.limit} more (--json lists every part)")
    # 0.107 (#213): what an interrupted ingest left, and facilities that lost their data
    for x in left:
        what = {
            "swap": "interrupted partition swap",
            "trash": "interrupted partition delete",
            "aside": "partition moved aside by an interrupted ingest",
            "scratch": "ingest staging directory",
            "tmp": "temporary file of an interrupted registry or other write",  # #335
        }[x["kind"]]
        who = f" of {x['facility_id']}" if x["facility_id"] else ""
        state = ""
        if x["alive"]:  # #330: one made on another system is alive while its writer holds the store
            state = (
                " (made on another system by the writer that holds the store's claim now)"
                if x.get("elsewhere")
                else " (a writer holds the store now: it may be that write in progress)"
                if x["kind"] == "tmp"
                else " (its process is still running)"
            )
        mark = "!" if x["stranded"] else "-"
        print(f"  {mark} leftover {x['path']}: {what}{who}{state}")
    if any(x["stranded"] for x in left):
        print("    ! a facility's data is outside its partition; the next ingest recovers it")
    elif any(not x["alive"] for x in left):
        print("    the next ingest into this store removes or recovers these")
    elif any(x.get("elsewhere") for x in left):
        print(
            "    the next ingest removes these once that claim is let go, or taken over 10 s"
            " after its writer stopped"
        )
    elif left:
        print("    left alone while their writers run")
    for fe in empty:
        print(f"  - {fe['facility_id']} ({fe['state']}) is registered but has no part files")
    if c["noncanonical"]:
        print("\n`camber store normalize` rewrites them (edge and year-only parts excepted)")
    return 1 if bad else 0


@_lock_scoped
def _cmd_store_normalize(args) -> int:
    from .store import _normalize

    if args.apply and not args.yes:
        print("error: --apply needs --yes (part files are rewritten in place)", file=sys.stderr)
        return 1
    try:
        r = _normalize.normalize(
            args.store, facility_id=args.facility, apply=args.apply, reason=args.reason
        )
    except (ValueError, OSError, RuntimeError) as e:  # RuntimeError: a held lock (LockHeld)
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(r, indent=2))
        return 0
    head = "dry run -- nothing changed" if r["dry_run"] else "applied"
    print(f"store normalize {r['store']} ({', '.join(r['stores'])}; {head})")
    for p in r["partitions"]:
        after = "" if p["bytes_after"] is None else f" -> {p['bytes_after']}"
        print(
            f"  {p['store']} {p['facility_id']} {p['year']}-{p['month']:02d}: {p['parts']} "
            f"part(s), {p['rows']} rows, {p['bytes_before']}{after} bytes"
        )
    for s in r["skipped"]:
        print(f"  left alone: {s['store']} {s['facility_id']}: {s['parts']} part(s), {s['reason']}")
    if not r["partitions"]:
        print("  nothing to rewrite")
    else:
        after = "" if r["bytes_after"] is None else f" -> {r['bytes_after']}"
        print(f"  total: {r['parts']} part(s), {r['rows']} rows, {r['bytes_before']}{after} bytes")
        if r["dry_run"]:
            print("\nre-run with --apply --yes (and --reason inside a workspace) to rewrite them")
    return 0


# ---- 0.95 edge lifecycle (#18 step 5): central reconciliation -----------------------------------
def _edge_ws(p) -> None:
    p.add_argument(
        "--workspace",
        help="portfolio workspace root (default: $CAMBER_PORTFOLIO, else the current dir)",
    )


def _print_reconcile(rep: dict, limit: int) -> None:
    src = rep["source"]
    print(
        f"edge reconcile ({'read-only' if rep.get('read_only') else 'applied'}) {src['kind']} "
        f"{src['path']}: {rep['objects_scanned']} object(s) scanned"
    )
    print("  " + "  ".join(f"{k} {v}" for k, v in rep["counts"].items()))
    rows = rep["objects"]
    for r in rows[:limit]:
        who = r["facility_id"] or "-"
        act = f"  -> {r['action']}" if r.get("action") else ""
        print(f"  {r['category']:16s} {who:28s} {r['key']}  ({r['detail']}){act}")
    if len(rows) > limit:
        print(f"  ... {len(rows) - limit} more (use --json or --limit)")
    # 0.108 (#229): parts of one facility holding identical rows under different keys
    for g in rep.get("row_duplicates", [])[:limit]:
        act = f"-> {g['action']} {len(g['extra'])}" if g["action"] else f"left alone: {g['detail']}"
        print(f"  row duplicates {g['facility_id']} ({g['rows']} rows) {act}")
        for p in g["parts"]:
            mark = "keep  " if p["key"] == g["keep"] else "extra "
            print(f"    {mark}{p['key']}  {p['bytes']} bytes, {p['landed_at']}")


@_pf_errors
def _cmd_edge_reconcile(args) -> int:
    from .edge.landing import reconcile

    pf = _portfolio(args)
    if args.yes and not args.apply:
        raise ValueError("--yes confirms --apply; pass both to remove row-duplicate parts")
    if args.yes and (args.keys or args.landing):
        raise ValueError(
            "--yes removes row-duplicate parts from the workspace store; drop --keys / --landing"
        )
    dedupe = None
    if args.apply:
        from .edge.quarantine import quarantine_reconciled, remove_row_duplicates

        if args.keys:
            raise ValueError(
                "--apply works on the workspace store or a local --landing directory; CAMBER "
                "never moves cloud objects (route uploads with a broker, see docs/EDGE-DEPLOY.md)"
            )
        rep = quarantine_reconciled(pf, landing=args.landing, reason=args.reason)
        if args.yes:
            dedupe = remove_row_duplicates(pf, reason=args.reason, apply=True, yes=True)
            rep["row_duplicates"] = dedupe["groups"]
            rep["duplicate_copies"] = dedupe["copies"]
            rep["duplicates_removed"] = dedupe["copies"]
    else:
        rep = reconcile(pf, landing=args.landing, keys=args.keys, prefix=args.prefix or "")
    if args.json:
        print(json.dumps(rep, indent=2, default=str))
        return 0
    _print_reconcile(rep, args.limit)
    if args.apply:
        print(f"  quarantined {rep['quarantined']} object(s) (audited)")
        if dedupe is not None:
            print(
                f"  removed {dedupe['copies']} row-duplicate copy(ies), {dedupe['bytes']} bytes "
                "(audited; a facility under a legal hold keeps them in quarantine)"
            )
        elif rep.get("duplicate_copies"):
            print(f"  {rep['duplicate_copies']} row-duplicate copy(ies) kept (add --yes)")
    else:
        if rep["to_quarantine"]:
            hint = "" if args.keys else " (--apply --reason R to move them)"
            print(f"  {rep['to_quarantine']} object(s) should be quarantined{hint}")
        if rep.get("duplicate_copies"):
            print(
                f"  {rep['duplicate_copies']} row-duplicate copy(ies) beside the oldest "
                "(--apply --yes --reason R to remove them)"
            )
    return 0


@_pf_errors
def _cmd_edge_land(args) -> int:
    from .edge.quarantine import land

    rep = land(_portfolio(args), args.inbox, apply=args.apply, reason=args.reason)
    if args.json:
        print(json.dumps(rep, indent=2, default=str))
        return 0
    c = rep["counts"]
    head = "applied" if rep["applied"] else "dry run; --apply --reason R to move"
    print(
        f"edge land ({head}) {rep['inbox']}: {c['store']} to the store, "
        f"{c['quarantine']} to quarantine, {c['inbox']} left in the inbox"
    )
    for r in rep["objects"][: args.limit]:
        if r["to"] != "store":
            print(f"  {r['to']:10s} {r['category']:16s} {r['key']}  ({r['detail']})")
        elif r.get("merged"):  # 0.108: a rolling window, stored as the union
            m = r["merged"]
            print(
                f"  {'store':10s} {'merges':16s} {r['key']}  (with {', '.join(r['replaces'])}, "
                f"as {m['stored_as'].rsplit('/', 1)[-1]}: {m['kept_old_rows']} stored row(s) "
                f"kept, {m['new_rows']} new, {m['revised']} revised)"
            )
        elif r.get("replaces"):
            print(f"  {'store':10s} {'replaces':16s} {r['key']}  ({', '.join(r['replaces'])})")
    errors = rep.get("errors") or []
    for e in errors:  # 0.108 (#247): one bad object is reported, the run went on
        print(f"  error      {e['key']}: {e['error']}", file=sys.stderr)
    return 1 if errors and rep["applied"] else 0


@_pf_errors
def _cmd_edge_quarantine(args) -> int:
    from .edge import quarantine as q

    pf = _portfolio(args)
    if args.q_cmd == "list":
        rows = q.list_quarantine(pf, facility_id=args.facility)
        if args.json:
            print(json.dumps(rows, indent=2, default=str))
            return 0
        if not rows:
            print("quarantine is empty")
            return 0
        for r in rows:
            print(
                f"{r['status']:10s} {str(r.get('facility_id') or '-'):28s} "
                f"{str(r.get('category') or '-'):16s} {r['key']}  "
                f"({r.get('quarantined_at') or '?'}: {r.get('detail') or ''})"
            )
        print(f"{len(rows)} object(s) in quarantine")
        return 0
    if args.q_cmd == "release":
        rep = q.release(
            pf, facility_id=args.facility, keys=args.key, reason=args.reason, apply=args.apply
        )
    else:
        rep = q.discard(
            pf,
            facility_id=args.facility,
            keys=args.key,
            reason=args.reason,
            apply=args.apply,
            yes=args.yes,
            confirm=args.confirm,
        )
    if args.json:
        print(json.dumps(rep, indent=2, default=str))
        return 0
    verb = {"release": "released", "discard": "discarded"}[args.q_cmd]
    head = verb if rep["applied"] else f"would be {verb} (dry run; --apply)"
    print(f"{len(rep['planned'])} object(s) {head}")
    for k in rep["planned"]:
        print(f"  {k}")
    for r in rep["refused"]:
        print(f"  refused {r['key']}: {r['why']}")
    return 1 if rep["refused"] and not rep["planned"] else 0


def _cmd_edge_decommission(args) -> int:
    """Flush the spool, wait for acks, retire the device (dry run unless --apply)."""
    import dataclasses

    from .edge.config import build_forwarder, load_config
    from .edge.decommission import decommission
    from .portfolio import Portfolio, PortfolioLocked, find_workspace

    cfg = load_config(args.config)
    fwd = build_forwarder(cfg, source=_NoSource())
    ws = find_workspace(args.workspace)
    if args.workspace and ws is None:
        print(f"error: {args.workspace} is not a portfolio workspace", file=sys.stderr)
        return 1
    try:
        res = decommission(
            fwd.spool,
            fwd.sink,
            facility_id=cfg.facility_id,
            device_id=args.device or cfg.device_id,
            reason=args.reason,
            apply=args.apply,
            yes=args.yes,
            confirm=args.confirm,
            force=args.force,
            wait=args.wait,
            portfolio=Portfolio(ws) if ws else None,
        )
    except (ValueError, PortfolioLocked) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(dataclasses.asdict(res), indent=2, default=str))
        return 1 if res.refused and not res.dry_run else 0
    head = "dry run; --apply to act" if res.dry_run else "applied"
    print(
        f"edge decommission ({head}) facility '{res.facility_id}' device '{res.device_id}': "
        f"{res.pending_before} batch(es) pending, {res.forwarded} flushed, "
        f"{res.pending_after} unacknowledged"
    )
    if res.refused:
        print(f"  {'would refuse' if res.dry_run else 'REFUSED'}: {res.refused}")
        return 0 if res.dry_run else 1
    if res.dry_run:
        print("  would retire the device (spool takes no new batches) and note it in the registry")
        return 0
    word = "already retired" if res.already_retired else "retired"
    print(
        f"  {word} at {(res.receipt or {}).get('retired_at')}" + (" (FORCED)" if res.forced else "")
    )
    for u in res.unacknowledged:
        print(f"  unacknowledged, kept on disk: {u['key']} ({u['bytes']} bytes)")
    if res.registry_noted:
        print(f"  registry: {res.registry_noted}")
    else:
        print(
            "  no portfolio workspace here: copy the spool's retired.json to the portfolio host "
            "and run `camber edge record-retirement retired.json --reason R`"
        )
    return 0


class _NoSource:
    """A source placeholder: decommissioning never reads the BAS, it only flushes the spool."""

    def point_names(self):
        return []

    def load_points(self, names, resample=None):
        return None


@_pf_errors
def _cmd_edge_bucket_rules(args) -> int:
    """Print (or write) provider lifecycle JSON from a retention policy. Never calls a cloud API."""
    from .edge.bucket_rules import bucket_lifecycle_rules, policy_from_portfolio

    facilities = list(args.facility or []) or None
    if args.policy:
        with open(args.policy, encoding="utf-8") as fh:
            policy = json.load(fh)
    else:
        policy, facs = policy_from_portfolio(_portfolio(args))
        facilities = facilities or facs
    out = bucket_lifecycle_rules(
        policy,
        provider=args.provider,
        facilities=facilities,
        prefix=args.prefix or "",
        container=args.container,
        layout=args.layout,
    )
    doc = json.dumps(out["document"], indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(doc + "\n")
    if args.json:
        print(doc)
        return 0
    print(f"# {args.provider} lifecycle rules (dry run: nothing was sent to any cloud)")
    for row in out["plan"]:
        n = len(row["prefixes"])
        print(f"#   {row['class']}: delete after {row['days']} days ({n} prefix(es))")
    for note in out["notes"]:
        print(f"#   note: {note}")
    print(f"# review, then apply yourself: {out['apply_with']}")
    if args.out:
        print(f"# wrote {args.out}")
    else:
        print(doc)
    return 0


@_pf_errors
def _cmd_edge_record_retirement(args) -> int:
    from .edge.decommission import record_retirement

    with open(args.receipt, encoding="utf-8") as fh:
        receipt = json.load(fh)
    r = record_retirement(_portfolio(args), receipt, reason=args.reason)
    print(f"{r['facility_id']}: device {r['device_id']} retirement {r['noted']}")
    return 0


# --------------------------------------------------------------------------- drift subcommands
#
# The baseline store is written by exactly two verbs -- `freeze` (create a missing reference) and
# `accept` (move an existing one, attributed). `run`/`report` open it read-only: a run that mints
# the baseline it scores against would define away the very drift it is meant to catch.


def _drift_banner() -> str:
    from .driftthresholds import MAGNITUDE_NOTE, TEMPORAL_NOTE

    return f"\nHow to read these severities:\n  - {MAGNITUDE_NOTE}.\n  - {TEMPORAL_NOTE}."


def _drift_load(args):
    """Load a config file and the base dir its relative paths resolve against."""
    from .config import load_config

    return load_config(args.config), os.path.dirname(os.path.abspath(args.config))


def _drift_ctx(cfg, base):
    from .config import _facility_context

    return _facility_context(cfg, base)


def _state_lock(ctx, *, write: bool = True):
    """The workspace lock for a per-facility state write -- a drift or M&V baseline store (fail
    fast); a no-op outside a workspace or for a dry run."""
    import contextlib

    if not ctx.workspace or not write:
        return contextlib.nullcontext()
    # 0.108 (#252): no baseline write for an archived or purged facility
    ctx.require_writable("this baseline write")
    from .portfolio._lock import portfolio_lock

    return portfolio_lock(ctx.workspace, timeout=0.0)


def _state_audit(ctx, action: str, *, reason: str, details: dict) -> None:
    """Audit a per-facility state change inside a workspace (``drift.*``, ``mv.*``), with the
    facility's lifecycle state; a no-op outside a workspace."""
    if not ctx.workspace:
        return
    from .portfolio import Portfolio
    from .portfolio._audit import append_audit, audit_record

    state = Portfolio(ctx.workspace).facility(ctx.facility_id).get("state")
    append_audit(
        ctx.workspace,
        audit_record(
            action,
            facility_id=ctx.facility_id,
            from_state=state,
            to_state=state,
            reason=reason,
            details=details,
        ),
    )


def _print_drift(result) -> None:
    rank = {"fault": 0, "warn": 1, "info": 2, "ok": 3}
    for fam in result.families:
        ref = getattr(fam, "reference", None)
        against = (
            f"reference {ref['equip']} {tuple(fam.baseline)}"
            if ref and ref.get("equip")
            else f"known-good period {tuple(fam.baseline)}"
            if ref
            else f"baseline {tuple(fam.baseline)}"
        )
        print(f"\n{fam.label} — {fam.equip_class}  ({against} vs current {tuple(fam.current)})")
        if not fam.diagnoses:
            print("  no equipment produced a verdict")
        for d in sorted(fam.diagnoses, key=lambda x: rank.get(x.severity, 9)):
            causes = "; ".join(getattr(d, "causes", []) or []) or "steady"
            print(f"  [{d.severity:5s}] {d.equip:12s} locus={d.locus:14s} {causes}")
        if fam.plant is not None:
            print(f"  plant: {fam.plant.summary}")
        for row in fam.unevaluated:
            why = row.get("reason", "not evaluated")
            detail = (
                ", ".join(row.get("declined") or [])
                if row.get("declined")
                else "needs " + ", ".join(row.get("roles_required") or [])
            )
            print(f"  [ n/a ] {row['equip']:12s} not evaluated — {why} ({detail})")
    print(_drift_banner())


def _cmd_drift_run(args) -> int:
    from .config import run_drift_config

    cfg, base = _drift_load(args)
    res = run_drift_config(cfg, base_dir=base, run_id=args.run_id or None)
    if res is None:
        print("config has no 'drift' section (or it names no families) — nothing to do")
        return 0
    _print_drift(res)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        dpath = os.path.join(args.out, "drift.json")
        json.dump(res.as_dict(), open(dpath, "w", encoding="utf-8"), indent=2, default=str)
        fpath = os.path.join(args.out, "findings.json")
        json.dump(
            [f.as_dict() for f in res.findings],
            open(fpath, "w", encoding="utf-8"),
            indent=2,
            default=str,
        )
        print(f"\nwrote {dpath}\nwrote {fpath}")
        from .config import _record_outputs

        _record_outputs(_drift_ctx(cfg, base), {dpath: "report", fpath: "report"})
    return 0


def _cmd_drift_report(args) -> int:
    from .config import data_sources, run_drift_config
    from .report.drift import drift_report_html

    cfg, base = _drift_load(args)
    res = run_drift_config(
        cfg, base_dir=base, run_id=args.run_id or None, evidence=bool(args.charts)
    )
    if res is None:
        print("config has no 'drift' section (or it names no families) — nothing to do")
        return 0
    html = drift_report_html(
        res, charts=bool(args.charts), data_sources=data_sources(cfg, base_dir=base)
    )
    open(args.out, "w", encoding="utf-8").write(html)
    from .config import _record_outputs

    _record_outputs(_drift_ctx(cfg, base), {args.out: "report"})
    n = sum(len(f.diagnoses) for f in res.families)
    print(f"wrote {args.out}  ({n} verdict(s) across {len(res.families)} family/families)")
    return 0


def _cmd_drift_freeze(args) -> int:
    """Create the missing baselines a drift comparison measures against — the only create path."""
    from .config import _baseline_store, _record_outputs, run_drift_config
    from .portfolio import PortfolioLocked

    cfg, base = _drift_load(args)
    # 0.98 (#86, S4): a declared reference is re-read on every run; there is nothing to freeze
    declared = [
        f"{e.get('class')}:{e.get('family')}"
        for e in (cfg.get("drift") or {}).get("families", [])
        if e.get("reference") is not None
    ]
    if declared:
        print(
            "error: `drift freeze` refuses families that declare a reference ("
            + ", ".join(declared)
            + "): a declared reference is fitted in memory on every run and never frozen. "
            "Remove the reference from those families to freeze a stored baseline.",
            file=sys.stderr,
        )
        return 1
    ctx = _drift_ctx(cfg, base)
    reason = (args.reason or "").strip()
    if ctx.workspace and not args.dry_run and not reason:
        print("error: inside a portfolio workspace `drift freeze` needs --reason (audited)",
              file=sys.stderr)  # fmt: skip
        return 1
    try:
        with _state_lock(ctx, write=not args.dry_run):
            store, path, ctx = _baseline_store(cfg, base_dir=base, ctx=ctx)
            before = {r.fingerprint for r in store.records()}
            res = run_drift_config(
                cfg, base_dir=base, freeze_if_missing=True, run_id=args.run_id or None, store=store
            )
            if res is None:
                print("config has no 'drift' section (or it names no families) — nothing to do")
                return 0
            fresh = [r for r in store.records() if r.fingerprint not in before]
            new = len(fresh)
            if args.dry_run:
                print(
                    f"dry run: would freeze {new} new baseline(s); {len(before)} already frozen "
                    f"(left untouched). {path} not written."
                )
                return 0
            print(f"froze {new} new baseline(s); {len(before)} already frozen (left untouched)")
            if new:
                store.save(path)
                print(f"wrote {path}")
                _record_outputs(ctx, {path: "baselines"})
                _state_audit(
                    ctx,
                    "drift.freeze",
                    reason=reason,
                    details={"store": path, "frozen": sorted(f"{r.equip}/{r.kind}" for r in fresh)},
                )
            else:
                print(f"{path} left unchanged (nothing new to freeze)")
    except PortfolioLocked as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(_drift_banner())
    return 0


def _cmd_drift_list(args) -> int:
    from .config import _baseline_store

    cfg, base = _drift_load(args)
    store, path, _ctx = _baseline_store(cfg, base_dir=base)
    recs = store.records()
    if args.equip:
        recs = [r for r in recs if r.equip in set(args.equip)]
    if args.kind:
        recs = [r for r in recs if r.kind in set(args.kind)]
    if not recs:
        print(f"no frozen baselines in {path} (run `camber drift freeze` first)")
    for r in recs:
        window = f"{r.period_start}..{r.period_end}".strip(".")
        who = f" accepted_by={r.accepted_by}" if r.accepted_by else ""
        sup = f" supersedes={r.supersedes}" if r.supersedes else ""
        hist = f" history={len(r.history)}" if r.history else ""
        print(
            f"{r.equip:14s} {r.kind:26s} frozen_at={r.frozen_at or '-'} [{window}]"
            f"{who}{sup}{hist}  {r.reason}"
        )
    if args.json:
        json.dump(
            [r.as_dict() for r in recs],
            open(args.json, "w", encoding="utf-8"),
            indent=2,
            default=str,
        )
        print(f"wrote {args.json}")
    return 0


def _cmd_drift_accept(args) -> int:
    """Move frozen references to a newly fitted normal — an attributed operator decision."""
    from .portfolio import PortfolioLocked

    cfg, base = _drift_load(args)
    ctx = _drift_ctx(cfg, base)
    try:
        with _state_lock(ctx, write=not args.dry_run):
            return _drift_accept(args, cfg, base, ctx)
    except PortfolioLocked as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


def _drift_accept(args, cfg, base, ctx) -> int:
    from datetime import datetime, timezone

    from .config import _baseline_store, _record_outputs, drift_refit, load_config
    from .driftrun import accept_new_normal_from_periods

    store, path, ctx = _baseline_store(cfg, base_dir=base, ctx=ctx)
    at = args.run_id or datetime.now(timezone.utc).isoformat(timespec="seconds")
    period = tuple(args.period) if args.period else None

    want_equips = set(args.equip)
    want_kinds = set(args.kind) if args.kind else None
    before = {(r.equip, r.kind): r.frozen_at for r in store.records()}
    unknown = want_equips - {e for e, _ in before}
    for equip in sorted(unknown):
        print(f"note: {equip} has no frozen baseline yet — accepting will establish one")

    refits = drift_refit(cfg, base_dir=base, period=period, run_id=at)
    window = period or tuple(load_config(args.config)["drift"]["current"])

    # Say what could not be re-fit rather than silently moving fewer references than asked for.
    for equip, kind in sorted(before):
        if equip not in want_equips or (want_kinds and kind not in want_kinds):
            continue
        if (equip, kind) not in refits:
            print(f"could not refit {kind!r} for {equip} over {window} — leaving it frozen")

    recs = accept_new_normal_from_periods(
        store,
        refits,
        site=ctx.site,  # the label the runs key by (a store config's display name when unset)
        accepted_by=args.by,
        reason=args.reason,
        at=at,
        equips=want_equips,
        kinds=args.kind or None,
        period=window,
    )
    for r in recs:
        prev = before.get((r.equip, r.kind), "-")
        print(
            f"{r.equip}/{r.kind}: frozen_at {prev} -> {r.frozen_at} "
            f"(supersedes {r.supersedes or '-'}, history now {len(r.history)})"
        )
    if args.dry_run:
        print(f"dry run: would move {len(recs)} baseline(s). {path} not written.")
        return 0
    if recs:
        store.save(path)
        print(f"moved {len(recs)} baseline(s) — accepted by {args.by}: {args.reason}")
        print(f"wrote {path}")
        _record_outputs(ctx, {path: "baselines"})
        _state_audit(
            ctx,
            "drift.accept",
            reason=args.reason,
            details={
                "store": path,
                "accepted_by": args.by,
                "moved": [f"{r.equip}/{r.kind}" for r in recs],
                "at": at,
            },
        )
    else:
        print(f"nothing to accept; {path} left unchanged")
    return 0


# --------------------------------------------------------------------------- mv subcommands
#
# Versioned M&V baselines (#21 phase 21d). `run`, `list`, `propose` and `report` read the store;
# `freeze`, `rebaseline` and `adjust` are the only writers. Each writer needs --reason, is a dry
# run unless --apply is given, and -- inside a portfolio workspace -- takes the workspace lock
# (fail fast) and appends one `mv.<verb>` audit line. CAMBER never rebaselines automatically.


def _mv_suspended(plan_or_state, ctx) -> bool:
    state = plan_or_state if isinstance(plan_or_state, str) else plan_or_state.skipped_state
    if state:
        print(
            f"facility {ctx.facility_id} is {state}: skipped (no meters are read while it is not "
            "active; resume it with `camber facility resume`)"
        )
        return True
    return False


def _print_plan(plan, apply: bool) -> None:
    for ch in plan.changes:
        bits = [f"{ch['baseline']}: {ch['action']} {ch.get('version', '')}".rstrip()]
        if ch.get("window"):
            bits.append(f"window {ch['window'][0]}..{ch['window'][1]}")
        if ch.get("model"):
            bits.append(
                f"{ch.get('model_label') or ch['model']} R2 {ch['r2']:.3f} "
                f"CV(RMSE) {ch['cv_rmse']:.1%} "
                f"G14 {'ok' if ch['g14_accept'] else 'fail'} SEP "
                f"{'valid' if ch['sep_valid'] else 'invalid'}"
            )
        if ch.get("supersedes"):
            bits.append(f"supersedes {ch['supersedes']} for {', '.join(ch['triggers'])}")
        for e in ch.get("entries") or ():
            bits.append(f"entry: {e}")
        print("  " + "; ".join(bits))
        for c in ch.get("caveats") or ():
            print(f"    caveat: {c}")
    for r in plan.refused:
        extra = f" (needs {r['days_needed']} more days)" if r.get("days_needed") else ""
        print(f"  {r['baseline']}: not {plan.verb}d -- {r['why']}{extra}")
    if not plan.changes and not plan.refused:
        print("  no M&V meters found")


def _mv_write(args, verb: str, planner) -> int:
    """The shared write path: lock, plan, print, and (with --apply) save + manifest + audit."""
    from .config import _record_outputs
    from .portfolio import PortfolioLocked

    cfg, base = _drift_load(args)
    ctx = _drift_ctx(cfg, base)
    reason = (args.reason or "").strip()
    if not reason:
        print(f"error: `mv {verb}` needs --reason (it is recorded and audited)", file=sys.stderr)
        return 1
    try:
        with _state_lock(ctx, write=bool(args.apply)):
            plan = planner(cfg, base, reason)
            if _mv_suspended(plan, ctx):
                return 0
            print(f"mv {verb} -> {plan.path}")
            _print_plan(plan, args.apply)
            if not args.apply:
                print(
                    f"dry run: {len(plan.changes)} change(s) planned; nothing written "
                    "(pass --apply to write)"
                )
                return 0
            if not plan.changes:
                print(f"{plan.path} left unchanged (nothing to {verb})")
                return 0 if not plan.refused else 1
            plan.store.save(plan.path)
            print(f"wrote {plan.path}")
            _record_outputs(ctx, {plan.path: "mv_baselines"})
            _state_audit(
                ctx,
                f"mv.{verb}",
                reason=reason,
                details={"store": plan.path, "changes": plan.changes, "refused": plan.refused},
            )
    except PortfolioLocked as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _who(args) -> str:
    from .portfolio._audit import _actor

    return (getattr(args, "by", None) or "").strip() or _actor()


def _cmd_mv_freeze(args) -> int:
    """Freeze version 1 of each meter's M&V baseline (never overwrites one)."""
    from .mvrun import plan_freeze

    return _mv_write(
        args,
        "freeze",
        lambda cfg, base, reason: plan_freeze(
            cfg,
            base_dir=base,
            reason=reason,
            accepted_by=_who(args),
            equips=args.equip,
            allow_short=bool(args.allow_short),
            at=args.run_id or None,
            store_path=args.store,
        ),
    )


def _cmd_mv_rebaseline(args) -> int:
    """Supersede a meter's M&V baseline -- the attributed operator decision."""
    from .mvrun import plan_rebaseline

    prop = None
    if args.from_proposal:
        doc = json.load(open(args.from_proposal))
        rows = [m for m in doc.get("meters", []) if m.get("equip") == args.equip]
        if not rows or not rows[0].get("rebaseline"):
            print(
                f"error: {args.from_proposal} has no rebaseline proposal for {args.equip}",
                file=sys.stderr,
            )
            return 1
        prop = rows[0]["rebaseline"]
    return _mv_write(
        args,
        "rebaseline",
        lambda cfg, base, reason: plan_rebaseline(
            cfg,
            base_dir=base,
            equip=args.equip,
            reason=reason,
            accepted_by=args.by,
            period=args.period,
            as_of=args.as_of,
            trigger_ids=args.trigger or (),
            from_proposal=prop,
            at=args.run_id or None,
            store_path=args.store,
        ),
    )


def _cmd_mv_adjust(args) -> int:
    """Record accepted NRA / static-factor entries on a meter's live baseline version."""
    from .mvrun import plan_adjust

    specs = json.load(open(args.spec))
    if isinstance(specs, dict):
        specs = specs.get("adjustments", specs)
    return _mv_write(
        args,
        "adjust",
        lambda cfg, base, reason: plan_adjust(
            cfg,
            base_dir=base,
            equip=args.equip,
            specs=specs,
            reason=reason,
            accepted_by=args.by,
            as_of=args.as_of,
            at=args.run_id or None,
            store_path=args.store,
        ),
    )


def _mv_cfg(args):
    cfg, base = _drift_load(args)
    if getattr(args, "store", None):
        cfg = {**cfg, "mv_store": os.path.abspath(args.store)}
    return cfg, base


def _cmd_mv_run(args) -> int:
    """Measure every mv meter against its frozen version -- read-only."""
    from .config import run_mv_config
    from .mvrun import _facility_state

    cfg, base = _mv_cfg(args)
    ctx = _drift_ctx(cfg, base)
    state = _facility_state(ctx)
    if state not in (None, "active") and _mv_suspended(state, ctx):
        return 0
    if not cfg.get("mv"):
        print("config has no 'mv' section -- nothing to do")
        return 0
    findings = run_mv_config(cfg, base_dir=base)
    _print_findings(findings)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        fpath = os.path.join(args.out, "mv_findings.json")
        json.dump(
            [f.as_dict() for f in findings],
            open(fpath, "w", encoding="utf-8"),
            indent=2,
            default=str,
        )
        print(f"\nwrote {fpath}")
        from .config import _record_outputs

        _record_outputs(ctx, {fpath: "report"})
    return 0


def _cmd_mv_list(args) -> int:
    from .mvrun import _version_row, open_mv_store

    cfg, base = _mv_cfg(args)
    store, path, ctx = open_mv_store(cfg, base_dir=base)
    recs = store.records()
    if args.equip:
        recs = [r for r in recs if r.equip in set(args.equip)]
    if not recs:
        print(f"no frozen M&V baselines in {path} (run `camber mv freeze` first)")
    rows = []
    for r in recs:
        vs = store.versions(r.site, r.equip, r.kind)
        print(f"{r.equip}/{r.kind}: {len(vs)} version(s)")
        for v in vs:
            row = _version_row(v)
            rows.append({"equip": r.equip, "kind": r.kind, **row})
            trig = f" triggers={','.join(row['trigger_ids'])}" if row["trigger_ids"] else ""
            adj = f" adjustments={row['adjustments']}" if row["adjustments"] else ""
            ok = "" if row["verified"] else "  PROVENANCE MISMATCH"
            print(
                f"  {row['version']:4s} [{row['window'][0]}..{row['window'][1]}] "
                f"{row.get('model_label') or row['model'] or '-'} method={row['method']} "
                f"frozen_at={row['frozen_at']} "
                f"by={row['accepted_by'] or '-'}{trig}{adj}  {row['reason']}{ok}"
            )
    if args.json:
        json.dump(rows, open(args.json, "w", encoding="utf-8"), indent=2, default=str)
        print(f"wrote {args.json}")
    return 0


def _cmd_mv_propose(args) -> int:
    from .mvrun import propose

    cfg, base = _mv_cfg(args)
    ctx = _drift_ctx(cfg, base)
    doc = propose(cfg, base_dir=base, as_of=args.as_of, equips=args.equip)
    if _mv_suspended(doc["skipped_state"] or "", ctx):
        return 0
    for m in doc["meters"]:
        head = f"{m['equip']}/{m['kind']}"
        if "version" not in m:
            print(f"{head}: nothing frozen yet (`camber mv freeze`)")
        else:
            rb = m["rebaseline"]
            print(
                f"{head}: live {m['version']} [{m['window'][0]}..{m['window'][1]}] -> "
                f"proposal: {rb['outcome']}"
            )
            if m.get("baseline_data_changed"):
                print("  caveat: the data under the frozen window changed since it was frozen")
            for t in rb["triggers"]:
                st = f"resolved ({t['resolved_by']})" if t["resolved"] else "UNRESOLVED"
                print(f"  {t['key']:14s} {t['outcome']:16s} {st}: {t['detail']}")
            w = rb.get("window") or {}
            if rb["outcome"] == "rebaseline":
                print(
                    f"  new window {w['window'][0]}..{w['window'][1]} ({w['model_kind']}, "
                    f"{w['missing_frac']:.0%} missing, coverage {w['coverage_tier']})"
                    + (f", {w['n_bills']} bills" if w.get("n_bills") else "")  # 0.95 (#74)
                )
            elif rb["outcome"] == "declined":
                print(f"  declined: {rb['declined_reason']}")
            for spec in rb.get("nra_specs") or ():
                print(f"  NRA template: {json.dumps(spec)}")
        mp = m.get("method_proposal")
        if mp and "error" not in mp:
            print(
                f"  SEP method proposal: {mp['proposed'] or 'declined'} "
                f"({len(mp['sensitivity'])} valid method(s))"
            )
        elif mp:
            print(f"  SEP method proposal: {mp['error']}")
    print("\nnothing written: `camber mv rebaseline` / `camber mv adjust` apply a decision")
    if args.json:
        json.dump(doc, open(args.json, "w", encoding="utf-8"), indent=2, default=str)
        print(f"wrote {args.json}")
    return 0


def _cmd_mv_report(args) -> int:
    from .config import _record_outputs
    from .mvrun import chained_report
    from .report.mv import mv_report_html

    cfg, base = _mv_cfg(args)
    ctx = _drift_ctx(cfg, base)
    rep = chained_report(cfg, base_dir=base, as_of=args.as_of, equips=args.equip)
    if _mv_suspended(rep["skipped_state"] or "", ctx):
        return 0
    html = mv_report_html(rep, charts=not args.no_charts)
    open(args.out, "w", encoding="utf-8").write(html)
    outs = {args.out: "report"}
    if args.json:
        json.dump(
            {**rep, "meters": [m.as_dict() for m in rep["meters"]]},
            open(args.json, "w", encoding="utf-8"),
            indent=2,
            default=str,
        )
        outs[args.json] = "report"
    _record_outputs(ctx, outs)
    for m in rep["meters"]:
        ch = m.chain
        what = (
            "no reported segment"
            if ch is None
            else (
                f"{ch.method} savings {ch.savings * (m.units or {}).get('factor', 1.0):,.0f}"
                + (f" {m.units['energy_unit']}" if m.units else "")
                if ch.savings is not None
                else f"{ch.method} declined"
            )
        )
        print(f"{m.equip}/{m.kind}: {len(m.versions)} version(s); {what}")
        for c in m.caveats:
            print(f"  caveat: {c}")
    print(f"wrote {args.out}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="camber", description="CAMBER — BAS trend analysis (FDD / M&V / RCx)"
    )
    from . import __version__

    ap.add_argument("--version", action="version", version=f"camber {__version__}")  # #322
    sub = ap.add_subparsers(dest="cmd", required=True)

    pr = sub.add_parser("run", help="run a config and print/write findings")
    pr.add_argument("config", help="a .json config, or .yaml / .yml (the [yaml] extra)")
    pr.add_argument("--out", help="output dir for findings.json")
    pr.add_argument(
        "--no-persist",
        dest="no_persist",
        action="store_true",
        help="record no fault history, report file or workspace manifest entry (--out is still "
        "written)",
    )
    pr.set_defaults(func=_cmd_run)

    prep = sub.add_parser("report", help="run a config and write an HTML report")
    prep.add_argument("config")
    prep.add_argument(
        "--out",
        required=True,
        help="output .html path; rcx: a .pdf path writes PDF (the [pdf] extra, WeasyPrint)",
    )
    prep.add_argument(
        "--layout",
        help="audit (default), rcx (printable RCx layout), or a camber.reports plugin name; "
        "defaults to the config's report.layout",
    )
    prep.add_argument(
        "--week",
        help="rcx: representative week -- auto|evidence|oat-range|typical|YYYY-MM-DD",
    )
    prep.add_argument("--notes", help="rcx: engineer-notes JSON (slot -> note)")
    prep.add_argument(
        "--notes-template", dest="notes_template", help="rcx: write an empty notes file here"
    )
    prep.add_argument("--paper", choices=("letter", "a4"), help="rcx: printed page size")
    prep.add_argument(
        "--no-persist",
        dest="no_persist",
        action="store_true",
        help="record no fault history or workspace manifest entry (--out is still written)",
    )
    prep.add_argument(
        "--lifecycle",
        action="store_true",
        help="rcx: also show the fault store's notes on each issue page",
    )
    prep.add_argument(
        "--prose",
        help="rcx: pre-generated prose JSON (slot -> text), shown only when every sentence "
        "cites the fact index",
    )
    prep.add_argument(
        "--prose-prompts",
        dest="prose_prompts",
        help="rcx: write each prose slot's prompt (with its facts) here, for offline generation",
    )
    prep.add_argument(
        "--llm-cmd",
        dest="llm_cmd",
        help="rcx: shell command (prompt on stdin -> completion on stdout) that writes the "
        "prose slots --prose does not cover",
    )
    prep.set_defaults(func=_cmd_report)

    pe = sub.add_parser("explain", help="grounded plain-language explanation of the findings")
    pe.add_argument("config")
    pe.add_argument(
        "--llm-cmd", dest="llm_cmd", help="shell command: prompt on stdin -> completion on stdout"
    )
    pe.add_argument("--no-strict", action="store_true", help="do not repair ungrounded LLM text")
    pe.set_defaults(func=_cmd_explain)

    pa = sub.add_parser("ask", help="grounded natural-language Q&A over the run")
    pa.add_argument("question")
    pa.add_argument("--config", required=True)
    pa.add_argument(
        "--llm-cmd", dest="llm_cmd", help="shell command: prompt on stdin -> completion on stdout"
    )
    pa.add_argument("--no-strict", action="store_true")
    pa.set_defaults(func=_cmd_ask)

    pf = sub.add_parser("fleet", help="portfolio rollup across configs + optional triage")
    pf.add_argument(
        "glob", help="glob of config .json (or .yaml) files, e.g. 'sites/*/config.json'"
    )
    pf.add_argument("--ask", help="a portfolio question to answer (grounded)")
    pf.add_argument("--out", help="output fleet .html path")
    pf.add_argument("--llm-cmd", dest="llm_cmd")
    pf.add_argument("--no-strict", action="store_true")
    pf.set_defaults(func=_cmd_fleet)

    pc = sub.add_parser("charts", help="legacy AHU heating-vs-cooling charts")
    src = pc.add_mutually_exclusive_group(required=True)
    src.add_argument("--csv", help="trend-log CSV path")
    src.add_argument("--demo", choices=["none", "reheat"], help="use built-in synthetic data")
    pc.add_argument("--ahu", type=int, default=None, help="AHU id (default: all found)")
    pc.add_argument("--timestamp-col", dest="timestamp_col", default=None)
    pc.add_argument("--resample", default=None, help='e.g. "15min", "1h"')
    pc.add_argument("--occupied-only", dest="occupied_only", action="store_true")
    pc.add_argument(
        "--threshold",
        type=float,
        default=5.0,
        help="deadband %% above which a valve counts as open",
    )
    pc.add_argument("--out", default="out", help="output directory for PNGs/JSON")
    pc.set_defaults(func=_cmd_charts)

    pv = sub.add_parser(
        "validate", help="unified validation & credibility dossier (text, HTML, JSON)"
    )
    pv.add_argument("--html", help="write the self-contained HTML dossier to this path")
    pv.add_argument("--json", help="write the machine-readable dossier JSON to this path")
    pv.add_argument(
        "--full", action="store_true", help="include per-detector / per-family breakdown metrics"
    )
    pv.set_defaults(func=_cmd_validate)

    psv = sub.add_parser("serve", help="serve the read-only API + live web dashboard (/ui)")
    psv.add_argument("store", help="path to the ParquetStore directory")
    psv.add_argument(
        "--host", default="127.0.0.1", help="bind host (default 127.0.0.1 / localhost)"
    )
    psv.add_argument(
        "--port", type=_port, default=8080, help="bind port, 0-65535 (default 8080; 0: any free)"
    )
    psv.add_argument(
        "--allow-host",
        action="append",
        metavar="NAME",
        help="also answer requests whose Host is NAME or NAME:PORT (repeatable; a proxy or DNS "
        "name). Default: the loopback names and the bound host; env CAMBER_API_ALLOWED_HOSTS "
        "(comma-separated) when not given. Binding 0.0.0.0 / :: needs one. '*' allows any Host "
        "and turns the DNS-rebinding check off (unsafe)",
    )
    psv.add_argument(
        "--auth",
        choices=["none", "token"],
        default=None,
        help="'token': require this run's access token on every route (the launch URL printed "
        "at startup sets a session cookie; scripts send Authorization: Bearer); env "
        "CAMBER_API_TOKEN fixes the token. 'none': no authentication. Not given (0.107): "
        "token on loopback (the default host), none on any other bind (with a warning)",
    )
    psv.set_defaults(func=_cmd_serve)

    # ----- mcp (0.110, #277)
    pmcp = sub.add_parser(
        "mcp",
        help="Model Context Protocol server on stdio for AI clients (read-only; docs/MCP.md)",
        # #315: the usage docs/CLI.md shows (argparse wrote "[--config PATH]" for a repeatable one)
        usage="%(prog)s --store PATH (--allow FACILITY [--allow FACILITY ...] | "
        "--allow-all-active)\n"
        "       [--config PATH ...] [--min-trust 0.5] [--max-concurrent 2] [--max-queued 8]",
    )
    _one_line_errors(pmcp)
    pmcp.add_argument(
        "--store",
        required=True,
        help="the ParquetStore directory the tools read (or a portfolio workspace: its store)",
    )
    allow = pmcp.add_mutually_exclusive_group(required=True)
    allow.add_argument(
        "--allow",
        action="append",
        metavar="FACILITY",
        help="a facility id the tools may read (repeatable); every other facility is refused",
    )
    allow.add_argument(
        "--allow-all-active",
        action="store_true",
        help="allow the store's active facilities, as they are at startup",
    )
    pmcp.add_argument(
        "--config",
        action="append",
        metavar="PATH",
        help="run/report config (JSON or YAML) for one facility; repeat it for more (one per "
        "facility). Checked at startup: a config camber run refuses is refused here",
    )
    # #304: "-inf" / "-1e3" are values, not options, so they reach the range check
    pmcp._negative_number_matcher = re.compile(r"^-(?:\d|\.\d|inf|nan)", re.IGNORECASE)
    pmcp.add_argument(
        "--min-trust",
        type=_unit_interval,
        default=0.5,
        help="minimum data-trust score, 0-1, the tools apply to the data they read (default 0.5)",
    )
    pmcp.add_argument(
        "--max-concurrent",
        type=_whole_number(1, 64),
        default=2,
        metavar="N",
        help="tool calls run at once, each in its own worker process, 1-64 (default 2)",
    )
    pmcp.add_argument(
        "--max-queued",
        type=_whole_number(0, 1024),
        default=8,
        metavar="N",
        help="tool calls that may wait for a free worker, 0-1024; beyond that a call is "
        "refused as busy (default 8)",
    )
    pmcp.set_defaults(func=_cmd_mcp, _parser_error=pmcp.error)

    # ----- a2a (0.113, #280)
    pa2a = sub.add_parser(
        "a2a",
        help="Agent2Agent (A2A 1.0) server over HTTP for other agents (read-only; docs/A2A.md)",
        usage="%(prog)s --store PATH (--allow FACILITY [--allow FACILITY ...] | "
        "--allow-all-active)\n"
        "       [--config PATH ...] [--min-trust 0.5] [--host 127.0.0.1] [--port 8770]\n"
        "       [--allow-host NAME ...] [--max-concurrent 2] [--max-queued 8] [--peers FILE]",
    )
    _one_line_errors(pa2a)
    pa2a.add_argument(
        "--store",
        required=True,
        help="the ParquetStore directory the skills read (or a portfolio workspace: its store)",
    )
    a2a_allow = pa2a.add_mutually_exclusive_group(required=True)
    a2a_allow.add_argument(
        "--allow",
        action="append",
        metavar="FACILITY",
        help="a facility id the skills may read (repeatable); every other facility is refused",
    )
    a2a_allow.add_argument(
        "--allow-all-active",
        action="store_true",
        help="allow the store's active facilities, as they are at startup",
    )
    pa2a.add_argument(
        "--config",
        action="append",
        metavar="PATH",
        help="run/report config (JSON or YAML) for one facility; repeat it for more (one per "
        "facility). Checked at startup: a config camber run refuses is refused here",
    )
    pa2a._negative_number_matcher = re.compile(r"^-(?:\d|\.\d|inf|nan)", re.IGNORECASE)
    pa2a.add_argument(
        "--min-trust",
        type=_unit_interval,
        default=0.5,
        help="minimum data-trust score, 0-1, the skills apply to the data they read (default 0.5)",
    )
    pa2a.add_argument(
        "--host",
        default="127.0.0.1",
        help="bind address (default 127.0.0.1; any other bind needs the token for the agent "
        "card too)",
    )
    pa2a.add_argument(
        "--port", type=_port, default=8770, help="bind port, 0-65535 (default 8770; 0: any free)"
    )
    pa2a.add_argument(
        "--allow-host",
        action="append",
        metavar="NAME",
        help="also answer requests whose Host is NAME or NAME:PORT (repeatable; a proxy or DNS "
        "name). Binding 0.0.0.0 / :: needs one",
    )
    pa2a.add_argument(
        "--max-concurrent",
        type=_whole_number(1, 64),
        default=2,
        metavar="N",
        help="tasks run at once, each in its own worker process, 1-64 (default 2)",
    )
    pa2a.add_argument(
        "--max-queued",
        type=_whole_number(0, 1024),
        default=8,
        metavar="N",
        help="tasks that may wait for a free worker, 0-1024; beyond that a task is rejected as "
        "busy (default 8)",
    )
    pa2a.add_argument(
        "--peers",
        metavar="FILE",
        help="JSON file of peers, each with its own bearer token (token_sha256 or token_env) "
        "and facilities within --allow; replaces the one token (docs/A2A.md)",
    )
    pa2a.set_defaults(func=_cmd_a2a, _parser_error=pa2a.error)

    pb = sub.add_parser(
        "bacnet-discover",
        help="discover a BACnet network (read-only) and bootstrap a role mapping",
    )
    pb.add_argument(
        "--config", help="YAML/JSON BacnetClientConfig file (see docs/INGEST-PROTOCOLS.md)"
    )
    pb.add_argument(
        "--local-address",
        dest="local_address",
        help="interface/IP[:port] to bind on a multi-homed host",
    )
    pb.add_argument("--instance", type=int, help="this host's BACnet device instance")
    pb.add_argument("--timeout", type=float, help="per-request timeout (s)")
    pb.add_argument("--range-low", dest="range_low", type=int, help="Who-Is low device instance")
    pb.add_argument("--range-high", dest="range_high", type=int, help="Who-Is high device instance")
    pb.add_argument(
        "--device",
        dest="device",
        action="append",
        help="known device address (repeatable) — unicast discovery, skips broadcast Who-Is",
    )
    pb.add_argument("--out", help="write the discovered inventory + roles as JSON to this path")
    pb.set_defaults(func=_cmd_bacnet_discover)

    pdr = sub.add_parser(
        "drift", help="baseline-vs-current drift across a detector family (see docs/*-DRIFT.md)"
    )
    drsub = pdr.add_subparsers(dest="drift_cmd", required=True)

    dr = drsub.add_parser("run", help="score the current window against the frozen baselines")
    dr.add_argument("config", help="analysis config JSON with a 'drift' section")
    dr.add_argument("--out", help="output dir for drift.json + findings.json")
    dr.add_argument("--run-id", default="", help="stamp this run id on the results")
    dr.set_defaults(func=_cmd_drift_run)

    drp = drsub.add_parser("report", help="write the drift verdicts as a standalone HTML page")
    drp.add_argument("config")
    drp.add_argument("--out", required=True, help="HTML file to write")
    drp.add_argument("--run-id", default="")
    drp.add_argument(
        "--charts",
        action="store_true",
        help="embed each finding's evidence chart (the period on its frozen baseline's band)",
    )
    drp.set_defaults(func=_cmd_drift_report)

    drf = drsub.add_parser(
        "freeze",
        help="create the missing baselines (the ONLY create path; never overwrites one)",
    )
    drf.add_argument("config")
    drf.add_argument("--run-id", default="", help="stamp this run id as the baselines' frozen_at")
    drf.add_argument(
        "--dry-run", action="store_true", help="report what would be frozen without writing"
    )
    drf.add_argument("--reason", help="why (audited; required inside a portfolio workspace)")
    drf.set_defaults(func=_cmd_drift_freeze)

    drl = drsub.add_parser("list", help="show the frozen baselines and their provenance")
    drl.add_argument("config")
    drl.add_argument("--equip", action="append", help="filter to this equipment (repeatable)")
    drl.add_argument("--kind", action="append", help="filter to this model kind (repeatable)")
    drl.add_argument("--json", help="also write the records as JSON to this path")
    drl.set_defaults(func=_cmd_drift_list)

    dra = drsub.add_parser(
        "accept",
        help="move a frozen baseline to a new normal (attributed; --by and --reason required)",
    )
    dra.add_argument("config")
    dra.add_argument(
        "--equip", action="append", required=True, help="equipment to move (repeatable; required)"
    )
    dra.add_argument("--kind", action="append", help="narrow to this model kind (repeatable)")
    dra.add_argument("--by", required=True, help="who is accepting the new normal")
    dra.add_argument(
        "--reason", required=True, help="why the baseline moved (e.g. 'belt replaced')"
    )
    dra.add_argument(
        "--period",
        nargs=2,
        metavar=("START", "END"),
        help="window to re-fit over (default: the config's drift.current — what it is doing now)",
    )
    dra.add_argument("--run-id", default="", help="stamp as frozen_at (default: now, UTC)")
    dra.add_argument("--dry-run", action="store_true", help="show what would move without writing")
    dra.set_defaults(func=_cmd_drift_accept)

    pmv = sub.add_parser(
        "mv", help="versioned M&V baselines: run, freeze, list, propose, rebaseline, adjust, report"
    )
    mvsub = pmv.add_subparsers(dest="mv_cmd", required=True)

    def _mvc(p, *, equip=True):
        p.add_argument("config", help="analysis config JSON with an 'mv' section")
        p.add_argument(
            "--store",
            help="M&V baseline store (default: state/<facility_id>/mv_baselines.json in the "
            "workspace, else the config's mv_store)",
        )
        if equip:
            p.add_argument("--equip", action="append", help="only this meter (repeatable)")

    def _mvw(p):
        p.add_argument("--reason", required=True, help="why (recorded and audited)")
        p.add_argument("--apply", action="store_true", help="write the change (default: a dry run)")
        p.add_argument("--run-id", default="", help="stamp as frozen_at (default: now, UTC)")

    mr = mvsub.add_parser("run", help="measure each meter against its frozen version (read-only)")
    _mvc(mr, equip=False)
    mr.add_argument("--out", help="output dir for mv_findings.json")
    mr.set_defaults(func=_cmd_mv_run)

    mf = mvsub.add_parser(
        "freeze", help="freeze version 1 of each meter's baseline (never overwrites one)"
    )
    _mvc(mf)
    _mvw(mf)
    mf.add_argument("--by", help="who accepts the baseline (default: the OS user)")
    mf.add_argument(
        "--allow-short",
        action="store_true",
        help="accept a window shorter than 12 months or >10%% missing (recorded as a caveat)",
    )
    mf.set_defaults(func=_cmd_mv_freeze)

    ml = mvsub.add_parser("list", help="every baseline version with its provenance")
    _mvc(ml)
    ml.add_argument("--json", help="also write the versions as JSON to this path")
    ml.set_defaults(func=_cmd_mv_list)

    mp = mvsub.add_parser(
        "propose", help="triggers T1-T6, the rebaseline proposal and the SEP method proposal"
    )
    _mvc(mp)
    mp.add_argument("--as-of", help="assess with the data up to this date")
    mp.add_argument("--json", help="write the proposal as JSON (usable by rebaseline)")
    mp.set_defaults(func=_cmd_mv_propose)

    mb = mvsub.add_parser(
        "rebaseline", help="supersede a meter's baseline (attributed; dry run unless --apply)"
    )
    _mvc(mb, equip=False)
    _mvw(mb)
    mb.add_argument("--equip", required=True, help="the meter to rebaseline")
    mb.add_argument("--by", required=True, help="who accepts the new baseline")
    mb.add_argument(
        "--period", nargs=2, metavar=("START", "END"), help="new window (default: the proposal's)"
    )
    mb.add_argument("--trigger", action="append", help="trigger id or key it answers (repeatable)")
    mb.add_argument("--from-proposal", help="a `mv propose --json` file: freeze its model exactly")
    mb.add_argument("--as-of", help="assess with the data up to this date")
    mb.set_defaults(func=_cmd_mv_rebaseline)

    ma = mvsub.add_parser(
        "adjust", help="record accepted NRA / static-factor entries on the live version"
    )
    _mvc(ma, equip=False)
    _mvw(ma)
    ma.add_argument("--equip", required=True, help="the meter to adjust")
    ma.add_argument(
        "--spec", required=True, help="JSON list of ledger entries (mv.adjustments form)"
    )
    ma.add_argument("--by", required=True, help="who records the adjustments")
    ma.add_argument("--as-of", help="reporting days up to this date (indicator estimates)")
    ma.set_defaults(func=_cmd_mv_adjust)

    mrep = mvsub.add_parser("report", help="savings chained across baseline versions (HTML)")
    _mvc(mrep)
    mrep.add_argument("--out", required=True, help="HTML file to write")
    mrep.add_argument("--json", help="also write the chain as JSON")
    mrep.add_argument("--as-of", help="report up to this date")
    mrep.add_argument("--no-charts", action="store_true", help="omit the chained CUSUM chart")
    mrep.set_defaults(func=_cmd_mv_report)

    ped = sub.add_parser(
        "edge", help="one-way edge→cloud BAS forwarder (read-only in, outbound-only out)"
    )
    edsub = ped.add_subparsers(dest="edge_cmd", required=True)
    er = edsub.add_parser("run", help="run the forwarder daemon (poll → spool → push, on a loop)")
    er.add_argument("config", help="edge config JSON (no secrets; see docs/EDGE-DEPLOY.md)")
    er.set_defaults(func=_cmd_edge_run)
    es = edsub.add_parser(
        "send-once", help="one poll+push (for cron / Windows Task Scheduler — the IT-friendly path)"
    )
    es.add_argument("config")
    es.set_defaults(func=_cmd_edge_send_once)
    est = edsub.add_parser(
        "status", help="show the local spool: pending, stuck and dead-lettered batches"
    )
    est.add_argument("config")
    est.add_argument("--json", action="store_true")
    est.add_argument("--limit", type=int, default=20, help="dead batches to list (default 20)")
    est.set_defaults(func=_cmd_edge_status)
    erq = edsub.add_parser(
        "requeue", help="queue dead-lettered batches again once the rejection is fixed"
    )
    erq.add_argument("config")
    erq.add_argument("--key", action="append", help="only this dead batch's key (repeatable)")
    erq.add_argument("--apply", action="store_true", help="queue them (default: a dry run)")
    erq.set_defaults(func=_cmd_edge_requeue)
    esf = edsub.add_parser(
        "selftest", help="dry-run through an in-memory sink (no egress; proves the read-only path)"
    )
    esf.add_argument("config")
    esf.set_defaults(func=_cmd_edge_selftest)
    # ---- 0.95 edge lifecycle (#18 step 5) ----
    ecp = edsub.add_parser(
        "compact", help="rewrite the spool journal to its pending batches (crash-safe)"
    )
    ecp.add_argument("config")
    ecp.add_argument("--dry-run", action="store_true", help="report only; change nothing")
    ecp.add_argument(
        "--lock-timeout", type=float, default=30.0, help="seconds to wait for a busy spool"
    )
    ecp.add_argument("--json", action="store_true")
    ecp.set_defaults(func=_cmd_edge_compact)
    erc = edsub.add_parser(
        "reconcile",
        help="central: check landed objects against the facility registry (read-only)",
    )
    _edge_ws(erc)
    esrc = erc.add_mutually_exclusive_group()
    esrc.add_argument("--landing", help="a local landing directory (default: the workspace store)")
    esrc.add_argument(
        "--keys", help="a cloud key listing (s3api / gcloud / az JSON, or one key per line)"
    )
    erc.add_argument("--prefix", help="the sink's key prefix to strip from listed keys")
    erc.add_argument("--limit", type=int, default=50, help="rows to print (default 50)")
    erc.add_argument(
        "--apply", action="store_true", help="quarantine the flagged objects (needs --reason)"
    )
    erc.add_argument(
        "--yes",
        action="store_true",
        help="with --apply: also remove row-duplicate parts, keeping the oldest copy",
    )
    erc.add_argument("--reason", help="why (audited; required with --apply)")
    erc.add_argument("--json", action="store_true")
    erc.set_defaults(func=_cmd_edge_reconcile)
    eld = edsub.add_parser(
        "land", help="central: route a landing inbox into the store or quarantine (dry run)"
    )
    _edge_ws(eld)
    eld.add_argument("inbox", help="the landing directory edge uploads arrive in")
    eld.add_argument("--apply", action="store_true", help="move the objects (needs --reason)")
    eld.add_argument("--reason", help="why (audited; required with --apply)")
    eld.add_argument("--limit", type=int, default=50, help="rows to print (default 50)")
    eld.add_argument("--json", action="store_true")
    eld.set_defaults(func=_cmd_edge_land)
    eqr = edsub.add_parser(
        "quarantine", help="central: list, release or discard quarantined uploads"
    )
    eqsub = eqr.add_subparsers(dest="q_cmd", required=True)
    eql = eqsub.add_parser("list", help="quarantined objects with their reason and status")
    _edge_ws(eql)
    eql.add_argument("--facility", help="only this facility_id")
    eql.add_argument("--json", action="store_true")
    eql.set_defaults(func=_cmd_edge_quarantine)
    for verb, text in (
        ("release", "move quarantined objects into the store (the facility must accept data)"),
        ("discard", "delete quarantined objects (destructive: --apply and --yes/--confirm ID)"),
    ):
        eqv = eqsub.add_parser(verb, help=text)
        _edge_ws(eqv)
        eqv.add_argument("--facility", help="every quarantined object of this facility_id")
        eqv.add_argument("--key", action="append", help="one quarantined key (repeatable)")
        eqv.add_argument("--apply", action="store_true", help="act (default: a dry run)")
        eqv.add_argument("--reason", help="why (audited; required with --apply)")
        if verb == "discard":
            eqv.add_argument("--yes", action="store_true", help="confirm the deletion")
            eqv.add_argument("--confirm", metavar="FACILITY_ID", help="confirm by typing the id")
        eqv.add_argument("--json", action="store_true")
        eqv.set_defaults(func=_cmd_edge_quarantine, yes=False, confirm=None)
    edc = edsub.add_parser(
        "decommission",
        help="flush the spool, wait for acks, retire the device (dry run unless --apply)",
    )
    edc.add_argument("config")
    edc.add_argument("--device", help="device id (default: config device_id, else the node name)")
    _edge_ws(edc)
    edc.add_argument(
        "--wait", type=float, default=60.0, help="seconds to keep flushing for acks (default 60)"
    )
    edc.add_argument("--apply", action="store_true", help="act (default: a dry run)")
    edc.add_argument("--yes", action="store_true", help="confirm the retirement")
    edc.add_argument("--confirm", metavar="FACILITY_ID", help="confirm by typing the facility id")
    edc.add_argument(
        "--force",
        action="store_true",
        help="retire even with unacknowledged batches (kept on disk; refused under a legal hold)",
    )
    edc.add_argument("--reason", help="why (audited; required with --apply or --force)")
    edc.add_argument("--json", action="store_true")
    edc.set_defaults(func=_cmd_edge_decommission)
    err = edsub.add_parser(
        "record-retirement", help="central: record a device's retirement receipt (retired.json)"
    )
    _edge_ws(err)
    err.add_argument("receipt", help="the retired.json a decommissioned device wrote")
    err.add_argument("--reason", required=True, help="why (audited)")
    err.set_defaults(func=_cmd_edge_record_retirement)
    ebr = edsub.add_parser(
        "bucket-rules",
        help="emit S3 / GCS / Azure lifecycle JSON from the retention policy (text only)",
    )
    ebr.add_argument("--provider", required=True, choices=["s3", "gcs", "azure"])
    _edge_ws(ebr)
    ebr.add_argument("--policy", help="a policy JSON file instead of the workspace's policy")
    ebr.add_argument(
        "--facility", action="append", help="emit per-facility rules for this id (repeatable)"
    )
    ebr.add_argument("--prefix", help="the landing's key prefix in the bucket")
    ebr.add_argument(
        "--layout",
        choices=["store", "workspace"],
        default="store",
        help="what --prefix is the root of: the store (as the forwarder lands it; default) or a "
        "mirror of the whole workspace",
    )
    ebr.add_argument("--container", help="Azure container name (required for azure)")
    ebr.add_argument("--out", help="write the rules JSON to this file")
    ebr.add_argument("--json", action="store_true", help="print only the rules JSON")
    ebr.set_defaults(func=_cmd_edge_bucket_rules)

    pwx = sub.add_parser(
        "weather", help="weather privacy: what was sent to weather and price services"
    )
    wxsub = pwx.add_subparsers(dest="weather_cmd", required=True)
    wxa = wxsub.add_parser(
        "audit", help="the log of outbound weather / price requests (URL, cache hit, purpose)"
    )
    wxa.add_argument(
        "--workspace",
        help="portfolio workspace root (default: $CAMBER_PORTFOLIO, else the current dir)",
    )
    wxa.add_argument("--facility", help="only this facility_id (its state/<id>/ log)")
    wxa.add_argument("--since", help="only records at or after this date (YYYY-MM-DD)")
    wxa.add_argument("--cache-dir", help="read the log next to this weather cache")
    wxa.add_argument("--file", help="read this audit file")
    wxa.add_argument("--json", action="store_true")
    wxa.set_defaults(func=_cmd_weather_audit)

    pds = sub.add_parser(
        "datasets", help="open dataset catalog: fetch, verify, ingest and score (docs/DATASETS.md)"
    )
    dssub = pds.add_subparsers(dest="datasets_cmd", required=True)

    dsl = dssub.add_parser("list", help="list catalog datasets")
    dsl.add_argument("--licence", choices=["commercial", "all"], default="all")
    dsl.add_argument("--kind", choices=["simulated", "real", "lab", "synthetic"])
    dsl.add_argument("--labeled", action="store_true", help="only datasets with fault labels")
    dsl.add_argument("--json", action="store_true")
    dsl.set_defaults(func=_cmd_datasets_list)

    dsi = dssub.add_parser("info", help="details, licence and citation of one dataset")
    dsi.add_argument("id")
    dsi.add_argument("--json", action="store_true")
    dsi.set_defaults(func=_cmd_datasets_info)

    def _targets(p, *, fetching: bool):
        p.add_argument("ids", nargs="*", help="dataset id(s)")
        p.add_argument(
            "--all",
            action="store_true",
            help="every open-tier dataset (add --licence all for research-only ones too)"
            if fetching
            else "every dataset that has been fetched",
        )
        p.add_argument("--subset", help="subset name (default: 'default'; 'full' for everything)")
        p.add_argument("--dir", help="cache directory (default: $CAMBER_DATA_DIR or ~/.cache)")
        p.add_argument("--quiet", action="store_true", help="no progress output")

    dsf = dssub.add_parser("fetch", help="download + verify (size, sha256) from the publisher")
    _targets(dsf, fetching=True)
    dsf.add_argument("--licence", choices=["commercial", "all"], default="commercial")
    dsf.add_argument(
        "--accept-noncommercial",
        dest="accept_noncommercial",
        action="store_true",
        help="acknowledge a research-only (NC/ND) licence; recorded in acknowledgements.json",
    )
    _add_lock_timeout(dsf, "the dataset-cache lock")
    dsf.set_defaults(func=_cmd_datasets_fetch)

    dsg = dssub.add_parser("ingest", help="normalize fetched data into a Parquet store")
    _targets(dsg, fetching=False)
    dsg.add_argument("--store", required=True, help="ParquetStore directory")
    dsg.add_argument("--force", action="store_true", help="re-ingest even if unchanged")
    dsg.add_argument(
        "--from-dir",
        dest="from_dir",
        metavar="DIR",
        help="take the files from DIR instead of a fetch (manual-download entries); pinned "
        "files are verified (size + sha256) before use",
    )
    dsg.add_argument(
        "--accept-noncommercial",
        dest="accept_noncommercial",
        action="store_true",
        help="acknowledge a research-only (NC/ND) licence when no fetch recorded one "
        "(recorded in acknowledgements.json)",
    )
    dsg.add_argument(
        "--no-corrections",
        dest="no_corrections",
        action="store_true",
        help="skip the catalog's fix quirks and ingest the data exactly as published "
        "(`datasets info <id>` lists what each fix corrects); recorded in the provenance",
    )
    dsg.add_argument(
        "--reason", help="why (audited; required when the store belongs to a portfolio workspace)"
    )
    _add_lock_timeout(dsg)
    dsg.set_defaults(func=_cmd_datasets_ingest)

    dss = dssub.add_parser("status", help="what is fetched, its size on disk, what is ingested")
    dss.add_argument("--dir")
    dss.add_argument("--store")
    dss.add_argument("--json", action="store_true")
    dss.set_defaults(func=_cmd_datasets_status)

    dsp = dssub.add_parser(
        "provenance",
        help="which facilities' part files carry their dataset's provenance (licence, "
        "research-only flag) and which lack it",
    )
    dsp.add_argument("--store", required=True, help="ParquetStore directory")
    dsp.add_argument(
        "--missing",
        action="store_true",
        help="only the facilities whose parts lack provenance (re-ingest adds it)",
    )
    dsp.add_argument("--json", action="store_true")
    dsp.set_defaults(func=_cmd_datasets_provenance)

    dsr = dssub.add_parser("remove", help="delete a dataset's downloads (and store facilities)")
    dsr.add_argument("id")
    dsr.add_argument("--dir")
    dsr.add_argument("--store")
    dsr.add_argument(
        "--purge-store", dest="purge_store", action="store_true", help="also drop its facilities"
    )
    dsr.add_argument(
        "--reason",
        help="why (audited; required for --purge-store from a portfolio workspace's store)",
    )
    dsr.add_argument(
        "--yes",
        action="store_true",
        help="confirm --purge-store from a portfolio workspace's store without a prompt",
    )
    dsr.add_argument("--confirm", metavar="ID", help="confirm by typing the dataset id")
    _add_lock_timeout(dsr)
    dsr.set_defaults(func=_cmd_datasets_remove)

    dsc = dssub.add_parser("config", help="write a ready-to-run config for an ingested dataset")
    dsc.add_argument("id")
    dsc.add_argument("--store", required=True)
    dsc.add_argument("--out", help="config file to write (default: print it)")
    dsc.add_argument(
        "--format",
        choices=("json", "yaml"),
        help="json (default) or yaml, whose comments carry the template's notes; "
        "defaults to the --out suffix (.yaml / .yml)",
    )
    dsc.add_argument("--facility", help="facility id (multi-facility datasets such as bdg2)")
    dsc.add_argument(
        "--exercise",
        help="a workbook exercise's tuned template instead of the dataset's (docs/workbook/)",
    )
    dsc.set_defaults(func=_cmd_datasets_config)

    # ---- 0.99 (#22): camber interop openfdd (ingest / inspect / crosswalk / findings)
    from ._cli_openfdd import add_parser as _add_interop_parser

    _add_interop_parser(sub)

    # ---- 0.98 (#90): camber rules params
    prl = sub.add_parser("rules", help="rule reference: tunable parameters (rules params)")
    rlsub = prl.add_subparsers(dest="rules_cmd", required=True)
    rlp = rlsub.add_parser(
        "params",
        help="each rule's tunable parameters: default, basis, calibration, config snippet",
    )
    rlp.add_argument("rule", nargs="?", help="one rule (default: every built-in rule)")
    rlf = rlp.add_mutually_exclusive_group()
    rlf.add_argument(
        "--json", dest="format", action="store_const", const="json", help="machine-readable"
    )
    rlf.add_argument(
        "--yaml",
        dest="format",
        action="store_const",
        const="yaml",
        help="a YAML config snippet with each parameter's basis and calibration as comments",
    )
    rlp.set_defaults(func=_cmd_rules_params, format="text")

    dsk = dssub.add_parser("score", help="score findings against the ingested fault labels")
    dsk.add_argument("id")
    dsk.add_argument("--store", required=True)
    dsk.add_argument(
        "--findings", help="findings.json from `camber run --out` (default: run the template)"
    )
    dsk.add_argument("--facility")
    dsk.add_argument("--json", action="store_true")
    dsk.set_defaults(func=_cmd_datasets_score)

    # ----- lab (0.96, #77)
    plab = sub.add_parser(
        "lab",
        help="local catalog UI: fetch, ingest, trends, reports (127.0.0.1 only; docs/DATASETS.md)",
    )
    plab.add_argument(
        "--workspace",
        help="portfolio workspace root (default: $CAMBER_PORTFOLIO, else the current dir if it "
        "is one); dataset facilities then follow the lifecycle and are audited",
    )
    plab.add_argument("--store", help="plain ParquetStore directory (default: ./lab_store)")
    plab.add_argument(
        "--dir", help="dataset cache directory (default: $CAMBER_DATA_DIR or ~/.cache)"
    )
    plab.add_argument(
        "--port", type=_port, default=8765, help="port on 127.0.0.1, 0-65535 (default 8765)"
    )
    plab.add_argument(
        "--docs",
        help="docs source tree to serve workbook exercise pages from offline (default: docs/ "
        "beside the package in a source checkout; else exercise links go to the docs site)",
    )
    _add_lock_timeout(plab, "a dataset cache or plain-store lock (fetch, ingest, remove jobs)")
    plab.set_defaults(func=_cmd_lab)
    # ----- /lab

    def _ws(p):
        p.add_argument(
            "--workspace",
            help="portfolio workspace root (default: $CAMBER_PORTFOLIO, else the current dir)",
        )

    ppf = sub.add_parser(
        "portfolio",
        help="portfolio workspace: init, adopt, status, audit, migrate (docs/PORTFOLIO.md)",
    )
    pfsub = ppf.add_subparsers(dest="portfolio_cmd", required=True)
    pfi = pfsub.add_parser("init", help="create a workspace (store/, policy, audit log, lock)")
    pfi.add_argument("root")
    pfi.set_defaults(func=_cmd_portfolio_init)
    pfa = pfsub.add_parser("adopt", help="wrap an existing store directory as a workspace")
    pfa.add_argument("store", help="existing ParquetStore directory (nothing is moved)")
    pfa.add_argument("root", nargs="?", help="workspace root (default: the store's parent)")
    pfa.add_argument("--reason", required=True, help="why (audited)")
    pfa.set_defaults(func=_cmd_portfolio_adopt)
    pfs = pfsub.add_parser("status", help="facility counts by state, holds, lock, policy")
    _ws(pfs)
    pfs.add_argument("--json", action="store_true")
    pfs.set_defaults(func=_cmd_portfolio_status)
    pfl = pfsub.add_parser("audit", help="the append-only audit log (who, when, what, why)")
    _ws(pfl)
    pfl.add_argument("--facility", help="only this facility_id")
    pfl.add_argument("--json", action="store_true")
    pfl.set_defaults(func=_cmd_portfolio_audit)
    pfm = pfsub.add_parser(
        "migrate",
        help="re-key site-keyed fault/baseline files to facility_id (dry run unless --apply)",
    )
    _ws(pfm)
    pfm.add_argument("paths", nargs="*", help="legacy fault / baseline store files (JSON)")
    pfm.add_argument(
        "--config",
        action="append",
        default=[],
        help="a config whose drift.store / faults.store / reports belong to its facility "
        "(repeatable)",
    )
    pfm.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="SITE=FACILITY_ID",
        help="map a site label the registry cannot map on its own (repeatable)",
    )
    mode = pfm.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="plan only (the default)")
    mode.add_argument("--apply", action="store_true", help="carry the plan out (needs --reason)")
    pfm.add_argument("--reason", help="why (audited; required with --apply)")
    pfm.add_argument("--json", action="store_true", help="print the plan/result as JSON")
    pfm.set_defaults(func=_cmd_portfolio_migrate)

    pfc = sub.add_parser(
        "facility",
        help="facility lifecycle: add, list, show, rename, activate, suspend, resume, offboard, "
        "restore, archive, purge, export, bundles",
    )
    fcsub = pfc.add_subparsers(dest="facility_cmd", required=True)
    fca = fcsub.add_parser("add", help="register a new facility (provisioning unless --activate)")
    _ws(fca)
    fca.add_argument("name", help="the facility's name (becomes its display name)")
    fca.add_argument("--id", help="facility_id (default: derived from the name)")
    fca.add_argument("--owner", help="owner (free text)")
    fca.add_argument("--tag", action="append", help="portfolio tag (repeatable)")
    fca.add_argument("--activate", action="store_true", help="start active, not provisioning")
    fca.add_argument(
        "--private",
        action="store_true",
        help="mark it private: weather requests default to offline (docs/WEATHER.md)",
    )
    fca.add_argument("--reason", required=True, help="why (audited)")
    fca.set_defaults(func=_cmd_facility_add)
    fcl = fcsub.add_parser("list", help="facilities with their lifecycle state")
    _ws(fcl)
    fcl.add_argument("--state", help="only facilities in this state")
    fcl.add_argument("--json", action="store_true")
    fcl.set_defaults(func=_cmd_facility_list)
    fcs = fcsub.add_parser("show", help="one facility: record, retention, audit trail")
    _ws(fcs)
    fcs.add_argument("id")
    fcs.add_argument("--json", action="store_true")
    fcs.set_defaults(func=_cmd_facility_show)
    fcr = fcsub.add_parser("rename", help="change a facility's display name (the id never changes)")
    _ws(fcr)
    fcr.add_argument("id")
    fcr.add_argument("display_name")
    fcr.add_argument("--reason", required=True, help="why (audited)")
    fcr.set_defaults(func=_cmd_facility_rename)
    fcp = fcsub.add_parser(
        "private", help="mark a facility private (weather requests default to offline)"
    )
    _ws(fcp)
    fcp.add_argument("id")
    fcp.add_argument("--off", action="store_true", help="clear the flag")
    fcp.add_argument("--reason", required=True, help="why (audited)")
    fcp.set_defaults(func=_cmd_facility_private)
    for verb, text in (
        ("activate", "provisioning -> active"),
        ("suspend", "active -> suspended (analyses skip it)"),
        ("resume", "suspended -> active"),
    ):
        fct = fcsub.add_parser(verb, help=text)
        _ws(fct)
        fct.add_argument("id")
        fct.add_argument("--reason", required=True, help="why (audited)")
        fct.set_defaults(func=_cmd_facility_transition)
    for verb, text in (
        ("offboard", "export a bundle, then start the reversible 30-day grace period"),
        ("restore", "offboarding/archived -> active (from the verified bundle when archived)"),
        ("archive", "after the grace period: delete hot data, keep the verified bundle"),
        ("purge", "archived -> purged: delete everything but the tombstone and audit record"),
    ):
        fct = fcsub.add_parser(verb, help=f"{text} (dry run unless --apply)")
        _ws(fct)
        fct.add_argument("id")
        mode = fct.add_mutually_exclusive_group()
        mode.add_argument("--dry-run", action="store_true", help="show the plan only (default)")
        mode.add_argument("--apply", action="store_true", help="carry it out (needs --reason)")
        fct.add_argument("--reason", help="why (audited; required with --apply)")
        if verb != "purge":
            fct.add_argument("--yes", action="store_true", help="confirm --apply without a prompt")
        fct.add_argument(
            "--confirm", metavar="ID", help="confirm --apply by typing the facility id"
        )
        if verb == "archive":
            fct.add_argument(
                "--skip-grace",
                dest="skip_grace",
                action="store_true",
                help="archive before the grace period ends (audited)",
            )
        if verb == "restore":
            fct.add_argument("--bundle", help="restore this bundle id (default: the archived one)")
        fct.add_argument("--json", action="store_true")
        fct.set_defaults(func=_cmd_facility_cascade)
    prt = sub.add_parser(
        "retention",
        help="retention policy: show, set, override, hold, release, apply (docs/PORTFOLIO.md)",
    )
    rtsub = prt.add_subparsers(dest="retention_cmd", required=True)
    rts = rtsub.add_parser("show", help="defaults, overrides, holds (--json: the policy document)")
    _ws(rts)
    rts.add_argument("--facility", help="the effective policy of one facility")
    rts.add_argument("--json", action="store_true")
    rts.set_defaults(func=_cmd_retention_show)
    rtt = rtsub.add_parser("set", help="change a portfolio default: CLASS KEY=VALUE ...")
    _ws(rtt)
    rtt.add_argument("data_class", metavar="CLASS")
    rtt.add_argument("rule", nargs="+", metavar="KEY=VALUE")
    rtt.add_argument("--reason", required=True, help="why (audited)")
    rtt.set_defaults(func=_cmd_retention_set)
    rto = rtsub.add_parser("override", help="one facility's rule: ID CLASS KEY=VALUE ... | --clear")
    _ws(rto)
    rto.add_argument("id")
    rto.add_argument("data_class", metavar="CLASS")
    rto.add_argument("rule", nargs="*", metavar="KEY=VALUE")
    rto.add_argument("--clear", action="store_true", help="remove the override")
    rto.add_argument("--reason", required=True, help="why (audited)")
    rto.set_defaults(func=_cmd_retention_override)
    for verb, text in (
        ("hold", "place a legal hold: nothing of the facility is deleted"),
        ("release", "release a legal hold"),
    ):
        rth = rtsub.add_parser(verb, help=text)
        _ws(rth)
        rth.add_argument("id")
        rth.add_argument("--reason", required=True, help="why (audited)")
        rth.set_defaults(func=_cmd_retention_hold)
    rta = rtsub.add_parser(
        "apply", help="roll up, verify, then prune by the policy (dry run unless --apply)"
    )
    _ws(rta)
    mode = rta.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="show the plan only (default)")
    mode.add_argument("--apply", action="store_true", help="carry it out (needs --reason)")
    rta.add_argument("--reason", help="why (audited; required with --apply)")
    rta.add_argument("--yes", action="store_true", help="confirm --apply without a prompt (cron)")
    rta.add_argument(
        "--confirm", metavar="WORD", help="confirm --apply by typing 'apply' (or the --facility id)"
    )
    rta.add_argument("--facility", help="only this facility_id")
    rta.add_argument("--now", help="evaluate the policy as of this date (default: now)")
    rta.add_argument(
        "--lock-timeout",
        "--wait",
        dest="wait",
        type=_lock_seconds,
        default=0.0,
        metavar="SECONDS",
        help="seconds to wait for the workspace lock (default 0; exit 75 if still held); "
        "--wait is the older name",
    )
    rta.add_argument("--json", action="store_true")
    rta.set_defaults(func=_cmd_retention_apply)

    pst = sub.add_parser("store", help="store maintenance: migrate-partitions, verify, normalize")
    stsub = pst.add_subparsers(dest="store_cmd", required=True)
    stm = stsub.add_parser(
        "migrate-partitions",
        help="convert year-only partitions to year=/month= (dry run unless --apply)",
    )
    stm.add_argument("store", help="ParquetStore directory (e.g. <workspace>/store)")
    smode = stm.add_mutually_exclusive_group()
    smode.add_argument("--dry-run", action="store_true", help="list what would change (default)")
    smode.add_argument("--apply", action="store_true", help="rewrite the partitions")
    stm.add_argument("--yes", action="store_true", help="confirm --apply")
    stm.add_argument("--reason", help="why (audited; required with --apply inside a workspace)")
    stm.add_argument("--json", action="store_true")
    _add_lock_timeout(stm, "the store lock (--apply)")
    stm.set_defaults(func=_cmd_store_migrate_partitions)
    stv = stsub.add_parser(
        "verify",
        help="report which part files are in the canonical layout (read-only, no lock)",
    )
    stv.add_argument(
        "store", help="ParquetStore directory (a workspace store includes its rollups)"
    )
    stv.add_argument("--facility", help="only this facility")
    stv.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 on a non-canonical part, ingest leftovers or a registered facility with no "
        "parts, not only on an unreadable part or stranded data",
    )
    stv.add_argument(
        "--limit",
        type=_nonneg_int,
        default=20,
        help="non-canonical parts to list (default 20; 0 lists none)",
    )
    stv.add_argument("--json", action="store_true")
    stv.set_defaults(func=_cmd_store_verify)
    stn = stsub.add_parser(
        "normalize",
        help="rewrite non-canonical part files in the canonical layout (dry run unless --apply)",
    )
    stn.add_argument(
        "store", help="ParquetStore directory (a workspace store includes its rollups)"
    )
    stn.add_argument("--facility", help="only this facility")
    nmode = stn.add_mutually_exclusive_group()
    nmode.add_argument("--dry-run", action="store_true", help="list what would change (default)")
    nmode.add_argument("--apply", action="store_true", help="rewrite the parts")
    stn.add_argument("--yes", action="store_true", help="confirm --apply")
    stn.add_argument("--reason", help="why (audited; required with --apply inside a workspace)")
    stn.add_argument("--json", action="store_true")
    _add_lock_timeout(stn, "the store lock (--apply)")
    stn.set_defaults(func=_cmd_store_normalize)

    fce = fcsub.add_parser("export", help="write a verified export bundle now (changes nothing)")
    _ws(fce)
    fce.add_argument("id")
    fce.add_argument("--reason", required=True, help="why (audited)")
    fce.set_defaults(func=_cmd_facility_export)
    fcb = fcsub.add_parser("bundles", help="a facility's export bundles (--verify re-hashes them)")
    _ws(fcb)
    fcb.add_argument("id")
    fcb.add_argument("--verify", action="store_true", help="re-check every checksum")
    fcb.add_argument("--json", action="store_true")
    fcb.set_defaults(func=_cmd_facility_bundles)
    return ap


def _ensure_utf8_streams():
    """Force stdout/stderr to UTF-8 so CLI output never crashes on a legacy console.

    Help text and finding summaries contain non-ASCII (``—``, ``°``, ``→``); on a Windows
    ``cp1252`` console argparse's ``--help`` write raises ``UnicodeEncodeError``. Reconfiguring
    to UTF-8 (with ``backslashreplace`` as a belt-and-braces fallback) makes every code path
    encodable on any platform. No-op where the stream can't be reconfigured (e.g. replaced by a
    plain buffer in an embedding host).
    """
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (ValueError, OSError):  # pragma: no cover - defensive; stream not reconfigurable
                pass


_SIGINT_SEEN: list[int] = []  # set once Ctrl-C arrived while main() ran (#321)


def _note_sigint(signum, frame):
    _SIGINT_SEEN.append(signum)
    signal.default_int_handler(signum, frame)  # raises KeyboardInterrupt, as before


def _interrupted(exc: BaseException | None) -> bool:
    """Whether ``exc`` is, or came from, a Ctrl-C: an import interrupted half way may surface
    as another error (numpy's "you should not try to import numpy from its source directory")."""
    seen: set = set()
    while exc is not None and id(exc) not in seen:
        if isinstance(exc, KeyboardInterrupt):
            return True
        seen.add(id(exc))
        exc = exc.__cause__ or exc.__context__
    return bool(_SIGINT_SEEN)


def _quiet_hook(hook):
    """``hook`` (``sys.excepthook`` / ``sys.unraisablehook``) that drops a Ctrl-C: an extension
    module's import that a Ctrl-C interrupted may print the ``KeyboardInterrupt`` and swallow it
    (pandas); it is noted instead, and the command still ends with 130 (#322)."""

    def quiet(*args):
        exc_type = args[0] if len(args) == 3 else getattr(args[0], "exc_type", None)
        if isinstance(exc_type, type) and issubclass(exc_type, KeyboardInterrupt):
            _SIGINT_SEEN.append(signal.SIGINT)
            return None
        return hook(*args)

    return quiet


def main(argv=None):
    """CLI entry point: parse args and dispatch to the requested subcommand. Ctrl-C ends it
    quietly with exit status 130, however early it comes (#321, #322)."""
    _SIGINT_SEEN.clear()
    noted = False
    with contextlib.suppress(ValueError):  # ValueError: not the main thread (an embedding)
        if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
            signal.signal(signal.SIGINT, _note_sigint)
            noted = True
    hooks = {"excepthook": sys.excepthook, "unraisablehook": sys.unraisablehook}
    if noted:
        for name, hook in hooks.items():
            setattr(sys, name, _quiet_hook(hook))
    try:
        return _main(argv)
    except SystemExit:
        raise
    except BaseException as e:
        if not _interrupted(e):
            raise
        return 130
    finally:
        if noted and signal.getsignal(signal.SIGINT) is _note_sigint:
            signal.signal(signal.SIGINT, signal.default_int_handler)
        if noted:
            for name, hook in hooks.items():
                setattr(sys, name, hook)


def _main(argv):
    _ensure_utf8_streams()
    parser = _build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:  # what parse_args does, through the subcommand's own error when it has one (#315)
        error = getattr(args, "_parser_error", None) or parser.error
        error(f"unrecognized arguments: {' '.join(extra)}")
    from ._yaml import MissingYamlExtra

    try:
        return args.func(args)
    except MissingYamlExtra as e:  # 0.98 (#90): a .yaml config without the [yaml] extra
        print(f"error: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as e:
        # 0.107 (#214): a config or input mistake is one line and exit 1, not a traceback;
        # CAMBER_DEBUG=1 re-raises it for the traceback
        if os.environ.get("CAMBER_DEBUG", "").strip() not in ("", "0"):
            raise
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        print(f"error: {msg}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
