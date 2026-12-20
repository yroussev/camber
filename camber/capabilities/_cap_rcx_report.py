"""The ``rcx_report`` capability: the RCx report as structured data and its fact index (0.110,
#278).

The report is built by :func:`camber.report.rcx.build_rcx_report` from a no-persist rule run
(:func:`run_config_for`) and returned as data -- KPIs, ranked issues, the section list and the
report's own fact index -- never as a file. A configured OAT reference that would fetch weather
over the network is left out (a CSV reference is kept), and no LLM writes prose.
"""

from __future__ import annotations

import re

from . import Capability, CapabilityResult
from ._common import (
    DATE,
    EQUIPS,
    FACILITY,
    FLEET,
    RULE_SECTIONS,
    check_run_selection,
    cite,
    facility_config,
    finding_ids,
    flat_fact,
    flat_roles,
    is_fleet_id,
    jsonable,
    narrow,
    reference_findings,
    reference_notes_banner,
    rule_names,
    run,
    subject,
    trust_banner,
    trust_declines,
    window,
    with_rules,
)
from ._page import MAX_LIMIT, OFFSET, fits, limit_arg, page
from ._sanitize import name, plain

#: appendix A facts (declines and data gaps) returned by default (#299; 20 before 0.112, #333)
_APPENDIX = 5
#: the most ranked issues returned by default: as many as fit :data:`~._page.RESULT_CHARS`
#: (0.112, #333; before, the config's top_n, else 8)
_ISSUES = 8
#: room left in the budget for the page notices (and their facts), added after the page is chosen
_NOTICE_ROOM = 1000

INPUT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["facility_id"],
    "additionalProperties": False,
    "properties": {
        "facility_id": FACILITY,
        "equips": EQUIPS,
        "start": DATE,
        "end": DATE,
        "top_n": {
            "type": "integer",
            "minimum": 1,
            "maximum": 200,
            "description": "issues to return, best ranked first (default: as many as fit, up to "
            f"{_ISSUES})",
        },
        "offset": {**OFFSET, "description": "ranked issues to skip, for the next page"},
        "limit": limit_arg(_APPENDIX, "appendix A facts (declines, data gaps)"),
    },
}

_ISSUE = {
    "type": "object",
    "required": [
        "key",
        "rank",
        "heading",
        "title",
        "cause",
        "equip",
        "severity",
        "rules",
        "finding_ids",
        "annual_cost_usd",
        "cost_basis_note",
        "hours",
        "pct_runtime",
        "confidence",
        "conditional_on",
        "why",
        "fact",
    ],
    "additionalProperties": False,
    "properties": {
        "key": {"type": "string", "description": "the issue key the report's fact ids use"},
        "rank": {"type": "integer", "minimum": 1},
        "heading": {
            "type": "string",
            "description": "the issue's heading as the report prints it: the cause found, "
            "else the recommended action",
        },
        "title": {"type": "string", "description": "the recommended action"},
        "cause": {
            "type": "string",
            "description": "the cause found, or the finding's figures when no cause is named",
        },
        "equip": {"type": "string"},
        "severity": {"type": "string"},
        "rules": {"type": "array", "items": {"type": "string"}},
        "finding_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "the rule findings behind the issue, for finding_detail (the same "
            "ids rule_run gives); [] for an issue of drift or report checks only",
        },
        "annual_cost_usd": {"type": ["number", "null"]},
        "cost_basis_note": {"type": "string"},
        "hours": {"type": ["number", "null"]},
        "pct_runtime": {"type": ["number", "null"]},
        "confidence": {"type": "string"},
        "conditional_on": {"type": "array", "items": {"type": "string"}},
        "why": {"type": "array", "items": {"type": "string"}},
        "fact": {"type": "string", "description": "the fact id that cites this issue"},
    },
}

_FACT = {
    "type": "object",
    "required": ["id", "kind"],
    "additionalProperties": False,
    "properties": {"id": {"type": "string"}, "kind": {"type": "string"}},
}

OUTPUT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": [
        "facility_id",
        "title",
        "site",
        "period",
        "from_config",
        "kpis",
        "issues",
        "sections",
        "fact_index",
    ],
    "additionalProperties": False,
    "properties": {
        "facility_id": {"type": "string"},
        "title": {"type": "string"},
        "site": {"type": "string"},
        "period": {"type": "array", "items": {"type": "string"}},
        "from_config": {"type": "boolean"},
        "kpis": {"type": "object"},
        "issues": {"type": "array", "items": _ISSUE, "description": "ranked; top_n of them"},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "title"],
                "additionalProperties": False,
                "properties": {"id": {"type": "string"}, "title": {"type": "string"}},
            },
        },
        "fact_index": {
            "type": "array",
            "items": _FACT,
            "description": "the report's fact index for the KPIs, the appendices and the "
            "issues returned (ids such as K1@summary-<token>), in the report's order; each "
            "fact's text and equipment are in the result's facts (0.112, #333: not repeated here)",
        },
    },
}

#: ranked issues named in the summary
_LISTED = 5
#: points that never move, relied on by the issues returned, given a fact (0.112, #294)
_FLAT = 50


def _options(config: dict, base_dir: str, top_n):
    from ..report.rcx import RcxOptions

    opts = RcxOptions.from_config(config.get("report"), base_dir=base_dir)
    banners = []
    if opts.oat_reference and opts.oat_reference.get("fetch"):
        opts.oat_reference = None  # a network weather fetch: never from an assistant call
        banners.append(
            "The run config's OAT reference fetches weather over the network; it was left out "
            "here, so the report compares the OAT sources with each other instead."
        )
    if top_n:
        opts.top_n = int(top_n)
    return opts, banners


def rcx_report(ctx, arguments: dict) -> CapabilityResult:
    """The RCx report of one allowed facility, as data plus its fact index."""
    from ..report.rcx import build_rcx_report

    fid = arguments["facility_id"]
    start, end = window(arguments)
    config, base_dir, from_caller, notice = facility_config(
        ctx, fid, keep=(*RULE_SECTIONS, "drift", "report")
    )
    check_run_selection(ctx, fid, arguments, config)  # 0.111 (#296)
    config = with_rules(config, None, None)
    config = narrow(config, equips=arguments.get("equips"), start=start, end=end)
    config["report"] = {**dict(config.get("report") or {}), "layout": "rcx"}
    for key in ("out_text", "out_html"):
        config["report"].pop(key, None)
    res = run(ctx, config, base_dir)
    opts, banners = _options(config, base_dir, arguments.get("top_n"))
    if notice:
        banners.insert(0, notice)
    rep = build_rcx_report(res, options=opts)
    d = rep.to_dict()
    # 0.111 (#299): top_n is the page of ranked issues returned, with their facts and sections;
    # 0.112 (#333): by default as many of the best ranked as fit a host's tool-output limit
    ranked = sorted(d["issues"], key=lambda i: int(i["rank"]))
    every = {str(i["key"]) for i in ranked}
    offset = arguments.get("offset") or 0
    # appendix A (declines and data gaps) has an entry per rule and equipment: a page of it
    every_fact = rep.facts.facts if rep.facts is not None else []
    appendix = [f.id for f in every_fact if f.id.partition("@")[2] == "appA"]
    kept = set(
        page(
            appendix,
            {"limit": arguments.get("limit")},
            default=_APPENDIX,
            what="fact_index appendix A",
            order="as in the report",
            how=f"call again with limit={min(len(appendix), MAX_LIMIT)} for all of it",
        )
    )
    names = _names_pattern(res, every_fact)
    # 0.111 (#320): "<fleet>" in the report's text is the fleet unless a unit is stored with it
    fleet_own = FLEET not in {str(getattr(r, "equip", "")) for r in getattr(res, "refs", ()) or ()}

    k = d["kpis"]
    declines, floor = trust_declines(res.findings)  # 0.111 (#297)
    declined = (
        f"; {len(declines)} check(s) declined on untrusted input(s): those checks were not judged"
        if declines
        else ""
    )
    notice = trust_banner(declines, ctx.min_trust if floor is None else floor)
    if notice:
        banners.append(notice)
    # 0.111 (#320): a configured reference that could not be compared is said here too
    notice = reference_notes_banner(reference_findings(ctx, fid, res)[1], arguments.get("equips"))
    if notice:
        banners.append(notice)
    n = int(k.get("n_issues") or 0)
    cost = jsonable(k.get("annual_cost_usd"))
    cost_txt = f"${cost:,.0f}/yr across {k.get('n_costed')} costed issue(s)" if cost else "no cost"
    head = {
        "id": "F1@rcx_report",
        "kind": "rcx_report",
        "facility_id": fid,
        "value": n,
        "text": f"The RCx report for {fid} ranks {n} issue(s) with {cost_txt}{declined}",
        "kpis": jsonable(k),
    }
    # #304: each issue names its findings' ids, so finding_detail needs no extra rule_run
    id_of = {id(f): i for f, i in zip(res.findings, finding_ids(res.findings))}
    rule_set = set(rule_names())
    by_key = {str(i.key): i for i in rep.issues}

    def _ids(key: str) -> list:
        iss = by_key.get(key)
        found = [getattr(iss, "root", None), *(getattr(iss, "members", None) or ())]
        present = [f for f in found if f is not None]
        ids = [id_of[id(f)] for f in present if id(f) in id_of and f.rule in rule_set]
        return list(dict.fromkeys(ids))[:20]

    def assemble(shown: list) -> tuple:
        """``(data, text, facts)`` of a page of ``shown`` ranked issues."""
        left_out = every - {str(i["key"]) for i in shown}
        left_out |= {"appA"} if len(kept) < len(appendix) else set()
        index = []
        facts = []
        for f in every_fact:
            if f.id.partition("@")[2] in left_out and f.id not in kept:
                continue
            # 0.111 (#318): the report's fact text names equipment as summaries and finding
            # facts do
            f_text = (
                names.sub(lambda m: name(m.group(0), own=fleet_own), f.text) if names else f.text
            )
            index.append({"id": f.id, "kind": f.kind})
            facts.append(
                {
                    "id": f.id,
                    "kind": f.kind,
                    "equip": f.equip or "",
                    "facility_id": fid,  # 0.112 (#328): a sentence naming the facility cites it
                    "text": f_text,
                    "data": jsonable(f.data),
                }
            )
        issues = []
        text = [cite(head)]
        for i, iss in enumerate(shown, start=2):
            fact_id = f"F{i}@rcx_report"
            cost_v = jsonable(iss.get("cost"))
            cost_v = cost_v if isinstance(cost_v, (int, float)) else None
            row = {
                "key": str(iss["key"]),
                "rank": int(iss["rank"]),
                "heading": plain(str(iss.get("heading") or iss.get("title") or "")),
                "title": str(iss.get("title") or ""),
                "cause": plain(str(iss.get("cause") or "")),
                "equip": str(iss.get("equip") or ""),
                "severity": str(iss.get("severity") or ""),
                "rules": list(dict.fromkeys(str(r) for r in iss.get("rules") or [])),
                "finding_ids": _ids(str(iss["key"])),
                "annual_cost_usd": cost_v,
                "cost_basis_note": plain(str(iss.get("cost_basis_note") or "")),
                "hours": jsonable(iss.get("hours_union")),
                "pct_runtime": jsonable(iss.get("pct_runtime")),
                "confidence": str(iss.get("confidence") or ""),
                "conditional_on": [str(c) for c in iss.get("conditional_on") or []],
                "why": [plain(str(w)) for w in iss.get("why") or []],
                "fact": fact_id,
            }
            issues.append(row)
            money = f"${cost_v:,.0f}/yr" if cost_v else "uncosted"
            # 0.111 (#297): an issue that rests on a sensor a reference found wrong says so
            cond = sorted({c.split(" (")[0] for c in row["conditional_on"]})
            if cond:
                money += f"; conditional on {', '.join(cond)}"
            own = any(is_fleet_id(r, row["equip"]) for r in row["rules"])  # 0.111 (#320)
            # 0.112 (#294): "Issue 1 of 6", so a numbered ranking can be cited
            facts.append(
                {
                    "id": fact_id,
                    "kind": "issue",
                    "equip": row["equip"],
                    "value": row["rank"],
                    "rank": row["rank"],
                    "of": len(d["issues"]),
                    "subject": subject(fid, row["equip"]),
                    "text": f"Issue {row['rank']} of {len(d['issues'])} on "
                    f"{name(row['equip'], own=own)}: "
                    f"{row['heading']} "
                    f"({row['severity']}, confidence {row['confidence']}, {money})",
                    "issue_key": row["key"],
                }
            )
            if i - 1 <= _LISTED:
                text.append(cite(facts[-1]))
        facts.insert(0, head)
        facts.extend(_flat_facts(fid, res, issues, by_key))
        data = {
            "facility_id": fid,
            "title": str(d["title"]),
            "site": str(d["site"] or ""),
            "period": [str(p) for p in d["period"]],
            "from_config": from_caller,
            "kpis": jsonable(k),
            "issues": issues,
            "sections": [
                {"id": str(s["id"]), "title": str(s["title"])}
                for s in d["sections"]
                if str(s["id"]).removeprefix("issue-") not in left_out
            ],
            "fact_index": index,
        }
        return data, " ".join(text), facts

    if arguments.get("top_n"):
        size = int(arguments["top_n"])
    else:  # 0.112 (#333): the most issues, up to 8, whose result fits the default budget
        size = 1
        for n in range(min(_ISSUES, max(len(ranked) - offset, 1)), 1, -1):
            data, _text, facts = assemble(ranked[offset : offset + n])
            if fits(data, facts, banners, extra=_NOTICE_ROOM):
                size = n
                break
    shown = page(
        ranked,
        {"limit": size, "offset": offset},
        default=size,
        what="issues",
        order="best ranked first",
        how=f"call again with offset={offset + size} for the next page",
        more="kpis count every issue",
    )
    data, text, facts = assemble(shown)
    return CapabilityResult(data=data, text=text, facts=facts, banners=banners)


def _flat_facts(fid: str, res, issues: list, by_key: dict) -> list:
    """The points that never move over the window and that an issue returned here rests on --
    an input of one of its findings' rules -- one fact each (0.112, #294): a valve command or a
    setpoint that never moves can decide the diagnosis while its trust score reads high."""
    from ..rules.triage import _rule_roles

    registry = getattr(res, "registry", None)
    rules: dict = {}
    on: dict = {}  # (equip, role) -> ranks of the issues that read it
    flat_of: dict = {}
    for row in issues:
        iss = by_key.get(row["key"])
        found = [getattr(iss, "root", None), *(getattr(iss, "members", None) or ())]
        for f in found:
            if f is None or registry is None:
                continue
            rule, equip = str(getattr(f, "rule", "")), str(getattr(f, "equip", ""))
            if is_fleet_id(rule, equip):
                continue
            if rule not in rules:
                try:
                    rules[rule] = registry.get(rule)
                except KeyError:  # a report check (sensor_drift:<role>), not a rule
                    rules[rule] = None
            if rules[rule] is None:
                continue
            if equip not in flat_of:
                frame = res.frame_for(equip) if hasattr(res, "frame_for") else None
                flat_of[equip] = flat_roles(frame)
            for role in sorted(_rule_roles(rules, rule) & set(flat_of[equip])):
                ranks = on.setdefault((equip, role), [])
                if row["rank"] not in ranks:
                    ranks.append(row["rank"])
    out: list = []
    for (equip, role), ranks in sorted(on.items(), key=lambda kv: (min(kv[1]), kv[0]))[:_FLAT]:
        which = ", ".join(str(r) for r in sorted(ranks))
        out.append(
            flat_fact(
                f"L{len(out) + 1}@rcx_report",
                fid,
                equip,
                role,
                flat_of[equip][role],
                why=f"issue(s) {which} rest on it",
            )
        )
    return out


def _names_pattern(res, facts):
    """One pattern for every equipment id the run and the report's facts name (the longest
    first, never inside a longer word), so each can be shown as a quoted name; ``None`` when
    there is none."""
    ids = {str(getattr(r, "equip", "") or "") for r in getattr(res, "refs", None) or ()}
    ids |= {str(getattr(f, "equip", "") or "") for f in getattr(res, "findings", None) or ()}
    ids |= {str(getattr(f, "equip", "") or "") for f in facts}
    ids |= {" ".join(e.split()) for e in ids}  # as the report's one-line text writes it
    ids.discard("")
    if not ids:
        return None
    alts = (
        ("(?<!\\w)" if re.match(r"\w", e) else "")
        + re.escape(e)
        + ("(?!\\w)" if re.search(r"\w\Z", e) else "")
        for e in sorted(ids, key=lambda e: (-len(e), e))
    )
    return re.compile("|".join(alts))


CAPABILITIES = (
    Capability(
        name="rcx_report",
        title="RCx report (structured)",
        description=(
            "The retro-commissioning (RCx) report of one facility as data: the KPIs (issue "
            "counts, annual cost, coverage), a page of the ranked issues (cause, equipment, "
            "severity, finding ids for finding_detail, cost or why uncosted, hours, confidence "
            "and why), the section list and the report's fact index, for a cited executive "
            "summary. Uses the caller's run config when there is one. Cost: a "
            "full rule run, the slowest tool; prefer rule_run for a quick look. Needs facility_id."
        ),
        input_schema=INPUT_SCHEMA,
        output_schema=OUTPUT_SCHEMA,
        handler=rcx_report,
        long_running=True,
    ),
)
