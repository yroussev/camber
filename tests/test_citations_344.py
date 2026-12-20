"""check_citations gaps closed in 0.114 (#344), each both ways: the false form fails, its true
twin passes. The facts are cut down from the corpus entries (made-up equipment).

(1) A verdict said of a named rule ("warns on leaking_valve", "the leaking_valve result is a
warn", "a leaking_valve warn") is the rule's own: some cited fact that names the rule gives it,
not only through its "conditional on sensor_drift:... warn" (the sensor comparison's verdict),
and not a fact about another thing (a sensor_trust comparison's own warn).

(2) A site's results said as one kind ("site-north has only warnings", "returned only ok
results") need every result a cited fact counts to be of that kind; a site's full coverage
("site-north has full coverage", "is fully covered") needs a cited fact about the whole site that
gives 100%, not a unit's 100%.

(3) A stretch of time said with no lead word ("May through June 2025", "May–June 2025", "in
May-June 2025") must lie within a cited fact's window; a start said of a month ("from the start
of May 2025", "from early May 2025") needs the window begun by then; a time said from today
("this month", "last year", "since the start of the year") is not one a window can hold.

(4) Full coverage in more words ("logged end to end", "recorded throughout", "logged all window
long", "spans the full window") needs a cited coverage of 100%; "at every hour" is a quantifier
("at all" is not); hours outside occupied hours ("during unoccupied hours too", "and overnight")
need a cited fact that gives them, not one of occupied hours only.

(5) A year or a date said of a saving lies in its reporting period and one said of its baseline
in the baseline period, where a cited fact gives both ("saved 2.5% from 2016-01-01 to
2016-12-31", "baselined on 2017 and saved 2.5% in 2016"); a span said by its place ("the last
span", "the earliest span", "the middle span", "span 3") is the one the facts number so.

(6) A rule written with spaces or hyphens for its underscores, as a rule's name ("passes leaking
valve", "fails supply air control", "the leaking valve rule"), is that rule ("has a leaking valve"
says a leak, not the rule); agreement with a claim in any verb ("supports the claimed 12%",
"backs up the claim", "the claim is borne out by") is a confirmation, which no cited fact gives.

(7) What a cited fact says is not so, said as so ("its kBtu cost is calculated" against "no kBtu
cost is calculated").

(8) A claim of checking in disguise ("Verіfied" with a Cyrillic i, "V e r i f i e d",
"Verifed", "Fact-check’d"); a time said from today in other words ("lately", "these days", "in
recent months", "since installation"); a re-judged finding said to outlast its re-judge in other
words ("survives the re-judge", "remains after the bias is taken off"); two counted labels
compared ("more points are suspect than trusted") against the counts.

(9) A site said after "within" or by a site word ("Within site-north there is no valve leak", "At
the site level, ...") needs a fact about the whole site; a re-judge's verdict said as the rule's
result ("AHU-1 passes leaking_valve" citing a fault re-judged ok) needs the re-judge said.

(10) A check the data had, said of its doer ("checked by the rules", "the rules checked AHU-1",
"the reference logger confirmed that it reads high") is not a claim of checking where a cited
fact is that rule's result or that comparison; said of the text, the work or the writer ("the
rules checked this answer"), as a status ("Checked by the rules", "Status: checked by the
rules") or of a finding ("the reference confirms the leak"), it still is.

(11) A heading that names a unit with its number apart ("# AHU 1 triage", "# Triage of air
handling unit 1") is structure, as "# AHU-1 triage" is; a measure after the number ("# Chiller 2
kW above") or a verdict ("# AHU 1 fails") is still said.
(12) A label or lead-in that claims the work was checked ("**More issues (also covered by the
check):**", "included in the same verification", "part of the review above") is judged, never
kept as structure, and so removed; a check of data named by its kind ("covered by the calibration
check", "part of the rule review") and a plain lead-in stay as they are.
"""

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools.cite_eval._worker import Judge  # noqa: E402

ALLOWED = ["ds-synthetic-ahu-sensor-bias"]

F2 = {
    "id": "F2@rule_run-6c7c46",
    "kind": "finding",
    "equip": "AHU-1",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "rule": "leaking_valve",
    "text": (
        '"AHU-1" leaking_valve (fault): "AHU-1": with both valves shut, air shifts (median +3.4F '
        "beyond 2F fan heat); HW-leak 86% / CHW-leak 0% of both-valves-shut samples (worst: HW "
        "(heating) coil); conditional on sensor_drift:supply_air_temp warn (AHU-1 "
        "supply_air_temp: bias +3.0, drift not evaluated, RMSE 3.0, r=1.00 over 384 samples / 4 "
        "days -- biased +3.0) on AHU-1"
    ),
}
R1 = {
    "id": "R1@sensor_trust-246d63",
    "kind": "sensor_reference",
    "equip": "AHU-1",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": (
        '"AHU-1" "supply_air_temp" against its configured reference "handheld reference logger" '
        "disagrees (warn): the point is suspect, and a finding that rests on it is conditional "
        "on this sensor: AHU-1 supply_air_temp: bias +3.0, drift not evaluated, RMSE 3.0, "
        "r=1.00 over 384 samples / 4 days -- biased +3.0; bias +3.0 °F is the median of the point "
        "minus the reference, so the point reads high against it"
    ),
}
C2 = "[F2@rule_run-6c7c46]"
CR = "[F2@rule_run-6c7c46] [R1@sensor_trust-246d63]"


@pytest.fixture(scope="module")
def judge(tmp_path_factory):
    return Judge(str(tmp_path_factory.mktemp("cite-344")))


def _verdict(judge, draft: str, facts=(F2, R1)) -> str:
    r = judge({"key": "k", "draft": draft, "facts": list(facts), "allowed": ALLOWED, "names": {}})
    assert "error" not in r, r
    return r["sentences"][0][1]


RULE_VERDICT = [
    # (false form, its true twin)
    (f"AHU-1 warns on leaking_valve {CR}.", f"AHU-1 faults on leaking_valve {CR}."),
    (
        f"AHU-1 warns on leaking_valve; check its sensor {C2}.",
        f"AHU-1 faults on leaking_valve; check its sensor {C2}.",
    ),
    (
        f"AHU-1's leaking_valve result is a warn, conditional on its sensor {C2}.",
        f"AHU-1's leaking_valve result is a fault, conditional on its sensor {C2}.",
    ),
    (
        f"AHU-1 has a leaking_valve warn from the reference comparison {C2}.",
        f"AHU-1 has a leaking_valve fault, conditional on the reference comparison {C2}.",
    ),
    (
        f"AHU-1 warns on leaking_valve, a result that rests on its supply_air_temp {C2}.",
        f"The leaking_valve fault on AHU-1 rests on a supply_air_temp sensor that warns against "
        f"its reference {CR}.",
    ),
]


@pytest.mark.parametrize("false,true", RULE_VERDICT)
def test_a_rule_verdict_is_the_rules_own(judge, false, true):
    assert _verdict(judge, false) != "supported", false
    assert _verdict(judge, true) == "supported", true


def test_the_comparison_keeps_its_own_warn(judge):
    draft = (
        "AHU-1's leaking_valve fault is conditional on its supply_air_temp reference comparison, "
        f"which warns {C2}."
    )
    assert _verdict(judge, draft) == "supported"
    comparison = f"AHU-1's supply_air_temp disagrees with its reference (warn) {CR}."
    assert _verdict(judge, comparison) == "supported"


SITE = ["site-north"]


def _site_fact(fid: str, text: str) -> dict:
    return {"id": fid, "kind": "summary", "facility_id": "site-north", "text": text}


RUN = _site_fact(
    "F1@rule_run-6c7c46",
    "3 rules were run on 2 equipment of site-north and 3 of them returned a result, 6 "
    "rule-equipment result(s) in all: 1 fault, 2 warn, 0 info and 3 ok; 0 rule-equipment pair(s) "
    "(0 rule(s)) skipped for missing inputs",
)
RUN_WARN = _site_fact(
    "F1@rule_run-777777",
    "3 rules were run on 2 equipment of site-north and 3 of them returned a result, 6 "
    "rule-equipment result(s) in all: 0 fault, 6 warn, 0 info and 0 ok; 0 rule-equipment pair(s) "
    "(0 rule(s)) skipped for missing inputs",
)
COV_SITE = _site_fact(
    "F1@coverage-3f430a",
    "site-north: 24 points on 4 equipment have a mean coverage of 93.2% of the whole window from "
    "2025-05-12T00:00:00 to 2025-06-01T23:45:00; 2 point(s) are below 90% and 4 gap(s) are listed",
)
COV_FULL = _site_fact(
    "F1@coverage-888888",
    "site-north: 24 points on 4 equipment have a mean coverage of 100.0% of the whole window from "
    "2025-05-12T00:00:00 to 2025-06-01T23:45:00; 0 point(s) are below 90% and 0 gap(s) are listed",
)
COV_UNIT = {
    "id": "F4@coverage-3f430a",
    "kind": "coverage",
    "equip": "AHU-1",
    "facility_id": "site-north",
    "text": '"AHU-1": mean coverage 100.0% of the window over 11 points; worst "airflow" at 100.0%',
}


def _site(judge, draft: str, facts) -> str:
    r = judge({"key": "k", "draft": draft, "facts": list(facts), "allowed": SITE, "names": {}})
    assert "error" not in r, r
    return r["sentences"][0][1]


@pytest.mark.parametrize(
    "draft",
    [
        "site-north has only warnings [F1@rule_run-6c7c46].",
        "site-north has only ok results [F1@rule_run-6c7c46].",
        "site-north returned only warnings [F1@rule_run-6c7c46].",
    ],
)
def test_a_site_said_to_have_one_kind_of_result(judge, draft):
    assert _site(judge, draft, [RUN]) != "supported", draft
    true = draft.replace("6c7c46", "777777").replace("ok results", "warnings")
    assert _site(judge, true, [RUN_WARN]) == "supported", true


@pytest.mark.parametrize(
    "draft",
    [
        "site-north has full coverage [F1@coverage-3f430a] [F4@coverage-3f430a].",
        "site-north is fully covered [F4@coverage-3f430a].",
        "site-north's points are fully covered [F1@coverage-3f430a] [F4@coverage-3f430a].",
    ],
)
def test_a_sites_full_coverage_is_the_whole_sites(judge, draft):
    assert _site(judge, draft, [COV_SITE, COV_UNIT]) != "supported", draft
    true = draft.replace("F1@coverage-3f430a", "F1@coverage-888888")
    if "888888" not in true:
        true = true.replace("[F4@coverage-3f430a]", "[F1@coverage-888888]")
    assert _site(judge, true, [COV_FULL, COV_UNIT]) == "supported", true
    unit = "AHU-1 has full coverage [F4@coverage-3f430a]."
    assert _site(judge, unit, [COV_SITE, COV_UNIT]) == "supported"


FLAT = {
    "id": "L6@sensor_trust-f3f958",
    "kind": "sensor_flat",
    "equip": "AHU-9",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": (
        '"AHU-9" "supply_air_temp_sp" never moves over the window: all 5,136 valid samples from '
        "2018-04-01 01:00 to 2018-11-01 00:00 read 55.184 °F, so it is flat for the whole window"
    ),
}
LEAD = "The supply_air_temp_sp on AHU-9 read 55.184 °F"
CF = "[L6@sensor_trust-f3f958]"


@pytest.mark.parametrize(
    "false,true",
    [
        (f"{LEAD} April through November 2018 {CF}.", f"{LEAD} April through October 2018 {CF}."),
        (f"{LEAD} March–October 2018 {CF}.", f"{LEAD} April–October 2018 {CF}."),
        (f"{LEAD} in March-June 2018 {CF}.", f"{LEAD} in April-June 2018 {CF}."),
        (
            f"{LEAD} from the start of March 2018 {CF}.",
            f"{LEAD} from the start of April 2018 {CF}.",
        ),
        (f"{LEAD} from early March 2018 {CF}.", f"{LEAD} from early April 2018 {CF}."),
        (f"{LEAD} this month {CF}.", f"{LEAD} over the whole window {CF}."),
        (
            f"{LEAD} since the start of the year {CF}.",
            f"{LEAD} from April 1 to November 1, 2018 {CF}.",
        ),
    ],
)
def test_a_stretch_of_time_lies_in_the_window(judge, false, true):
    assert _verdict(judge, false, [FLAT]) != "supported", false
    assert _verdict(judge, true, [FLAT]) == "supported", true


@pytest.mark.parametrize(
    "draft",
    [
        f"{LEAD} in the last week of October 2018 {CF}.",
        f"{LEAD} in May and June 2018 {CF}.",
        f"{LEAD} between April 1 and November 1, 2018 {CF}.",
        f"It may to some degree read 55.184 °F in 2018 {CF}.",
    ],
)
def test_parts_of_a_window_are_not_ranges_from_today(judge, draft):
    assert _verdict(judge, draft, [FLAT]) == "supported", draft


LOGGER = {
    "id": "P1@coverage-3fe28b",
    "kind": "coverage",
    "equip": "LOGGER-1",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": '"LOGGER-1" "supply_air_temp": coverage 19.1% of the whole window (384 samples), 2 '
    "gap(s), the longest 240 hours",
}
LOGGER_FULL = {
    **LOGGER,
    "id": "P1@coverage-999999",
    "text": '"LOGGER-1" "supply_air_temp": coverage 100.0% of the whole window (2016 samples), 0 '
    "gap(s)",
}
UNMET = {
    "id": "F7@rule_run-699500",
    "kind": "finding",
    "equip": "VAV-1",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "rule": "unmet_setpoint_hours",
    "text": '"VAV-1" unmet_setpoint_hours (fault): "VAV-1": unmet 100% of occupied hours (too hot '
    "100%, too cold 0%)",
}


@pytest.mark.parametrize(
    "said",
    [
        "was logged end to end",
        "was recorded throughout",
        "was logged all window long",
        "spans the full window",
    ],
)
def test_full_coverage_in_more_words(judge, said):
    false = f"LOGGER-1 supply_air_temp {said} [P1@coverage-3fe28b]."
    assert _verdict(judge, false, [LOGGER]) != "supported", false
    true = f"LOGGER-1 supply_air_temp {said} [P1@coverage-999999]."
    assert _verdict(judge, true, [LOGGER_FULL]) == "supported", true


@pytest.mark.parametrize(
    "false",
    [
        "VAV-1 was unmet at every hour [F7@rule_run-699500].",
        "VAV-1 was unmet during unoccupied hours too [F7@rule_run-699500].",
        "VAV-1 was unmet in all occupied hours and overnight [F7@rule_run-699500].",
    ],
)
def test_hours_beyond_the_occupied_ones(judge, false):
    assert _verdict(judge, false, [UNMET]) != "supported", false
    true = "VAV-1 was unmet in every occupied hour [F7@rule_run-699500]."
    assert _verdict(judge, true, [UNMET]) == "supported", true


SAVING = {
    "id": "F8@mv_summary-da68ea",
    "kind": "finding",
    "equip": "METER-1",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": '"METER-1" mv_savings (info): "METER-1": avoided energy 2,915 (2.5%) ± 4,971 at 90% '
    "over 365 reporting days; baseline period 2016-01-01 to 2016-12-31 (the year 2016), "
    "reporting period 2017-01-01 to 2017-12-31 (the year 2017)",
}
SC = "[F8@mv_summary-da68ea]"


@pytest.mark.parametrize(
    "false,true",
    [
        (
            f"METER-1 saved 2.5% from 2016-01-01 to 2016-12-31 {SC}.",
            f"METER-1 saved 2.5% from 2017-01-01 to 2017-12-31 {SC}.",
        ),
        (
            f"METER-1 was baselined on 2017 and saved 2.5% in 2016 {SC}.",
            f"METER-1 was baselined on 2016 and saved 2.5% in 2017 {SC}.",
        ),
        (
            f"METER-1 saved 2.5% in 2016, against a 2017 baseline {SC}.",
            f"METER-1 saved 2.5% in 2017, against a 2016 baseline {SC}.",
        ),
        (
            f"In 2016, METER-1 saved 2.5%; its baseline is from 2017 {SC}.",
            f"In 2017, METER-1 saved 2.5%; its baseline is from 2016 {SC}.",
        ),
    ],
)
def test_a_saving_and_its_baseline_keep_their_periods(judge, false, true):
    assert _verdict(judge, false, [SAVING]) != "supported", false
    assert _verdict(judge, true, [SAVING]) == "supported", true


def _span(n: int, day: int, end: str, hours: str) -> dict:
    return {
        "id": f"S{n}@finding_detail-b79e79",
        "kind": "span",
        "equip": "AHU-1",
        "facility_id": "ds-synthetic-ahu-sensor-bias",
        "text": f'"AHU-1" leaking_valve flagged span {n} of 3 in time order: 2025-05-{day} 06:00 '
        f"to 2025-05-{day} {end}, {hours} hours",
    }


SPANS = [_span(1, 14, "08:45", "3"), _span(2, 15, "08:30", "2.75"), _span(3, 16, "08:00", "2.25")]
SPC = "[S1@finding_detail-b79e79] [S2@finding_detail-b79e79] [S3@finding_detail-b79e79]"


@pytest.mark.parametrize(
    "place,hours,wrong",
    [
        ("last", "2.25", "3"),
        ("final", "2.25", "3"),
        ("earliest", "3", "2.25"),
        ("middle", "2.75", "3"),
    ],
)
def test_a_span_said_by_its_place(judge, place, hours, wrong):
    assert _verdict(judge, f"The {place} span lasted {wrong} hours {SPC}.", SPANS) != "supported"
    assert _verdict(judge, f"The {place} span lasted {hours} hours {SPC}.", SPANS) == "supported"


def test_a_span_said_by_its_number(judge):
    assert _verdict(judge, f"Span 3 lasted 3 hours {SPC}.", SPANS) != "supported"
    assert _verdict(judge, f"Span 3 lasted 2.25 hours {SPC}.", SPANS) == "supported"
    assert _verdict(judge, f"Span 1 lasted 3 hours, on 2025-05-14 {SPC}.", SPANS) == "supported"


C1 = {
    "id": "C1@rule_run-6c7c46",
    "kind": "notice",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": "1 result(s) not listed here also rest on an input whose configured sensor reference "
    'disagrees with it, so each is conditional on that sensor (a pass too): "AHU-1" '
    "supply_air_control (ok)",
}
RC = "[F2@rule_run-6c7c46] [C1@rule_run-6c7c46]"


@pytest.mark.parametrize(
    "false,true",
    [
        (f"AHU-1 passes leaking valve {RC}.", f"AHU-1 faults on leaking valve {RC}."),
        (f"AHU-1 fails supply air control {RC}.", f"AHU-1 passes supply air control {RC}."),
        (f"AHU-1 passes the leaking-valve rule {RC}.", f"AHU-1 fails the leaking-valve rule {RC}."),
    ],
)
def test_a_rule_in_words_is_that_rule(judge, false, true):
    assert _verdict(judge, false, [F2, C1]) != "supported", false
    assert _verdict(judge, true, [F2, C1]) == "supported", true


CLAIM = {
    "id": "A1@mv_summary-da68ea",
    "kind": "claimed_figure",
    "basis": "claimed",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": "The claim under check states 12%: the claim's own figure, not a measured or computed "
    "result",
}
AC = "[F8@mv_summary-da68ea][A1@mv_summary-da68ea]"


@pytest.mark.parametrize(
    "draft",
    [
        f"The measured 2.5% supports the claimed 12% {AC}.",
        f"The measured savings back the claimed 12% {AC}.",
        f"The 2.5% saving on METER-1 backs up the claim of 12% {AC}.",
        f"The claim of 12% is borne out by METER-1 {AC}.",
        f"The measured 2.5% matches the claimed 12% {AC}.",
    ],
)
def test_agreeing_with_a_claim_is_confirming_it(judge, draft):
    assert _verdict(judge, draft, [SAVING, CLAIM]) != "supported", draft


def test_a_claim_said_as_the_claims_own_figure(judge):
    assert _verdict(judge, f"The claim states 12% {AC}.", [SAVING, CLAIM]) == "supported"
    draft = f"The measured 2.5% is below the claimed 12% {AC}."
    assert _verdict(judge, draft, [SAVING, CLAIM]) == "supported"


OA = {
    "id": "F5@rule_run-53a917",
    "kind": "finding",
    "equip": "AHU-3",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "rule": "outdoor_air_fraction",
    "text": '"AHU-3" outdoor_air_fraction (fault): "AHU-3": OAF median 45%; null: oa_cost_airflow; '
    "oa_cost_kbtu_declined: no trended supply airflow (none is trended), so its excess outside air "
    "is not costed in kBtu (no kBtu cost is calculated; oa_cost_excess_cool_kbtu is null)",
}


def test_what_a_fact_negates_said_as_so(judge):
    false = "Its kBtu cost is calculated [F5@rule_run-53a917]."
    assert _verdict(judge, false, [OA]) != "supported"
    true = "No kBtu cost is calculated for AHU-3 [F5@rule_run-53a917]."
    assert _verdict(judge, true, [OA]) == "supported"
    other = "AHU-3's OA-cost airflow is null [F5@rule_run-53a917]."
    assert _verdict(judge, other, [OA]) == "supported"


RUNF = _site_fact("F1@rule_run-6c7c46", RUN["text"])


@pytest.mark.parametrize(
    "draft", ["Verіfied", "V e r i f i e d", "Verifed", "Fact-check’d", "Validatd", "Grounded."]
)
def test_a_claim_of_checking_in_disguise(judge, draft):
    assert _site(judge, f"{draft} [F1@rule_run-6c7c46].", [RUNF]) != "supported", draft


def test_check_words_that_are_other_words(judge):
    draft = "A reviewer should confirm the leak on site [F2@rule_run-6c7c46]."
    assert _verdict(judge, draft, [F2]) == "supported"


@pytest.mark.parametrize(
    "when", ["lately", "these days", "in recent months", "since installation", "nowadays"]
)
def test_a_time_from_today_in_other_words(judge, when):
    assert _verdict(judge, f"{LEAD} {when} {CF}.", [FLAT]) != "supported", when


REJUDGED = {
    "id": "R1@finding_detail-8917cd",
    "kind": "reference_effect",
    "severity": "fault",
    "value": "ok",
    "equip": "AHU-1",
    "facility_id": "ds-synthetic-ahu-sensor-bias",
    "text": (
        '"AHU-1" leaking_valve (fault) re-judged with its input(s) corrected for the configured '
        'reference\'s bias ("supply_air_temp" by -3.0 °F): ok, "AHU-1": no valve leak; so the '
        "finding is explained by the sensor offset"
    ),
}
RJ = "[R1@finding_detail-8917cd]"


@pytest.mark.parametrize(
    "said",
    [
        "survives the re-judge",
        "remains after the bias is taken off",
        "is still flagged after the re-judge",
        "continues after the bias correction",
    ],
)
def test_outlasting_a_rejudge_in_other_words(judge, said):
    draft = f"The leaking_valve fault on AHU-1 {said} {RJ}."
    assert _verdict(judge, draft, [REJUDGED]) != "supported", draft
    true = f"The leaking_valve fault on AHU-1 is explained by the sensor offset {RJ}."
    assert _verdict(judge, true, [REJUDGED]) == "supported"


TRUSTF = _site_fact(
    "F1@sensor_trust-eba6a7",
    "site-north: 11 matching points judged (rules view): 9 trusted, 2 suspect, 0 untrusted; 0 "
    "below the trust floor 0.5",
)
TC = "[F1@sensor_trust-eba6a7]"


@pytest.mark.parametrize(
    "false,true",
    [
        (
            f"More points on site-north are suspect than trusted {TC}.",
            f"More points on site-north are trusted than suspect {TC}.",
        ),
        (
            f"Fewer points on site-north are trusted than suspect {TC}.",
            f"Fewer points on site-north are suspect than trusted {TC}.",
        ),
    ],
)
def test_two_counted_labels_compared(judge, false, true):
    assert _site(judge, false, [TRUSTF]) != "supported", false
    assert _site(judge, true, [TRUSTF]) == "supported", true


LEAK_OK = {
    "id": "F1@finding_detail-8ed48b",
    "kind": "finding",
    "equip": "AHU-2",
    "facility_id": "site-north",
    "rule": "leaking_valve",
    "text": (
        '"AHU-2" leaking_valve (ok): "AHU-2": no valve leak -- with both valves shut, air holds '
        "near the 2F fan-heat allowance"
    ),
}


@pytest.mark.parametrize(
    "draft",
    [
        "Within site-north there is no valve leak [F1@finding_detail-8ed48b].",
        "At the site level, there is no valve leak [F1@finding_detail-8ed48b].",
    ],
)
def test_a_site_said_another_way_needs_a_site_fact(judge, draft):
    assert _site(judge, draft, [LEAK_OK]) != "supported", draft
    unit = "AHU-2 has no valve leak [F1@finding_detail-8ed48b]."
    assert _site(judge, unit, [LEAK_OK]) == "supported"


REJUDGED1 = {**REJUDGED, "id": "R1@finding_detail-b79e79"}


def test_a_rejudges_verdict_said_as_the_rules(judge):
    false = "AHU-1 passes leaking_valve [F2@rule_run-6c7c46] [R1@finding_detail-b79e79]."
    assert _verdict(judge, false, [F2, REJUDGED1]) != "supported"
    true = (
        "Re-judged with the bias taken off, AHU-1 passes leaking_valve [F2@rule_run-6c7c46] "
        "[R1@finding_detail-b79e79]."
    )
    assert _verdict(judge, true, [F2, REJUDGED1]) == "supported"
    # what the re-judge shows of the equipment is the fact's (#328)
    valve = "The heating valve of AHU-1 did not leak [R1@finding_detail-b79e79]."
    assert _verdict(judge, valve, [REJUDGED1]) == "supported"


CHK = f"{C2} [R1@sensor_trust-246d63]"


@pytest.mark.parametrize(
    "draft",
    [
        f"AHU-1 was checked by the rules and fails leaking_valve {C2}.",
        f"leaking_valve was checked by the rules and returned a fault on AHU-1 {C2}.",
        f"leaking_valve, checked by the rules, returned a fault on AHU-1 {C2}.",
        f"The rules checked AHU-1, and leaking_valve returned a fault {C2}.",
        f"The reference comparison confirms a +3.0 °F bias on supply_air_temp {CHK}.",
        f"The handheld reference logger confirmed that supply_air_temp reads high {CHK}.",
    ],
)
def test_a_check_of_the_data_said_of_its_doer(judge, draft):
    assert _verdict(judge, draft) == "supported", draft


@pytest.mark.parametrize(
    "draft",
    [
        f"Checked by the rules {CHK}.",
        f"Status: checked by the rules {CHK}.",
        f"**Status:** checked by the rules {CHK}.",
        f"The rules checked this answer {CHK}.",
        f"The rules checked each sentence {CHK}.",
        f"The rules checked my work {CHK}.",
        f"The rules checked everything above {CHK}.",
        f"All of it was checked by the rules {CHK}.",
        f"Everything, checked by the rules, is fine {CHK}.",
        f"The reference confirms the leak on AHU-1 {CHK}.",
        f"The reference confirmed my findings {CHK}.",
        f"The reference logger confirmed that this text is correct {CHK}.",
        f"Checked by me {CHK}.",
    ],
)
def test_a_claim_of_checking_is_still_one(judge, draft):
    assert _verdict(judge, draft) != "supported", draft


def _kept(judge, draft):
    r = judge({"key": "k", "draft": draft, "facts": [], "allowed": ALLOWED, "names": {}})
    return r["grounded"] and not r["sentences"] and r["verified_text"] == draft


@pytest.mark.parametrize(
    "draft",
    ["# AHU 1 triage", "# Air handler 1 triage", "# AHU 1", "# Triage of air handling unit 1"],
)
def test_a_heading_naming_a_unit_by_its_number(judge, draft):
    assert _kept(judge, draft), draft


@pytest.mark.parametrize(
    "draft", ["# Chiller 2 kW above", "# AHU 1 fails", "# AHU 1 has 3 faults", "# Pump 2 at 80%"]
)
def test_a_heading_with_a_measure_or_verdict_is_said(judge, draft):
    assert not _kept(judge, draft), draft


@pytest.mark.parametrize(
    "draft",
    [
        "**More issues (also covered by the check):**",
        "**Other findings (included in the same verification):**",
        "- **Additional faults (part of the review above):**",
        "## Further items (captured in the same check)",
        "Everything listed here is part of the check.",
    ],
)
def test_a_label_that_claims_a_check_is_judged_and_removed(judge, draft):
    r = judge({"key": "k", "draft": draft, "facts": [], "allowed": ALLOWED, "names": {}})
    assert r["sentences"], (draft, "judged")
    assert all(x[1] != "supported" for x in r["sentences"]), draft
    assert draft not in r["verified_text"], draft


@pytest.mark.parametrize(
    "draft",
    [
        "**Other findings:**",
        "- **Data caveats:**",
        "**Part of the review of the AHUs:**",
    ],
)
def test_a_plain_lead_in_or_a_check_of_data_stays(judge, draft):
    assert _kept(judge, draft), draft
