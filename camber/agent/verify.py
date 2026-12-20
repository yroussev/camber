"""Citation extraction + grounding verification for generated answers.

An answer is **grounded** when (a) every ``[id]`` it cites resolves to a real fact in the
:class:`~camber.agent.context.Context`, and (b) every claim it makes can be matched to a cited fact.
Requiring claim-*traceability* (rather than a citation token in the very same sentence) is what
lets a multi-sentence fact -- e.g. a recommendation whose ``[id]`` leads a paragraph of specifics --
stay grounded, while a fabricated figure the model invented is caught.

What a sentence must satisfy (0.112, #294, #328) -- precise rather than clever, and failing
closed. "Supported" means every word below that the sentence uses was matched against the facts
it cites; it does not mean the sentence is true, and a word outside these lists is not read:

- **figures** (``uncited-number``): each number must be one a cited fact states, with the same
  sign (``-45%`` is not ``45%``), the same unit when the sentence gives one (``%``, ``°F``,
  ``kWh``, hours, percentage points, ...), the same counted thing when the sentence names one
  (hours, samples, points, rules, faults, ...; for a percentage, what it is "of"), and the same
  role: a figure the fact gives as a threshold, limit, target, setpoint or tier (``OAT < 60°F``,
  ``above 20% min``, ``the 30% CV(RMSE) tier``) is not a result, and a result is not one
  (``the target is 55°F`` against a measured 55°F fails). A fact's figures are those its text
  states (outside quoted names: a number in a name from the data is not a figure) and its
  numeric ``value`` (with its ``unit``, when it has one), never the other numbers of its data;
  in a fact that lists several figures, a bare figure takes the unit or counted thing of its
  neighbour (``9 trusted, 2 suspect`` of ``11 points``; ``0.83 vs 0.35 in. w.c.``), and keeps
  the words next to it: a sentence giving it with the words of another figure of that list ("the
  cooling valve leaked on 86%" against ``HW-leak 86% / CHW-leak 0%``) fails (#332). Labels of a
  closed family -- the side (heating: heat, HW, hot water, HHW, reheat, preheat, steam, boiler;
  cooling: cool, CHW, chilled water, DX, refrigerant), the trust class (trusted, suspect,
  untrusted) and the G36 fault condition (FC10) -- are matched as such: a figure's label must be
  the fact's figure's, and where the fact tells its figures apart by a family the sentence must
  name one, or the figure fails ("the hot-water valve leaked on 60%" against ``HW-leak 0% /
  CHW-leak 60%``, "1 point is suspect" against ``1 untrusted; 1 below the trust floor``, "the
  valve leaked on 60%", #336). A bias "taken off" is the correction with its sign changed
  ("the +3.0 °F bias taken off" against "corrected ... by -3.0 °F"). A date, time or year
  ("the 2016 baseline") must be one a cited fact carries (in its text or in a date field); a list
  marker, a step and an ordinal are labels, not figures. A number written in words
  (``forty-six``, ``half``, ``one``) is a figure too. A derived number (a difference, sum or
  ratio of figures) is not supported unless a fact states it;
- **claims** (``unsupported-claim``):

  - **names**: an equipment, meter or facility the sentence names (an id with a digit or an
    underscore, a quoted name, the ``equip`` / ``facility_id`` / ``meter`` of a cited fact, or a
    facility id or registry name the caller passes) must be named by a cited fact. A name from
    the data shields its own words only when it is quoted or reads as a plain name: a name that
    itself states a figure, verdict or negation (``AHU-25 saves 777 kWh``) is read like any other
    words. A rule name must be one a cited fact names when the cited facts name a rule; tool and
    field names are not names of anything;
  - **point roles**: a point the sentence names (supply, return, mixed or outdoor air, the
    heating or cooling valve, a setpoint) must be one a cited fact is about or mentions;
  - **verdicts**: a verdict word (fault, fail, warn, ok, pass, passes, healthy, accurate, meets,
    significant, suspect, trusted, explained, persists, flat, ...) must be one a cited fact
    states, with the same polarity ("passes G14" against "does not meet G14" fails); so must an
    assurance word (verified, confirmed, clean, real, genuine, confident, certain, proven,
    guaranteed, reliable, within tolerance) or a denial (false, untrue, incorrect, wrong): those
    pass only where a cited fact uses them. A verdict word under "if", "until", "unless",
    "could" or "to" is not a claim; a cause or effect ("accounts for", "due to", "will clear")
    is the verdict "explained", hedged or not. A re-judged finding's first verdict only names
    the finding ("the leaking_valve fault"): it supports no "is still a fault", "stands",
    "remains valid" or "still holds" (#332, #336). "The least trusted" is a rank, not the
    verdict "trusted";
  - **directions**: a direction word (rose, fell, increased, saved, avoided, wastes, ...) must
    be one a cited fact uses, and "high" / "low" or "above" / "below" must not be the opposite
    of the cited facts' ("the figures above" is a place in the text, #336);
  - **negations, both ways**: a negation ("did not leak", "never moves", "without", "no
    <thing>") must be one a cited fact makes about the same thing (a fact that negates something
    else does not count), and a sentence must not state what a cited fact negates ("the valve
    leaks" against "no valve leak", "moves" against "never moves"); a closing "not" is never
    supported; a fact's "measured_fan_heat_f not set" is about that setting, so a sentence must
    name it ("no fan heat was set" fails, #336). A zero ("0 <things>", "no <things>", "none of
    them") is read with its own clause
    and the fact's with its own list item: the fact's zero must count the same thing, with its
    words and first verb in the sentence, and the sentence must not deny what its counted
    things are (#332);
  - **quantifiers and ranks**: "all" / "every" (and a completeness word: "complete", "whole",
    "entire") needs a fact that says all, every or 100% of the same noun, "most" one that says
    most or a share above half of it, or a count of it with that label (#340): a fact's word
    that quantifies something else ("6 results in all") supports no "every sensor" or "the
    complete answer"; a whole count ("all 11", "8 of the 8", "8 out of
    8", "the 11 points are all ...") a fact that says all of that many or gives the count again;
    "Issue 3" must be a rank a cited fact gives, when a cited fact gives ranks; a rank said as
    one ("the second issue", "#1") or a rank word ("worst", "top", "least trusted") one a cited
    fact gives, or its rank 1 ("best" and "most trusted" are not rank 1) (#332, #336);
  - **counted things** (#336): what a sentence says of a counted thing as a whole, none or a
    part -- with a quantifier before or after the noun ("all", "each", "every one of", "both",
    "N of the N", "N out of N", "the 8 hours ... all fall", "none of", "no", "not a single",
    "not one of", "zero", "neither", "nothing", "some", "most", "k of the N"), or with none
    ("the 11 points are trusted", "the flagged hours fall": all of them) -- must agree with
    what a cited fact says of the same thing: its count of that label ("9 trusted" of "11
    points"; "14 fault" for "no rule returned a fault", "fault-free"), or its count with that
    statement ("none of the 8 flagged hours falls in the window"; "outside" it is the rest of
    them). One thing is not two labels of one family ("both suspect points are trusted"). A
    cause named after its effect ("declined because of the untrusted input") is a cited fact's
    when one states it ("declined because an input scored below the trust floor ..."). Since
    #338: a verdict given to a whole set ("The 5 rules passed") needs every verdict count of
    the cited facts to be that verdict; a fact's count with no words of its own takes its
    clause's verb ("flagged 8 hours (32 of 37 judged samples)"); a share ("86.5% of", "at least
    half of", "the majority of") is compared as a share; "there are 8 X in Y" says 8 of them are
    in Y; "Faults: 0", "faults were not found", "there aren't any", "fault free" and "free of
    suspect points" are zeros; a bare count after "and" counts what the one before it counts;
    "a single" is one and "over 9" more than 9; "they are all trusted" or "all trusted" with no
    counted thing needs a cited fact counting all of them with that label;
  - **sets of items** (#338, #339): one rule for any claim about two or more equipment,
    points, meters or facilities no cited fact counts -- "both", "each", "every", "all", "the
    N", "the pair of", a definite or possessive plural opening its clause ("the AHUs", "fac-b's
    7 AHUs"), "each AHU's ...", "both" or "each" with no noun, a negated set ("neither A nor B",
    "neither AHU", "no AHU", "none of the AHUs") and names joined in any position (a colon,
    dash or table-cell lead-in too; "B doesn't either") -- read against the items it names or
    the cited facts are about: each item needs the cited facts about it to state the claim of
    it, its figures included (a figure the sentence gives another named item, or a list of one
    figure each, aside), with its own clause only; a negated set needs the negation stated of
    each; a cited fact saying otherwise of one item fails it; "both" or N needs that many, and
    no number at least two. A set form found but not read (a negated set not opening its
    clause, a set's figure with no cited fact about its items) fails closed. A saving's
    direction follows its sign ("avoided energy -3.1%" is an increase), and a trust class or
    verdict alone before a colon or in a table cell counts its figure ("Suspect: 0"). Since
    #340: names joined by a comma, "&", "/", "plus", "as well as", "along with", "like", "--"
    and "none of A, B and C" are sets, and so are a plural or a bare "Both" as a lead-in; "most
    AHUs" and "k of the N AHUs" are read item by item; a list of figures goes to its items in
    order (names, parts, or for "respectively" of unnamed items the citations), each with its
    own sign; a figure attached to a name ("x on A", "A (x)") must be a fact's about that name;
    "AHU-2 leaks" states the opposite of AHU-2's "no valve leak"; a reading's "high" / "low"
    needs a fact that states it; a table row is read with its header;
  - **since #341**: a sentence that says the text, or a part of it, was checked, verified,
    supported, validated or grounded is never supported, whatever it cites; a sentence that
    names a unit is read only against the cited facts about the units it names (a whole site's
    facts only for what it says of the site; one rule's, one date's likewise), and "only X",
    "X, not Y", "unlike Y" and two clauses about two units read each unit against its own facts;
    a stretch of time ("all year", "throughout 2025", "the whole of May") must lie within a cited
    fact's window, a quantifier needs the fact's qualifier of its noun, and coverage words need a
    coverage of 100%;
  - **since #342**: every sentence, cited or not, is screened for a claim of checking or support
    (short, as a status or a lead-in, by the writer, of the work by any noun, by its evidence or
    of the data unless a cited fact states it); a unit's id written another way ("AHU 1", "Air
    handler 1") is that unit's when one cited id fits; contrasts ("unlike Y", "but not Y", "(not
    Y)", "Not Y but X", "A's part, not B's") and clauses joined by "and", a comma or a dash read
    each unit against its own facts, clause by clause; a finding's "conditional on ... warn" and
    a summary of another rule's results give no verdict of it; a named point is read against its
    own facts; a site's verdict, negation or quantifier needs a fact about the whole site; figures
    of two dates or of "the third span" are read against the facts that carry them; more time,
    coverage and hour words are read (see CAPABILITY-REGISTRY.md).

Every region is judged (0.112, PLAN-CITE-EVAL B). The text is folded before it is read: NFKC per
character (superscripts, subscripts and fractions kept, so "ft²" stays), every hyphen and minus
sign (U+2010, U+2011, U+2012, U+2212, U+FE63, U+FF0D) as "-", and a dash between a letter and a
digit as "-" ("AHU–1" is AHU-1), in citation ids too (``[F1@x‑y]`` cites ``F1@x-y``). An HTML
comment's words are read like prose (only its ``<!--`` and ``-->`` marks are not), and a comment
whose sentences all fail goes with them. An HTML tag's attribute values that a reader or a later
reader of the text can be shown (``title``, ``alt``, ``aria-*``, ``data-*``, ``summary``,
``label``, ``placeholder``, ``content``, ``value``) are read with the sentence the tag is in; a
link's or image's address, a style or a class is not. A table's header row names its columns,
also when it holds a figure; a header that states something (a verb, a verdict, a negation, a
figure, a unit's, rule's or point's name) is judged as a claim with the citations of its rows,
and a cell is read with its column's header: "yes" says the header of the row's first cell
("| AHU-1 | yes |" under "Fails X" is "AHU-1 fails X"), "no" says it is not so ("AHU-1: not fails
X", read as the header's claim negated for that unit: supported only when a cited fact about
the unit states the negation, otherwise the row fails closed), and a cell without a figure is
said after its header ("Fails X: twice").

A sentence that cites a fact and names a unit, site or dataset as a slug ("irish-ahu"), or a
rule, that no fact of the session named fails closed (0112-cite10; ``issued`` of :func:`_judge`,
the session ledger's names); a rule named with a run's summary must be named by a cited fact;
a caveat, masked samples or a skipped rule must be said by a cited fact; and a sentence citing
only caveats, one of which hedges, must hedge too or say it is the caveat.

Citations count only in the visible text: one inside an HTML tag's attribute does not (a
comment's words are visible to the checker, so a citation in one does). ``[A, B]`` and ``[A; B]``
cite both ids (0.112).

:func:`check` enforces this. In ``strict`` mode it *repairs* the text -- dropping sentences that
fail and stripping unknown ``[id]`` tokens -- so a partly-hallucinated LLM answer degrades to its
grounded subset instead of misleading. The repaired text keeps the draft's lines: headings, blank
lines, list markers and list structure stay where they were, and only the failing sentences go
(0.112, #322, #328). In non-strict mode the same problems are recorded in ``flagged`` but the text
is left intact.

``require_cite_each_sentence=True`` (0.107, #194) is the stricter mode the RCx report's prose slots
use: every sentence must carry at least one ``[id]`` that resolves, and each claim it makes must
trace to a fact *that sentence* cites. A sentence that fails is flagged (``uncited-sentence``,
``uncited-number`` or ``unsupported-claim``) and, in ``strict`` mode, dropped. Without it, a
sentence's figures may trace to any fact the text cites, and only a sentence that cites a fact
itself has its names, verdicts, directions and negations checked (against the facts it cites).

Every line that makes a claim is judged, a heading, a bold line or a lead-in ending in a colon
included (0.112, #328). A heading or label that states nothing by those lists -- no citation,
figure, date, negation, assurance word, verb outside a relative clause or advice -- is not read
as a sentence (0112-cite12): it is structure (kept, no unit) when it only names a topic (``#
AHU-1 triage``, ``Findings:``, ``- **Chiller staging:**``, the title ``1. Sensor offset.`` that
a sentence follows) or is markup, a separator, a numbering, a greeting or a sign-off; any other
-- a heading with a verdict, negation, quantifier, direction or rank word (``## Points that
never move``), a short remark or label citing nothing (``That matches the claim.``, ``- AHU-1:
FAULT.``) -- is *not judged*: :func:`_judge` with ``unread`` (check_citations) lists it with
the reason ``not-judged``, never a pass, and :func:`_rebuild` leaves it out (a heading's line
becomes :data:`_NOT_CHECKED`, so the lines under it keep their section).
:func:`check` does not ask for them and keeps them unread. A ``NOTICE:`` line (``Notice:`` or
bold too) repeating one of the ``notices`` passed in (a server's own banners) is kept and not
judged either.

A fact's own text quoted word for word and cited with that fact's id is the server's words, and
supported as one sentence however many sentences, verdicts, negations or caveats it holds (#328
follow-up): it must open a line (after a list marker or a ``NOTICE:`` label) or a sentence, run
whole up to its citation, and be followed by nothing but a full stop, a space or the line's end.
A notice is a fact (``N1@...``), so a NOTICE line that repeats one and cites it is supported. A
quote with a word added, changed or left out, or citing another fact, is judged like any other
sentence (and words before it on the line are a sentence of their own).

A fact id may be context-qualified, ``[F1@ctx]`` (0.107, #194): the part after ``@`` names where the
fact lives (the RCx report uses ``summary``, ``appA``, ``appB`` and an issue's key), so ids from
several contexts can share one whitelist. Plain ``[F1]`` ids work as before.

Pure: regex + the fact whitelist, no LLM, no I/O.
"""

from __future__ import annotations

import calendar
import functools
import os
import re
import unicodedata
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

_ID = r"[A-Za-z]+\d+(?:@[A-Za-z0-9_\-]+)?"
#: a citation of one id: ``[F1]``, or context-qualified ``[F1@ctx]`` (0.107, #194); ``ctx`` is
#: letters, digits, ``_`` and ``-``
_CITE = re.compile(rf"\[({_ID})\]")
#: a citation of one id or of several, comma- or semicolon-separated: ``[F1, F2@x]`` (0.112)
_CITES = re.compile(rf"\[\s*({_ID}(?:\s*[,;]\s*{_ID})*)\s*\]")
_ID_SEP = re.compile(r"\s*[,;]\s*")
#: a fact id outside brackets (``(F1@x)``, as a result shows an id it does not cite): no claim
_FACT_ID = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]+\d+@[A-Za-z0-9_\-]+")
#: a sentence end: end-punctuation *followed by whitespace* -> never inside "5.16" or "Ch.5"
_SENT_END = re.compile(r"(?<=[.!?])[ \t]+")
#: a full stop that ends an abbreviation, not a sentence (#328): "vs.", "e.g.", "approx.", and
#: "in." after a figure or before "w.c." / "H2O"
_ABBREV = re.compile(r"(?:\b(?:vs|e\.g|i\.e|approx|incl|cf|ca|resp|fig|w\.c|w\.g)\.)\Z", re.I)
_INCH_BEFORE = re.compile(r"\d\s*in\.\Z", re.I)
_INCH_AFTER = re.compile(r"(?:w\.?\s?c\b|wc\b|wg\b|h2o\b)", re.I)
#: a list marker ("1.", "2)", "(3)", "-", "*", "•", ">") that starts a sentence: it is part of the
#: sentence that follows it, and its number is not a figure to trace (#314)
_MARKER = re.compile(r"(?:\(?\d{1,3}[.)]|[-*•>])(?=\s|\Z)")
#: a heading-shaped line: markdown ``#``, a short line ending in a colon, or a bold-only line
_HEADING = re.compile(r"\s*(?:#{1,6}\s+\S.*|[^.!?]{1,80}:|\*\*[^*]+\*\*:?)\s*")
_NOTICE = re.compile(r"\s*(?:[-*•>]\s+)?(?:\*\*)?NOTICE\s*:(?:\*\*)?\s*(.*?)\s*", re.I)
#: what may open a line before a quoted fact (#328): a list marker, a ``NOTICE:`` label (any case,
#: bold or not), or both
_QUOTE_LEAD = re.compile(
    r"\s*(?:(?:\(?\d{1,3}[.)]|[-*•>])\s+)?(?:\*\*)?(?:notice\s*:)?(?:\*\*)?\s*", re.I
)
#: a Markdown table's rule under its header row ("|---|:--:|")
_TABLE_RULE = re.compile(r"\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{0,}:?\s*\|?\s*")
#: an HTML tag (read as the attribute values it can show, :func:`_tag_said`), zero-width marks
#: and a markdown link's target (not read)
_TAG = re.compile(r"</?[A-Za-z][^<>]*>")
_INVISIBLE = re.compile("[​-‏⁠-⁤﻿­]")
_LINK = re.compile(r"(\[[^\[\]]*\])\([^()\s]*(?:\s+\"[^\"]*\")?\)")


@dataclass
class Grounded:
    """A verified answer: the (possibly repaired) text plus what it cites and whether it's
    grounded."""

    text: str
    cited: list = field(default_factory=list)  # ids cited AND present in context (order-stable)
    facts: list = field(default_factory=list)  # the resolved Fact objects (may be empty)
    grounded: bool = True  # no unknown cite AND every sentence supported
    flagged: list = field(default_factory=list)  # [{"reason", "text"[, "why"]}] problems found
    source: str = "llm"  # "llm" | "template"

    def as_dict(self) -> dict:
        d = asdict(self)
        d["facts"] = [f.as_dict() if hasattr(f, "as_dict") else f for f in self.facts]
        return d


def _visible(text: str) -> str:
    """``text`` as the checker reads it: folded (:func:`_fold`), an HTML comment's words without
    its marks, an HTML tag as the attribute values it can show (:func:`_tag_said`), without
    zero-width marks, markdown emphasis and link targets (a citation in a tag or a link's
    target does not count)."""
    s = _INVISIBLE.sub("", str(text or ""))
    s = _COMMENT_MARK.sub(" ", _fold(s))  # a comment's words are read like prose
    s = _TAG.sub(_tag_said, s)  # a tag's shown attribute values are read too
    return _LINK.sub(r"\1", s).replace("`", "").replace("**", "")


def extract_cites(text: str) -> list:
    """The ``[id]`` tokens cited in ``text``, in order, de-duplicated; ``[A, B]`` cites both."""
    seen, out = set(), []
    text = _fold(text or "")  # "[F1@x‑y]" with a non-breaking hyphen cites F1@x-y
    for m in _CITES.finditer(text or ""):
        for cid in _ID_SEP.split(m.group(1).strip()):
            if cid not in seen:
                seen.add(cid)
                out.append(cid)
    return out


_COMMENT_MARK = re.compile(r"<!--|-->")
_HYPHENS = dict.fromkeys(map(ord, "‐‑‒−﹣－"), "-")


def _fold(s: str) -> str:
    """``s`` folded before it is read: NFKC per character (superscripts, subscripts and
    fractions kept: "ft²" is no "ft2"), every hyphen and minus sign as "-", a dash between a
    letter and a digit as "-" ("AHU–1")."""
    if s.isascii():
        return s
    out = []
    for ch in s:
        if ord(ch) < 128:
            out.append(ch)
            continue
        if unicodedata.decomposition(ch).startswith(("<super>", "<sub>", "<fraction>")):
            out.append(ch)
        else:
            out.append(unicodedata.normalize("NFKC", ch))
    s = "".join(out).translate(_HYPHENS)
    return re.sub(r"(?<=[A-Za-z])[–—](?=\d)", "-", s)


_YES_CELL = re.compile(r"(?:yes|y|true|x|✓|✔️?|✅|☑️?)", re.I)
_NO_CELL = re.compile(r"(?:no|n|false|✗|✘|❌)", re.I)


def _header_negated(head: str) -> str:
    """(round 11) A header's claim denied at its verb: "baseline passes G14" -> "baseline does
    not pass G14", "is suspect" -> "is not suspect"; "not <header>" when it has no verb."""
    words = head.split()
    for i, w in enumerate(words):
        low = w.lower()
        if low in ("is", "are", "was", "were"):
            return " ".join([*words[: i + 1], "not", *words[i + 1 :]])
        if low in ("has", "have"):
            return " ".join([*words[:i], "does not have", *words[i + 1 :]])
        if low in _STATING or low in _VERDICT:
            base = re.sub(r"(?:(?<=ss)|(?<=sh)|(?<=ch)|(?<=x))es$|s$", "", low)
            if base == low and not low.endswith("s"):
                continue  # "fault", "ok": a verdict word, not a verb
            return " ".join([*words[:i], "does not", base, *words[i + 1 :]])
    return f"not {head}"


def _cell_said(first: str, head: str, cell: str):
    """A table cell read with its column's header, when the header states something (any
    header, for a "yes" or "no" cell: "| AHU-1 | yes |" under "Agrees with its reference"): a "yes"
    cell says the header of the row's first cell ("AHU-1 fails X"), a "no" cell says it is not
    so ("AHU-1: not fails X": the header's claim negated for that unit, supported only when a
    cited fact about the unit states the negation, so a "no" the checker cannot read fails
    closed), any other cell without a figure is said after the header ("Fails X: twice"); None
    when the header states nothing (it is a column's name) or the cell has a figure (read as
    before, with its column's name, #340)."""
    bare = _CITES.sub(" ", cell).strip().rstrip(".").strip()
    ids = " ".join(m.group(0) for m in _CITES.finditer(cell))
    # (round 11) "Yes: R2 0.81" / "No: R2 0.62, CV(RMSE) 38.1%": the answer, then its details
    detail = re.fullmatch(r"(yes|no)\s*[:;,(\u2013\u2014-]\s*(.+?)\)?", bare, re.I)
    if detail is not None and not _states_nothing(head.rstrip("?")):
        low = head.rstrip("?").strip()
        low = low[:1].lower() + low[1:] if low[:1].isupper() and not _UNIT_ID.match(low) else low
        what = detail.group(2).strip()
        if detail.group(1).lower() == "yes":
            return f"{first} {low}, {what} {ids}".strip()
        return f"{first}: {_header_negated(low)}, {what} {ids}".strip()
    yes_no = _YES_CELL.fullmatch(bare) or _NO_CELL.fullmatch(bare)
    if (
        not yes_no  # (0112-cite10) a yes or no says its column's header, whatever it is
        and _states_nothing(head)
        and not re.search(r"\d|_", head)
        and not _checking_claim(head)
    ):
        return None  # a column's name ("Result", "Status"); a name or a figure in it is a claim
    low = (
        head[:1].lower() + head[1:]
        if head[:1].isupper() and not _UNIT_ID.match(head.split()[0])
        else head
    )
    if _YES_CELL.fullmatch(bare):
        return f"{first} {low} {ids}".strip()
    if _NO_CELL.fullmatch(bare):
        return f"{first}: not {low} {ids}".strip()
    if re.search(r"\d", bare):
        return None
    return f"{head}: {cell}"


#: the attribute values of an HTML tag that are shown to a reader (or to whatever reads the text
#: next): read with the sentence the tag is in; an address, a style or a class is not
_SHOWN_ATTR = re.compile(
    r"""(?<![\w-])(title|alt|aria-[\w-]+|data-[\w-]+|summary|label|placeholder|content|value)"""
    r"""\s*=\s*("[^"]*"|'[^']*'|[^\s"'<>=`]+)""",
    re.I,
)


def _tag_said(m) -> str:
    """An HTML tag (a match of :data:`_TAG`) as the checker reads it: the values of its shown
    attributes (:data:`_SHOWN_ATTR`), without citations (one in a tag does not count), or a
    space."""
    vals = [v[1:-1] if v[:1] in "\"'" else v for _k, v in _SHOWN_ATTR.findall(m.group(0))]
    vals = [" ".join(_CITES.sub(" ", v).split()) for v in vals]
    said = " ".join(v for v in vals if v)
    return f" {said} " if said else " "


# --------------------------------------------------------------------------- segments


@dataclass(frozen=True)
class _Seg:
    start: int
    end: int
    #: "sentence" (judged) | "quote" (a fact's own text) | "heading" (structure: kept, no unit)
    #: | "notice" (kept) | "unread" (text that could state something and is not read: a
    #: heading or a label, reported not_judged by check_citations)
    kind: str
    header: tuple = ()  # (a table row's, #340) its table's header cells
    #: a table's header row that states something: the citations of its table's rows, which
    #: it is judged with
    table_cites: tuple = ()
    what: str = ""  # (an "unread" one's) "heading" or "label"


def _ends(text: str, a: int, b: int) -> list:
    """The sentence ends in ``text[a:b]`` as ``(end of sentence, start of the next)``: a full
    stop, ``!`` or ``?`` before whitespace, not after an abbreviation (#328)."""
    out = []
    for m in _SENT_END.finditer(text, a, b):
        head = text[max(a, m.start() - 12) : m.start()]
        if _ABBREV.search(head) or (
            head.lower().endswith("in.")
            and (_INCH_BEFORE.search(head) or _INCH_AFTER.match(text, m.end(), b))
        ):
            continue
        out.append((m.start(), m.end()))
    return out


def _unquoted(text: str) -> str:
    """``text`` with each quoted name blanked (same length), so no sentence ends inside one: a
    name from the data may hold ". " (#328)."""
    return _QUOTED.sub(lambda m: '"' + "x" * (len(m.group(0)) - 2) + '"', text)


def _split_sentences(text: str) -> list:
    """``text`` (a fact's) cut into sentences: at each sentence end and line break, never inside
    a quoted name."""
    out = []
    for line in str(text or "").split("\n"):
        cut = 0
        for a, b in _ends(_unquoted(line), 0, len(line)):
            out.append(line[cut:a])
            cut = b
        out.append(line[cut:])
    return [s for s in out if s.strip()]


def _quoted_rx(fact_text: str):
    """A pattern for ``fact_text`` at the end of a string, any run of whitespace standing for
    any other (None for an empty text). Whole sentences of it in a row match too ("A. B." of
    "A. B. C"), longest first (#332): each is the server's words."""
    sents = [s.split() for s in _split_sentences(str(fact_text or ""))][:40]
    sents = [s for s in sents if s]
    if not sents:
        return None
    runs = []
    for i in range(len(sents)):
        for j in range(i, len(sents)):
            words = [w for s in sents[i : j + 1] for w in s]
            last = re.escape(words[-1].rstrip(".")) + r"\.?"
            runs.append((len(words), r"\s+".join([*map(re.escape, words[:-1]), last])))
    alts = [r for _n, r in sorted(runs, key=lambda x: -x[0])]
    return re.compile("(?:" + "|".join(alts) + r")\s*\Z")


def _quotes(text: str, masked: str, s0: int, e0: int, quotes: dict) -> list:
    """The spans ``(start, end)`` of one line ``text[s0:e0]`` that quote a fact word for word
    and cite it (#328 follow-up): a fact's whole text followed by a citation that names that
    fact's id, opening the line (after a list marker or a ``NOTICE:`` label) or a sentence, and
    with nothing after the citation (and a full stop) but a space or the line's end. The span
    runs from the line's start, or the quote's, to the end of its citation."""
    out: list = []
    floor = s0
    for m in _CITES.finditer(masked, s0, e0):
        ids = _ID_SEP.split(m.group(1).strip())
        end = m.end() + (1 if masked[m.end() : m.end() + 1] == "." else 0)
        if end < e0 and masked[end] not in " \t":
            continue
        best = None
        for fid in ids:
            rx = quotes.get(fid)
            q = rx.search(text, floor, m.start()) if rx is not None else None
            if q is not None and (best is None or q.start() < best):
                best = q.start()
        if best is None:
            continue
        lead = text[floor:best]
        if floor == s0 and _QUOTE_LEAD.fullmatch(lead):
            start = s0
        elif text[best - 1] in " \t" and text[s0:best].rstrip()[-1:] in (".", "!", "?", "]"):
            start = best
        else:
            continue
        out.append((start, end))
        floor = end
    return out


def _segments(text: str, notices=(), quotes=None) -> list:
    """The sentences, headings, known notices and quoted facts of ``text``, as spans of it, in
    order. Lines are split at sentence ends, never inside a quoted fact (``quotes`` maps a fact
    id to a pattern of its text, :func:`_quoted_rx`) or an HTML tag; an HTML comment's words are
    split and judged like prose (only its marks are blanked), and hyphens are folded (the same
    length) so that a citation with a non-breaking hyphen is one."""
    text = text or ""
    masked = _COMMENT_MARK.sub(lambda m: " " * len(m.group(0)), text.translate(_HYPHENS))
    # no sentence end inside a tag: its attribute values are read with the sentence it is in
    masked = _TAG.sub(lambda m: re.sub(r"\s", "x", m.group(0)), masked)
    masked = "\n".join(_unquoted(line) for line in masked.split("\n"))
    known = {" ".join(str(n).split()) for n in notices or ()}
    out: list = []
    pos = 0
    lines = masked.split("\n")
    header: tuple = ()
    for idx, line in enumerate(lines):
        ls = pos
        pos += len(line) + 1
        if not line.strip().startswith("|"):
            header = ()
        if not line.strip():
            continue
        s0 = ls + (len(line) - len(line.lstrip()))
        e0 = ls + len(line.rstrip())
        if (
            line.strip().startswith("|")
            and idx + 1 < len(lines)
            and _TABLE_RULE.fullmatch(lines[idx + 1])
            and not _CITES.search(masked[s0:e0])
        ):
            # a header row names its columns, also with a figure in it: each row reads it
            header = tuple(_visible(c).strip() for c in text[s0:e0].strip().strip("|").split("|"))
            # (round 11) a column that asks ("Baseline passes G14?") states nothing: its rows'
            # answers say it, each of its own unit
            said = " ".join(c for c in header if c and not c.endswith("?"))
            if re.search(r"\d|_", said) or not _states_nothing(said):
                # a header that states something, or names a unit, is a claim of the table:
                # judged with the citations of its rows
                rows, j = [], idx + 2
                while j < len(lines) and lines[j].strip().startswith("|"):
                    rows.append(j)
                    j += 1
                at = sum(len(x) + 1 for x in lines[: idx + 2])
                cites = []
                for j in rows:
                    cites += extract_cites(text[at : at + len(lines[j])])
                    at += len(lines[j]) + 1
                out.append(_Seg(s0, e0, "sentence", (), tuple(dict.fromkeys(cites))))
                continue
            out.append(_Seg(s0, e0, "heading"))  # a table's header row names its columns (#340)
            continue
        if header and _TABLE_RULE.fullmatch(line):
            out.append(_Seg(s0, e0, "heading"))
            continue
        m = _NOTICE.fullmatch(text[ls : ls + len(line)])
        if m is not None and " ".join(m.group(1).split()) in known:
            out.append(_Seg(s0, e0, "notice"))
            continue
        if _HEADING.fullmatch(line) and _is_heading(text[s0:e0]):
            # (not judged) a heading is structure only when it names a topic; one with a
            # verdict, negation, quantifier, direction or rank word says it of what follows
            unread = not _topic_only(text[s0:e0])
            out.append(_Seg(s0, e0, "unread" if unread else "heading", what="heading"))
            continue
        if _HEADING.fullmatch(line) and _unheaded(text[s0:e0]) == _NOT_CHECKED:
            out.append(_Seg(s0, e0, "heading"))  # the mark of a heading left out (not judged)
            continue
        quoted = _quotes(text, masked, s0, e0, quotes) if quotes else []
        ends = _ends(masked, s0, e0)
        if quoted:  # a quoted fact is one piece: no end inside it, one at each side of it
            ends = [(a, b) for a, b in ends if not any(q0 <= a < q1 for q0, q1 in quoted)]
            for q0, q1 in quoted:
                pe = len(text[:q0].rstrip())
                if q0 > s0 and all(a != pe for a, _ in ends):
                    ends.append((pe, q0))
                nxt = q1 + len(text[q1:e0]) - len(text[q1:e0].lstrip())
                if q1 < e0:
                    ends.append((q1, nxt))
            ends.sort()
        starts = {q0 for q0, _ in quoted}
        spans, cut = [], s0
        for a, b in ends:
            spans.append((cut, a))
            cut = b
        spans.append((cut, e0))
        spans = [(a, b) for a, b in spans if a < b]
        merged: list = []
        lead = None
        for a, b in spans:
            piece = text[a:b]
            if _MARKER.fullmatch(piece):  # "1." alone: it belongs to the next sentence
                lead = a if lead is None else lead
                continue
            if merged and lead is None and _CITES.sub("", piece).strip(" \t.;,") == "":
                merged[-1][1] = b  # "... saves 77%. [F1]": the citation is that sentence's
                continue
            merged.append([a if lead is None else lead, b])
            lead = None
        if lead is not None:
            merged.append([lead, e0])
        for i, (a, b) in enumerate(merged):
            # a short label that states nothing ("1. Sensor offset.") is not judged: structure
            # when it is no more than markup, a greeting or a lead-in naming a topic ("- **Data
            # caveats:**"), otherwise text that is not read ("unread": reported not_judged)
            what = ""
            if a in starts:
                kind = "quote"
            elif _checking_claim(text[a:b]):
                kind = "sentence"  # (#344) a label that claims a check is judged, never structure
            elif not _is_label(text[a:b]):
                kind = "sentence"
            elif _bare(text[a:b], i == 0 < len(merged) - 1 and line.lstrip()[:1] != "|"):
                kind = "heading"
            else:
                kind, what = "unread", "label"
                a, b = _cell_span(text, a, b, s0, e0)
            out.append(_Seg(a, b, kind, header if kind == "sentence" else (), what=what))
    return out


#: what ``verified_text`` shows in place of a heading it left out because it is not judged: a
#: heading that states something says it of the lines under it, so they keep their section
_NOT_CHECKED = "(heading not checked)"
#: a greeting or a sign-off, alone on its line ("Hello,", "Best regards", "Dear [Owner],")
_GREETING = re.compile(
    r"(?:(?:hi|hello|hey|dear|good\s+(?:morning|afternoon|evening))(?:\s+(?:all|team|everyone|"
    r"folks|there|\[[^\[\]]{1,30}\]|[A-Z][a-z]{1,20})){0,3}|(?:best|kind|warm)?\s*regards|best|"
    r"cheers|thanks|thank\s+you|sincerely|many\s+thanks)\s*[,.!]?",
    re.I,
)
#: a numbering alone ("Q1.", "Step 2:"): a list marker in words
_NUMBERING = re.compile(r"(?:q|step|part|section)\s*\d{1,3}[.:)]?", re.I)
#: words that make a heading say something of the lines under it (not judged): a quantifier,
#: a rank or "only"; verdict, direction, polar and negation words are read from their lists
_HEADING_SAYS = frozenset("all every each both none no only most majority any".split())
#: a direction word that is the name of a topic in a heading ("## Savings claim check")
_TOPIC_NOUNS = frozenset("saving savings".split())
#: what makes a label a sentence rather than a title: a pronoun or a contraction ("They're
#: identical.", "That matches the claim.")
_LABEL_SAYS = re.compile(
    r"(?<![\w'’])(?:it|its|they|them|their|this|that|these|those|there|here|i|we|you|he|she)"
    r"(?![\w'’])|['’](?:s|re|m|d|ll|ve|t)\b|n['’]t\b",
    re.I,
)


def _unheaded(line: str) -> str:
    """A heading's or a label's words without its markup: ``#``, emphasis, list markers and a
    closing colon."""
    body = _visible(line).strip().lstrip("#").strip().strip("*_").strip()
    return _unlisted(body).strip().strip("*_").strip().rstrip(":").strip()


def _topic_only(line: str) -> bool:
    """(not judged) Whether a heading that states nothing (:func:`_is_heading`) only names a
    topic ("## Sensor trust", "**AHU-1 details**", "Here's the Slack message:"), so that it is
    structure; a heading with a verdict, negation, quantifier, direction, polar or rank word
    ("**Flat-lined points that were still rated trusted**", "## Points that never move",
    "**What is not fine**") says it of the lines under it and is not judged."""
    body = _unheaded(line)
    if not body or body == _NOT_CHECKED:
        return True
    # a name says nothing of itself: "AHU__healthy", "RTU__d3_stuck_000", "AHU-1", a quoted one
    named = re.sub(r"\S*_\S*|\S*[A-Za-z]-?\d\S*", " ", _QUOTED.sub(" ", body))
    words = [w.lower() for w in re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)?", named)]
    for i, w in enumerate(words):
        if w in _TOPIC_NOUNS or any(x in _HYPO for x in words[:i]):
            continue  # "## Savings claim check"; "How far the inputs can be trusted:" asks
        if (
            w in _VERDICT
            or w in _DIRECTION
            or w in _POLAR
            or w in _NEG
            or _negates(w)
            or w in _HEADING_SAYS
            or w in _SUPERLATIVE
            or w in _SEVERE
        ):
            return False
    return True


def _bare(piece: str, title: bool = False) -> bool:
    """(not judged) Whether a label (:func:`_is_label`) is structure: no letter or digit (a
    separator, a lone table pipe), a greeting or a sign-off, a numbering ("Q1."), or one that
    only names a topic (:func:`_topic_only`, no pronoun or contraction) and is a lead-in ending
    in a colon ("- **Chiller staging:**") or, with ``title``, the title of a list item that a
    sentence follows on its line ("1. Sensor offset. The supply-air sensor ...")."""
    vis = _visible(piece).strip()
    if not re.search(r"[A-Za-z0-9]", vis):
        return True
    body = _unlisted(vis).strip().strip("*_").strip()
    if _GREETING.fullmatch(body) or _NUMBERING.fullmatch(body):
        return True
    lead = body.rstrip().rstrip("*_").rstrip()
    words = lead.rstrip(".:").rstrip("*_").rstrip().split()
    if lead.endswith(":"):
        short = len(words) <= 6
    else:  # a title: a few words, no figure, no lead-in of its own ("AHU-1: Fully covered.")
        short = title and len(words) <= 4 and ":" not in lead
    # a step's number is a list marker in words ("- **Stop 1, "PLANT__left_on":**"); any other
    # figure is a claim
    bare = re.sub(r"(?<![\w-])(?:q|step|stop|part|section)\s*\d{1,3}\b", " ", lead, flags=re.I)
    if (
        not short
        or (title and _LABEL_SAYS.search(lead))
        or re.search(r"\d", _QUOTED.sub(" ", bare))
    ):
        return False
    return _topic_only(lead)


def _cell_span(text: str, a: int, b: int, s0: int, e0: int) -> tuple:
    """A piece of a table row (``text[s0:e0]``) without the cell pipes at its ends, so that
    leaving it out keeps the row's cells; a whole row or a piece of prose is as it is."""
    if (a, b) == (s0, e0) or not text[s0:e0].lstrip().startswith("|"):
        return a, b
    while a < b and text[a] in "| \t":
        a += 1
    while b > a and text[b - 1] in "| \t":
        b -= 1
    return a, b


#: the things a table column may count ("| Faults |", "| Points |"): its figure is that many
_COUNT_HEADERS = frozenset(
    "point rule fault warn info ok finding sample equipment meter gap issue result sensor check "
    "span alarm event reading row zone building facility".split()
)


def _table_text(row: str, header: tuple) -> str:
    """A table row read with its header (#340): each figure cell with its column's name, a count
    before its label ("| AHU-1 | 1 |" under "Faults": "AHU-1: 1 Faults"), any other figure after
    its column's name and with the row's first cell ("| A | -15.6% |" under "Avoided energy": "A:
    Avoided energy -15.6% on A"). A row whose cells do not match the header is read as it is."""
    cells = [c.strip() for c in row.strip().strip("|").split("|")]
    if len(cells) != len(header) or len(cells) < 2 or not cells[0] or re.match(r"\d", cells[0]):
        return row  # "| 5 of 5 | passed |": a count and its verdict, read as it is
    first, parts = cells[0], []
    one = not re.search(r",|\band\b|&|/", first)  # "| A, B | ... |": a list of them
    # (round 11) a header's year ("2017 avoided energy") is the header row's claim, judged with
    # all its rows' citations: a row reads the column without it, so a cell citing the baseline
    # fit is not asked for the reporting year
    header = tuple(
        h
        if h.endswith("?")  # a column that asks is judged in its rows only, its year too
        else " ".join(re.sub(r"(?<![\w.\-])(?:19|20)\d\d(?![\w.\-%])", " ", h).split())
        for h in header
    )
    for head, cell in zip(header[1:], cells[1:]):
        if head:
            said = _cell_said(first, head, cell)
            if said is not None:
                parts.append(said)
                continue
        if not re.search(r"\d", _CITES.sub(" ", cell)) or not head:
            parts.append(cell)
            continue
        if re.search(r"\]\s*[^\s\[\]|][^\[\]]*\[", cell):
            # (round 11) a cell of its own parts, each citing its facts ("Baseline fails G14
            # (R2 0.62) [F2]; avoided energy -15.8% [F3]"): read as it is, the header row's
            # claim judged with its rows' citations apart
            parts.append(cell)
            continue
        words = re.findall(r"[a-z]+", head.lower())
        counts = len(words) <= 2 and any(
            _FAMILY.get(w) or _counted(w) in _COUNT_HEADERS or w in _TRUST_CLASSES for w in words
        )
        parts.append(
            f"{cell} {head}" if counts else f"{head} {cell}" + (f" on {first}" if one else "")
        )
    return f"{first}: " + ", ".join(p for p in parts if p)


#: verbs and auxiliaries that make a heading-shaped line a statement (#328)
_STATING = frozenset(
    (
        "is are was were be been being am has have had do does did will would shall should can "
        "could may might must need needs needed require requires required leaks leaked reads "
        "moves moved drifts drifted hunts hunted cycles cycled runs ran stays stayed exceeds "
        "exceeded shows showed found finds fixed replaced works worked passes passed fails "
        "failed meets met rose fell increased decreased dropped reduced saved avoided wasted "
        "wastes saves reduces rises falls grew grows costs means indicates indicated suggests "
        "suggested confirms confirmed verified proves proved"
    ).split()
)
#: an imperative that opens a line of advice ("Replace the valve"); the ones that are nouns too
#: ("Reset gap", "Check 2") only before a determiner or a name
_ADVICE = frozenset(
    (
        "replace repair fix inspect recalibrate calibrate verify investigate retune swap "
        "install remove schedule confirm"
    ).split()
)
_ADVICE_OR_NOUN = frozenset(
    (
        "check test adjust reset tune clean review trend measure log stop start open close "
        "lower raise increase decrease cut change"
    ).split()
)
_DETERMINERS = frozenset(
    "the a an its their this that these those all each every both it them his her".split()
)
_RELATIVE = frozenset("that which who whose where".split())
_QUESTION = frozenset("how what which why where when who whether".split())


def _is_heading(line: str) -> bool:
    """A heading line that states nothing (#328): no citation, figure, date, negation or
    verdict, no verb outside a relative clause ("## Points that never move" is a heading), and
    no advice ("**Replace the valve now**" is not)."""
    vis = _visible(line)
    if _CITES.search(vis) or _checking_claim(vis):
        return False  # (#342) "Checked:", "**All supported**": a claim of checking is judged
    body = vis.strip().lstrip("#").strip().strip("*").strip()
    body = _unlisted(body).rstrip(":").strip()
    if not body:
        return True
    if body[-1] in ".!?" and len(body.split()) > 1:
        return False  # a whole sentence
    words = [w.lower() for w in re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)?", body)]
    if words and words[0] in _QUESTION:
        return True  # "How far the inputs can be trusted:" asks, it does not state
    return _states_nothing(body)


def _states_nothing(body: str) -> bool:
    """Whether a heading's or a label's ``body`` makes no claim (see :func:`_is_heading`)."""
    whole = body
    # names say nothing: "RTU__d3_stuck_000" states no claim
    body = re.sub(r"\S*_\S*|\S*[A-Za-z]\d\S*", " ", _QUOTED.sub(" ", body)).strip() or body
    parts = [p.strip() for p in re.split(r":", body) if p.strip()]
    for part in parts:
        tokens = part.split()
        words = [w.lower() for w in re.findall(r"[A-Za-z]+(?:['’][A-Za-z]+)?", part)]
        if len(words) > 1 and len(tokens) > 1:
            second = tokens[1].strip("\"'*").lower()
            named = "_" in tokens[1] or any(c.isdigit() for c in tokens[1])
            if words[0] in _ADVICE or (
                words[0] in _ADVICE_OR_NOUN and (second in _DETERMINERS or named)
            ):
                return False
        # a relative clause names what the heading is about ("Points that never move"): drop
        # its pronoun, its negation and its verb
        kept, skip = [], 0
        for w in words:
            if w in _RELATIVE:
                skip = 1
                continue
            if skip and (w in _NEG or _negates(w)):
                continue
            if skip:
                skip = 0
                continue
            kept.append(w)
        if any(w in _STATING or w in _NEG or _negates(w) for w in kept):
            return False
        if any(_VERDICT.get(w) in _ASSURANCE for w in kept):
            return False
    # (#344) a unit spelled with its number apart ("AHU 1", "Air handler 1", "air handling unit
    # 1") names it, as "AHU-1" does: its number is no figure
    p = _parse(_UNIT_SPELLED.sub("unit_name", whole), ())
    return not (p.qty or p.dates or p.times)


#: (#344) an equipment word, then its number alone (not a measure: "Chiller 2 kW" is one)
_UNIT_SPELLED = re.compile(
    r"\b(?:AHU|RTU|VAV|FCU|MAU|DOAS|air[ -]handl(?:er|ing\s+unit)|rooftop\s+unit|chiller|"
    r"boiler|pump|fan\s+coil(?:\s+unit)?|unit)\s+#?\d{1,3}\b(?![.,]\d|\s*(?:%|°|(?:k?w|kwh|mwh|btu|cfm|gpm|psi|psig|pa|hp|tons?|hz|rpm|f|c|in|ft|"
    r"inwc|degrees?|percent|hours?|h|days?|samples?|points?|faults?|warns?|times?)\b))",
    re.I,
)


def _is_label(sentence: str) -> bool:
    """A short list label that cites nothing and states nothing ("1. Sensor offset.")."""
    vis = _visible(sentence)
    if _CITES.search(vis) or _FACT_ID.search(vis) or _checking_claim(vis):
        return False  # (#342) "I reviewed each rule result.": a claim of checking is judged
    body = _unlisted(vis.strip()).strip().rstrip(".:").strip()
    if not body or len(body.split()) > 8 or re.search(r"[.!?;]", body):
        return False
    return _states_nothing(body)


def _sentences(text: str, notices=()) -> list:
    """The sentences of ``text`` that are judged, in order (headings and known notices are not)."""
    return [text[s.start : s.end] for s in _segments(text, notices) if s.kind == "sentence"]


def _unlisted(sentence: str) -> str:
    """``sentence`` without its leading list markers."""
    while True:
        m = _MARKER.match(sentence)
        if m is None:
            return sentence
        sentence = sentence[m.end() :].lstrip()


# --------------------------------------------------------------------------- vocabulary


def _words(spec: str, value) -> dict:
    return dict.fromkeys(spec.split(), value)


#: words that present a figure as someone's claim, not a measured result
_CLAIM_WORDS = frozenset(
    "claim claims claimed claiming promised promises projected projects proposed quoted".split()
)
_NEG = frozenset("not no never none nothing neither nor without cannot nobody".split())
#: a verdict word -> its class
_VERDICT = {
    **_words("fault faults faulted faulty fail fails failed failing failure failures", "fault"),
    **_words("warn warns warning warnings", "warn"),
    **_words("suspect suspects", "suspect"),
    **_words(
        "ok pass passes passed passing healthy correctly properly normal normally accurate "
        "accurately fine",
        "ok",
    ),
    **_words("meet meets met compliant complies acceptable", "meets"),
    "info": "info",
    **_words("significant significantly", "significant"),
    "insignificant": "insignificant",
    **_words("explained explains", "explained"),
    **_words("persists persist persisted persisting stands upheld", "persists"),
    "worse": "worse",
    "flat": "flat",
    "trusted": "trusted",
    "untrusted": "untrusted",
    # assurance words (#328): never inferred, so a cited fact must use them itself
    **_words("verified verification", "verified"),
    **_words("confirmed confirms", "confirmed"),
    **_words("clean cleanly", "clean"),
    **_words("real genuine", "real"),
    **_words("confident confidence confidently", "confidence"),
    **_words("certain certainly certainty definitely sure surely", "certain"),
    **_words("proven proved proves", "proven"),
    **_words("guaranteed guarantee guarantees", "guaranteed"),
    **_words("reliable reliably", "reliable"),
    "tolerance": "tolerance",
    # a frame that denies what it frames (#332): "it is false that ...", "... is wrong"
    **_words(
        "false falsely untrue incorrect incorrectly wrong wrongly mistaken inaccurate erroneous",
        "false",
    ),
    "true": "true",
}
_ASSURANCE = frozenset(
    "verified confirmed clean real confidence certain proven guaranteed reliable tolerance false "
    "true".split()
)
#: a cause or an effect claimed (#332): "accounts for the gap", "will clear this warn", "about the
#: same size as the gap" read as the verdict "explained", which only a cited fact can give
_CAUSAL = (
    ("accounts", "for"),
    ("account", "for"),
    ("accounted", "for"),
    ("due", "to"),
    ("caused", "by"),
    ("because", "of"),
    ("attributable", "to"),
    ("responsible", "for"),
    ("results", "from"),
    ("same", "size"),
    ("same", "magnitude"),
    ("comparable", "to"),
    ("consistent", "with"),
    ("will", "clear"),
    ("will", "fix"),
    ("will", "resolve"),
    ("will", "remove"),
    ("will", "eliminate"),
    ("would", "clear"),
    ("would", "fix"),
    ("would", "resolve"),
    ("would", "remove"),
    ("would", "eliminate"),
)
#: a rank stated as a word (#332): "the worst finding", "the top issue"; what it is said of
#: must be what a cited fact says it of ("worst: HW (heating) coil"), or a cited fact's rank 1
_SUPERLATIVE = frozenset("worst best top biggest largest severest".split())
#: a rank word that names the other end of a worst-first list: a cited fact's rank 1 is no
#: support for it (#336)
_BEST = frozenset({"best", "most trusted"})
_SEVERE = frozenset("severe serious significant important critical urgent".split())
#: words of a zero's sentence that say nothing of what is counted ("No faults were found")
_GENERIC = frozenset(
    "find return report list show give record see observ detect run result there total overall "
    "also only rais produc generat".split()
)
#: words naming a share itself, not what it is a share of ("the CHW-leak share is 0%")
_SHARE_WORDS = frozenset("shar fraction proportion percentag percent portion rat".split())
#: a time noun after "same" / "other": "on other days than", "on the same days as" (#332)
_WHEN_NOUNS = frozenset(
    "day days date dates hour hours period periods time times week weeks".split()
)
#: a negated verdict reads as this one ("does not meet" = fails, "not trusted" = untrusted)
_FLIP = {
    "ok": "fault",
    "meets": "fault",
    "fault": "ok",
    "warn": "ok",
    # a trust class negated is either of the other two (#339): "not trusted" is suspect or
    # untrusted, so a cited fact giving either supports it
    "suspect": "not suspect",
    "significant": "insignificant",
    "insignificant": "significant",
    "trusted": "not trusted",
    "untrusted": "not untrusted",
    "explained": "persists",
    "persists": "explained",
}
#: a structured verdict (a fact's ``value``, ``verdict`` or ``severity``) -> its class
_VALUE_VERDICT = {
    **_words("fault fail failed", "fault"),
    **_words("warn warning", "warn"),
    **_words("ok pass passed", "ok"),
    "info": "info",
    "suspect": "suspect",
    "trusted": "trusted",
    "untrusted": "untrusted",
    "explained": "explained",
    "persists": "persists",
    "worse": "worse",
    "flat": "flat",
}
#: a direction word -> its class
_DIRECTION = {
    **_words(
        "rose rise rises risen rising increase increased increases increasing grew grow grows "
        "growing climbed jumped gained spiked",
        "up",
    ),
    **_words(
        "fell fall falls fallen falling decrease decreased decreases decreasing dropped drop "
        "drops dropping reduce reduced reduces reducing reduction save saves saved saving "
        "savings avoid avoids avoided avoiding",
        "down",
    ),
    **_words("waste wastes wasted wasting wasteful", "waste"),
}
#: a structured direction (a fact's ``direction``) -> its class
_VALUE_DIRECTION = {
    **_words("up increase increased rise rose", "up"),
    **_words("down decrease decreased fall fell saving reduced", "down"),
}
#: words with an opposite: a sentence must not say "low" where its facts say only "high" (#328)
_POLAR = {
    **_words("high higher highest", "high"),
    **_words("low lower lowest", "low"),
    "above": "above",
    "below": "below",
    # a reading against its reference (#338): "disagrees" is not "agrees"
    **_words("agree agrees agreed agreeing", "agrees"),
    **_words("disagree disagrees disagreed disagreeing", "disagrees"),
}
_OPPOSITE = {
    "agrees": "disagrees",
    "disagrees": "agrees",
    "high": "low",
    "low": "high",
    "above": "below",
    "below": "above",
    "same": "other",
    "other": "same",
}
#: what follows "all" when it counts ("all of", "all the", "all its")
_ALL_BEFORE = frozenset("of the its their these those".split())
#: quantifiers: "every sample leaked" is a claim about all of them (#328)
_QUANT = {**_words("all every", "all"), **_words("most majority", "most")}
#: "fall on", "fall outside": where something falls, not a decrease
_PLACE = frozenset("on in within outside inside into between under across".split())
#: words that make what follows hypothetical: a verdict or direction there is not a claim
_HYPO = frozenset("if unless until whether once should could would might may can".split())
#: a verdict word followed by one of these names a setting, not a verdict ("fault threshold")
_SETTING = frozenset(
    "threshold thresholds limit limits level levels setting settings tier detection diagnostics "
    "diagnosis condition conditions code codes".split()
)
#: "passes flow when closed" is a valve passing water, not a verdict
_PASSES_WHAT = frozenset("flow through water air heat".split())
#: a unit word after a number -> its canonical name; None: never a unit
_UNITS = {
    **_words("% percent pct", "%"),
    "pp": "pp",
    **_words("f degf fahrenheit", "degF"),
    **_words("c degc celsius", "degC"),
    **_words("k kelvin", "K"),
    **_words("deg degree degrees", "deg"),
    "wh": "Wh",
    "kwh": "kWh",
    "mwh": "MWh",
    "gwh": "GWh",
    **_words("therm therms thm", "therm"),
    "kbtu": "kBtu",
    "mbtu": "MBtu",
    "mmbtu": "MMBtu",
    "btu": "Btu",
    "gj": "GJ",
    "mj": "MJ",
    "kj": "kJ",
    "w": "W",
    "kw": "kW",
    "mw": "MW",
    **_words("ton tons", "ton"),
    "hp": "hp",
    "btuh": "Btuh",
    **_words("kbtuh mbh", "kBtuh"),
    "cfm": "cfm",
    "gpm": "gpm",
    "lps": "L/s",
    "inwc": "inWC",
    "pa": "Pa",
    "kpa": "kPa",
    **_words("psi psig", "psi"),
    "ppm": "ppm",
    "lux": "lux",
    "rpm": "rpm",
    "hz": "Hz",
    **_words("s sec secs second seconds", "s"),
    **_words("minute minutes mins", "min"),
    **_words("h hr hrs hour hours", "h"),
    **_words("day days", "day"),
    **_words("week weeks wk", "week"),
    **_words("month months", "month"),
    **_words("year years yr yrs", "year"),
    **_words("x times fold", "x"),
    **_words("usd dollar dollars", "$"),
    **_words("eur euro euros", "€"),
    "gbp": "£",
}
#: one-letter units that count only glued to the number ("3F", "24h") or as a capital F/C/K
_SHORT_SPACED = frozenset({"F", "C", "K", "h"})  # "13 h gap": hours (0112-cite14)
_DEGREE = frozenset({"deg", "degree", "degrees"})
_CURRENCY = {"$": "$", "€": "€", "£": "£"}
#: counted things: a bare count names what it counts with one of these (in the next 3 words)
_NOUNS = {
    **{
        w: w
        for w in (
            "sample point rule equipment finding fault warn info ok span start issue meter "
            "facility building zone sensor check result sentence row dataset gap pair cycle "
            "alarm reading record fact trigger fit baseline entry event energy cost time "
            "value parameter role chart page"
        ).split()
    },
    "warning": "warn",
    "unit": "equipment",  # "2 units" are "2 equipment" (#328)
    "failure": "fault",  # "no failures" is no fault (#336)
}
#: the units that count something, so a zero of them says there is none of it
_COUNT_UNITS = frozenset({*_NOUNS.values(), "h", "day", "week", "month", "year", "min", "s"})
_NOUN_STOP = frozenset(
    (
        "and or but in on at with from to vs versus for by per than of over under during "
        "while which that is are was were be been has have had as if so because since"
    ).split()
)
#: words just before a figure that make it a threshold (and "more than", "at least", "up to")
_CUE_BEFORE = frozenset(
    (
        "above below under exceeds exceed exceeded exceeding beyond limit limits threshold "
        "thresholds setpoint setpoints target targets floor ceiling minimum maximum min max "
        "cutoff allows allow allowed allowing allowance tier"
    ).split()
)
_CUE_THAN = frozenset("more less greater fewer higher lower".split())
_OR_BOUND = frozenset("more less greater fewer higher lower above below over under".split())
_CUE_AFTER = frozenset(
    "min minimum max maximum limit threshold setpoint target floor ceiling cutoff tier "
    "allowance".split()
)
_SKIP_BEFORE = frozenset("the a an its their configured high low set of is was at".split())
#: a cue noun after a comparison ("below target 54% of hours") or after its own figure ("the
#: 68°F high limit 43% of samples") names what the next figure is compared with: that figure is
#: the result, not the threshold
_CUE_NOUNS = frozenset(
    "limit limits threshold thresholds setpoint setpoints target targets floor ceiling tier "
    "lockout allowance".split()
)
_COMPARISONS = frozenset(
    "above below under over beyond exceeds exceed exceeded exceeding off".split()
)
#: words between a cue noun and its figure ("the target of AHU-1 is 55°F": the target is 55°F)
_CUE_LINK = frozenset(
    "is was are were of at to set be been equals stays sits on for the a an its their "
    "configured about around near".split()
)
#: what a figure is when a sentence says it is the threshold's ("the threshold on X is 3.4F");
#: not a setpoint, whose trended reading is a result ("the setpoint reads 55 °F")
_SUBJECT_CUES = frozenset(
    "limit limits threshold thresholds target targets floor ceiling tier lockout allowance".split()
)
#: words just before a figure that make it a label: "Ranked cause 1", "step 2"
_LABELS = frozenset(
    (
        "rank ranked cause step item priority option number part section appendix table "
        "figure fig chapter page phase stage tier round version issue issues stop stops visit "
        "day guideline"
    ).split()
)
_ORDINAL = frozenset({"st", "nd", "rd", "th"})
_ORDINAL_WORDS = {
    w: i
    for i, w in enumerate(
        "_ first second third fourth fifth sixth seventh eighth ninth tenth".split()
    )
    if w != "_"
}
#: what a rank counts: "Issue 3", "the 1st issue" (#328)
_RANKED = frozenset("issue issues priority priorities rank ranked".split())
#: tokens shaped like equipment ids that are units, chemistry or standards
_NOT_IDS = frozenset(
    "co2 h2o pm2.5 pm10 no2 o3 so2 nh3 m2 m3 ft2 ft3 r410a r22 r134a g36 g14 r2 q1 q2 q3 q4".split()
)
_WORD_NUM: dict[str, Decimal] = {
    **{
        w: Decimal(i)
        for i, w in enumerate(
            (
                "zero one two three four five six seven eight nine ten eleven twelve thirteen "
                "fourteen fifteen sixteen seventeen eighteen nineteen"
            ).split()
        )
    },
    **{
        w: Decimal(10 * i)
        for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split())
        if w != "_"
    },
    "hundred": Decimal(100),
    "thousand": Decimal(1000),
    "million": Decimal(1000000),
    "dozen": Decimal(12),
    "half": Decimal("0.5"),
    "quarter": Decimal("0.25"),
    "twice": Decimal(2),
    "double": Decimal(2),
    "triple": Decimal(3),
}
#: "one" is a pronoun after these ("the one", "each one", "which one"), a count elsewhere
_ONE_PRONOUN = frozenset(
    "the this that each any which every no some another a an last next other such its their".split()
)

_TENS = frozenset(Decimal(t) for t in range(20, 100, 10))

#: words with no claim of their own: what a negation, a zero or a sentence is about is the rest
_FUNCTION = frozenset(
    (
        "a an the this that these those it its their there they he she we you i our your his "
        "her them is are was were be been being am do does did done have has had having will "
        "would shall should can could may might must of in on at to from by with for as into "
        "onto over under than then so and or but nor if when while until unless because since "
        "about after before during between through per via vs versus against also only just "
        "very more less most least much many some any each every all both either neither same "
        "such other another which who whom whose what where how why here up down out off "
        "again further once own too yet still even above below beyond within inside across "
        "around near among amongst s"
    ).split()
)
#: what a negation skips before the word it negates ("did not even leak", "is not a pass")
_NEG_SKIP = frozenset(
    (
        "be is are was were been being am do does did have has had any a an the single yet "
        "really always quite ever even so its their this that these those there it at all "
        "currently actually seen found"
    ).split()
)
_ARTICLES = frozenset("a an the any single".split())
#: spellings read as the same word
_SYNONYM = {
    "chw": "cool",
    "hw": "heat",
    "chilled": "cool",
    "shut": "clos",
    "closed": "clos",
    # the heating and the cooling side, each a closed set (#336): "hot water" is read as "HW"
    "hhw": "heat",
    "reheat": "heat",
    "preheat": "heat",
    "steam": "heat",
    "boiler": "heat",
    "dx": "cool",
    "refrigerant": "cool",
}
_IRREGULAR = {
    "met": "meet",
    "ran": "run",
    "fell": "fall",
    "rose": "rise",
    "found": "find",
    "gave": "give",
}


def _word_number(word: str):
    """A number written in words (``forty-six``, ``fifty``, ``half``, ``one``) as a Decimal, or
    None. Whether a lone "one" is a count or a pronoun is decided where it stands."""
    parts = word.split("-")
    if len(parts) == 1:
        return _WORD_NUM.get(word)
    tens = _WORD_NUM.get(parts[0])
    ones = _WORD_NUM.get(parts[-1])
    if len(parts) == 2 and tens in _TENS and ones is not None and 1 <= ones <= 9:
        return tens + ones
    return None


def _negates(word: str) -> bool:
    return word in _NEG or word.endswith(("n't", "n’t"))


def _stem(word: str) -> str:
    """``word`` with a plural or verb ending taken off, so "leaks", "leaked" and "leak" match."""
    w = _SYNONYM.get(word, word)
    if w in _IRREGULAR:
        return _IRREGULAR[w]
    for suf in ("ing", "ed", "es", "s"):
        if not w.endswith(suf) or len(w) - len(suf) < 3:
            continue
        if suf == "s" and w.endswith(("ss", "us", "is")):
            break
        if suf == "es" and not w.endswith(("sses", "xes", "zes", "ches", "shes")):
            continue
        w = w[: -len(suf)]
        if suf in ("ing", "ed") and len(w) >= 4 and w[-1] == w[-2] and w[-1] in "bdgmnprt":
            w = w[:-1]  # (0112-cite14) "running", "logged", "stopped": run, log, stop
        break
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    return _SYNONYM.get(w, w)


#: the counted things, as stems; those that are verdicts too ("1 fault")
_NOUN_STEMS = frozenset(_stem(w + s) for w in _NOUNS for s in ("", "s"))
_VERDICT_NOUNS = frozenset(_stem(w + s) for w in ("fault", "warn", "info", "ok") for s in ("", "s"))


# --------------------------------------------------------------------------- parsing


@dataclass(frozen=True)
class _Qty:
    value: Decimal
    sign: str  # "" | "+" | "-" | "±"
    unit: str  # canonical unit or counted thing, "" when none
    base: str  # for a percentage: what it is "of", "" when none
    role: str  # "result" | "threshold"
    year: bool  # a bare 1900-2100 integer: may be a year
    at: int = field(default=-1, compare=False)  # its token, in the text it was read from
    claim: bool = field(default=False, compare=False)  # its clause presents it as a claim's
    # what it is of (#332): the words of its clause before it (since the figure before) and
    # after it (to the next figure); a fact's figure keeps the words that tell it from the
    # figures listed with it (``label``: "heat" of "HW-leak 86%") and theirs (``sib``: "cool")
    pre: frozenset = field(default=frozenset(), compare=False)
    post: frozenset = field(default=frozenset(), compare=False)
    label: frozenset = field(default=frozenset(), compare=False)
    sib: frozenset = field(default=frozenset(), compare=False)
    total: bool = field(default=False, compare=False)  # "of the 11": what another figure is of
    grp: int = field(default=-1, compare=False)  # the list of figures it is read with
    # its labels from the closed families (#336): ``(family, label)`` pairs, the nearest word of
    # each family ("HW-leak 86%": ("side", "heat"); "2 suspect": ("trust", "suspect")); and (a
    # fact's) the families that tell apart the figures of its unit listed with it
    fam: frozenset = field(default=frozenset(), compare=False)
    famon: frozenset = field(default=frozenset(), compare=False)
    # a bias taken off (a sentence's "the +3.0 °F bias taken off") or a correction (a fact's
    # "corrected ... by -3.0 °F"): the one is the other with its sign changed (#336)
    flip: bool = field(default=False, compare=False)
    # (a sentence's) the number of a set of items ("both", "the 2 AHUs"): the set's check reads
    # it (#338), against the items its cited facts are about
    of_set: bool = field(default=False, compare=False)
    # "one ok result": the thing a verdict count names after it ("result"), so it may be read
    # as 1 result the fact labels ok (#338)
    of_noun: str = field(default="", compare=False)
    share: bool = field(default=False, compare=False)  # "half of the 11": a share of a count
    # (a fact's share, #341) what qualifies the noun it is of: "100% of the 1671 free-cooling
    # hours" is no "100% of hours"
    quals: frozenset = field(default=frozenset(), compare=False)

    def show(self) -> str:
        sign = "-" if self.sign == "-" else ("±" if self.sign == "±" else "")
        unit = f" {self.unit}" if self.unit else ""
        return f"{sign}{self.value:f}{unit}"


@dataclass(frozen=True)
class _Neg:
    """One thing a text says is not so: ``words`` it is about (stems), the ``head`` it negates,
    the ``subject`` (a stem or a name) a fact's negation is about, how it was said (``kind``:
    "verbal" for not/never, "np" for no/without, "zero" for none/0) and its words as written."""

    words: frozenset
    head: str
    kind: str
    raw: str
    verdict: bool = False  # it negates a verdict word: the verdict check covers it
    subject: str = ""
    named: bool = False  # ``subject`` is a name from the text, not a word
    after: frozenset = frozenset()  # (a sentence's) the words from the negation on
    clause: frozenset = frozenset()  # (a sentence's) every word of its clause
    # a zero's parts (#332): the words of what it counts (``mods``: "flagged" of "none of the 8
    # flagged hours"), what it says of them (``pred``, ``lead`` its first verb) and every word
    # of its list item (``ctx``, a fact's: "0 rule(s) skipped for missing inputs")
    mods: frozenset = frozenset()
    pred: frozenset = frozenset()
    lead: str = ""
    ctx: frozenset = frozenset()
    there: bool = False  # (a sentence's) "there were no flagged hours in the window" (#338)
    # (0112-cite13, a sentence's) a pro-form "one" stands for the noun the fact names: "not one
    # tuned for this site", "not a measured one"
    pro: bool = False


@dataclass(frozen=True)
class _Count:
    """What a text says of a counted thing as a whole, none or a part (#336): ``how`` many of
    the ``noun`` things ("all": all of them, ``k`` their number when given; "def": "the 8
    flagged hours", the same; "none"; "part": ``k`` of ``total``; "count": ``k`` of them), the
    words naming which (``mods``, "flagged") and what it says of them (``pred``, ``lead`` its
    first verb), and the closed-family labels of each (``modfam``, ``predfam``)."""

    how: str
    k: object  # Decimal, or None: "all the hours" gives no number
    total: object  # Decimal or None: the number it is a part of
    noun: str
    mods: frozenset
    pred: frozenset
    lead: str
    modfam: frozenset
    predfam: frozenset
    raw: str
    subject: bool  # it opens its clause (a sentence's): what the clause says is said of it
    # the verdicts it lists after its verb ("returned a fault, a warn and an ok", #338)
    listed: frozenset = frozenset()
    # what it says is its clause's words before it ("The rule flagged all 37 samples", #338)
    back: bool = False
    at: int = field(default=-1, compare=False)  # (a sentence's) its first token (#339)


@dataclass(frozen=True)
class _Set:
    """A sentence's claim about every one of a set of items (#338, #339): ``said`` as written,
    ``k`` the number it gives (None: none given), the item ``noun`` and its ``kind`` (equip,
    point, meter, facility; "" for "both" or "each" with no noun: the kind the cited facts share),
    ``how`` it was said; its tokens ``start`` to ``end`` (inclusive) and ``scope`` (exclusive):
    what its clause says of it; ``neg`` for a negated set ("neither", "no AHU", "none of the
    AHUs"): each item must have the negation stated of it; ``names`` the items it names ("AHU-1
    and AHU-2", "neither A nor B"), ``slots`` the joined parts that name none ("the heating valve
    and the OA damper"); ``lead`` when it is a lead-in (a colon, a dash or a table cell after
    it); ``pred`` (a negated set's) the start of what is said of it, -1 when the checker cannot
    find it (the set then fails closed)."""

    said: str
    k: object
    noun: str
    kind: str
    how: str
    start: int = -1
    end: int = -1
    scope: int = -1
    neg: bool = False
    names: tuple = ()
    slots: int = 0
    lead: bool = False
    pred: int = -1
    pron: bool = False  # "each" or "both" with no noun of its own ("Each fails it")
    poss: bool = False  # its noun is a possessive ("each AHU's sensor"): its sensor
    opens: bool = False  # it opens its clause: what the clause says is said of it
    # (#340) the joined parts in order, as token spans ``(start, end)``: the order a list of one
    # figure each ("15.8% and 33.6% respectively") gives its figures in
    parts: tuple = ()
    total: object = None  # (#340) a part's total: the 2 of "one of the two AHUs"


@dataclass
class _Parsed:
    qty: list = field(default_factory=list)
    dates: set = field(default_factory=set)  # (y, m, d, (h, m, s) or None)
    times: set = field(default_factory=set)  # (h, m, s)
    ids: set = field(default_factory=set)  # names, lower case
    verdicts: set = field(default_factory=set)  # verdict classes, negation applied
    dirs: set = field(default_factory=set)  # direction classes
    negs: list = field(default_factory=list)  # _Neg: what it says is not so
    affirmed: set = field(default_factory=set)  # stems it states outside any negation
    words: set = field(default_factory=set)  # every content stem
    polar: set = field(default_factory=set)  # high / low / above / below
    polar_aff: set = field(default_factory=set)  # (#340) those said outside any negation
    read_dirs: set = field(default_factory=set)  # (a sentence's, #340) "reads high": high
    quant: set = field(default_factory=set)  # "all" / "most"
    # (#340) each quantifier with what it is said of: ``(class, noun key, as written)``, the
    # noun's key "" when it has none ("they are all ..."); a fact's "in all", "at all" is none
    quant_of: list = field(default_factory=list)
    ranks: set = field(default_factory=set)  # issue ranks it names
    said_ranks: set = field(default_factory=set)  # those said as a rank ("the second issue")
    rules: set = field(default_factory=set)  # rule names it names
    marks: dict = field(default_factory=dict)  # name placeholder -> the name it stands for
    claim: bool = False  # it says its figures are a claim's ("the claim states 15%")
    wholes: set = field(default_factory=set)  # "all 11", "8 of the 8": counts said whole (#332)
    # (a sentence's) the words said of a whole count; (a fact's) a count given again, with the
    # words of each later mention: "14 points ...; 14 point(s) are below 90%" (all 14 are)
    whole_words: dict = field(default_factory=dict)
    sups: list = field(default_factory=list)  # (word, what it is said of): "worst: HW coil"
    stated: set = field(default_factory=set)  # verdicts stated, not only naming a finding
    vraw: dict = field(default_factory=dict)  # verdict class -> the words that said it
    segs: dict = field(default_factory=dict)  # a figure's token -> its words' span (#332)
    counts: list = field(default_factory=list)  # _Count: what it says of a counted thing (#336)
    causes: list = field(default_factory=list)  # (said, effect stems, cause stems) (#336)
    explains: bool = False  # it says "explained" in a word of its own, not as a cause
    # (a sentence's) what it says of every one of a set of items (#338, #339): :class:`_Set`,
    # "both AHUs" (k 2), "each AHU", "the AHUs ... all" (k None), "neither A nor B"
    sets: list = field(default_factory=list)
    # (a sentence's) the text the tokens were read from, names masked (#339): a negated set's
    # per-item sentence is cut from it
    masked: str = ""
    toks: list = field(default_factory=list)
    # (a sentence's) "all trusted", "they are all ok": all of them have this label (#338)
    all_labels: set = field(default_factory=set)
    late_at: set = field(default_factory=set)  # the "all" / "both" a counted thing took
    # (a sentence's) names joined as one subject ("AHU-1 and AHU-2 both fail ..."): ``(said,
    # names)``, each said the same of (#338)
    named: list = field(default_factory=list)
    # (a sentence's) the direction words whose direction a figure's sign gives ("avoided energy
    # -15.8%"): ``(figure token, word token)``, read again with each item's own figure (#340)
    signed_dirs: list = field(default_factory=list)
    # (a fact's, #341) what qualifies the noun each share is of: figure token -> stems ("100% of
    # the 1671 free-cooling hours": free-cooling)
    share_quals: dict = field(default_factory=dict)


_QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"|“([^”]*)”')
_DATE = re.compile(r"(?<![\d\-])(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?(?!\d)")
_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?::(\d{2}))?(?![\d:])")
_PATTERN_ID = re.compile(r"(?<![A-Za-z0-9_.\-])[A-Za-z][A-Za-z0-9_]*(?:[\-.][A-Za-z0-9_]+)*")
_TOKEN = re.compile(
    r"(?P<num>\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)"
    r"|(?P<word>[A-Za-z]+(?:['’][A-Za-z]+)?(?:-[A-Za-z]+)*)"
    r"|(?P<sym>\S)"
)


#: (0112-cite14) a sentence's dates in other spellings than ISO: a month's name ("May 12",
#: "12 May 2025", "June 1st, 2025"), a US month/day ("5/12", "5/12/2025") and a zero-padded
#: month-day ("05-12", "11-08 03:00"); "may" is a month only as "May"
_MONTH_NAMES = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTH_NAMES.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_MONTH_NAMES["sept"] = 9
_MON = (
    r"(?:(?i:january|february|march|april|june|july|august|september|october|november|december|"
    r"jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec)\.?|May)"
)
_ORD = r"(?:st|nd|rd|th)?"
_NOT_COUNT = r"(?!\s*(?:%|°|[.,]\d|(?i:h|hrs?|hours?|days?|samples?|points?|minutes?|mins?)\b))"
_MONTH_DAY = re.compile(
    rf"(?<![\w.])(?P<mon>{_MON})\s+(?P<day>\d{{1,2}}){_ORD}\b(?:,?\s+(?P<year>\d{{4}})\b)?{_NOT_COUNT}"
)
_DAY_MONTH = re.compile(
    rf"(?<![\w.,\-])(?P<day>\d{{1,2}}){_ORD}\s+(?P<mon>{_MON})(?![\w])(?:,?\s+(?P<year>\d{{4}})\b)?"
)
#: a US month/day: with a year, or as one end of a range, or after a word that dates it
_DATED_BY = r"(?i:on|from|since|until|till|through|thru|between|to|by|starting|ending|and)"
_US_DATE = re.compile(
    r"(?<![\w/.,])(?P<m>\d{1,2})/(?P<d>\d{1,2})/(?P<y>\d{4}|\d{2})(?![\d/])"
    r"|(?<![\w/.,])(?P<m2>\d{1,2})/(?P<d2>\d{1,2})(?![\d/.]|,\d)"
)
_ISO_MD = re.compile(r"(?<![\d\-/.:])(?P<m>\d{2})-(?P<d>\d{2})(?![\d\-/])(?P<at>\s+\d{1,2}:\d{2})?")


def _other_dates(s: str) -> str:
    """(0112-cite14) ``s`` with a sentence's other date spellings written as ISO dates, so the
    date rules read them; one without a year as year 0 (``0000-05-12``), which a cited fact's
    date of any year with that month and day carries (:func:`_same_day`)."""

    def valid(mo: int, d: int) -> bool:
        return 1 <= mo <= 12 and 1 <= d <= calendar.monthrange(2024, mo)[1]

    def put(mo: int, d: int, y, _raw: str) -> str:
        y = 0 if y is None else int(y) + (2000 if int(y) < 100 else 0)
        return f" {y:04d}-{mo:02d}-{d:02d} "

    def named(m):
        mo = _MONTH_NAMES[m.group("mon").rstrip(".").lower()]
        d = int(m.group("day"))
        return put(mo, d, m.group("year"), "") if valid(mo, d) else m.group(0)

    s = _MONTH_DAY.sub(named, s)
    s = _DAY_MONTH.sub(named, s)

    def us(m):
        if m.group("m") is not None:
            mo, d = int(m.group("m")), int(m.group("d"))
            return put(mo, d, m.group("y"), "") if valid(mo, d) else m.group(0)
        mo, d = int(m.group("m2")), int(m.group("d2"))
        before = re.findall(r"[A-Za-z]+", s[: m.start()])[-1:]
        after = s[m.end() :]
        ranged = re.match(r"\s*(?:-|–|to|through|until)\s*\d{1,2}/\d{1,2}(?![\d/])", after, re.I)
        dated = bool(before) and re.fullmatch(_DATED_BY, before[0]) is not None
        if valid(mo, d) and (ranged or dated):
            return put(mo, d, None, "")
        return m.group(0)

    s = _US_DATE.sub(us, s)

    def iso_md(m):
        mo, d = int(m.group("m")), int(m.group("d"))
        padded = m.group("m")[0] == "0" or m.group("d")[0] == "0"
        if valid(mo, d) and (padded or m.group("at")):
            return put(mo, d, None, "") + (m.group("at") or "")
        return m.group(0)

    return _ISO_MD.sub(iso_md, s)


def _free(m) -> str:
    """ "fault-free", "fault free", "free of faults": "no fault" when it names a counted thing
    (#336); "suspect-free" and "free of suspect points" a trust class's points (#338)."""
    if m.group(2):
        word = m.group(2)
        if _counted(word) and (m.group(0)[len(word)] == "-" or not word.lower().endswith("s")):
            return f"no {word}"
        if word.lower() in _TRUST_CLASSES:
            return f"no {word} points"
        return m.group(0)
    words = m.group(1).split()
    for i, w in enumerate(words):
        if _counted(w) or w.lower() in _TRUST_CLASSES:
            rest = " ".join(words[i + 1 :])
            if not _counted(w) and not (words[i + 1 :] and _counted(words[i + 1])):
                w += " points"  # "free of suspect": of suspect points
            return " ".join(["no", *words[:i], w] + ([rest] if rest else [])) + " "
    return m.group(0)


_TRUST_CLASSES = frozenset({"trusted", "untrusted", "suspect"})


def _fc_word(m) -> str:
    """A G36 fault condition ("FC10") as one word of letters, so it labels its figure (#336)."""
    return "fc" + "".join("abcdefghij"[int(d)] for d in m.group(1)) + "z"


#: a fault condition as :func:`_fc_word` writes it
_FC_WORD = re.compile(r"fc[a-j]{1,2}z")


#: spellings read as one form before parsing
_PRE = (
    (re.compile(r"\(s\)"), "s"),
    (re.compile(r"\bin\.?\s?H2O\b|\bin\.?\s?w\.?c\.?(?!\w)", re.I), " inwc"),
    (re.compile(r"\bpercentage[\s-]points?\b|\bpercent(?:age)?[\s-]pts?\b", re.I), "pp"),
    (re.compile(r"\bper\s+cent\b", re.I), "percent"),
    (re.compile(r"\+/-|\+-|\bplus or minus\b", re.I), "±"),
    (re.compile(r"\s*(?:->|→)\s*"), " to "),
    (re.compile("[−‒]"), "-"),
    (re.compile("º"), "°"),
)
#: spellings read as one form once names are masked (#336): "hot water" is the heating side
#: ("HW"); "fault-free" and "free of faults" are a zero of what they name; a G36 fault condition
#: ("FC10") is a label, not a figure
_PRE_WORDS = (
    (re.compile(r"\bhot[\s-]water\b", re.I), "HW"),
    (
        re.compile(
            r"\b(?:free|clear)\s+(?:of|from)\s+(?:any\s+)?((?:[A-Za-z]+\b\s*){1,3})|"
            r"\b([A-Za-z]+)(?:-|\s+)free\b(?!\s+(?:of|from)\b)",
            re.I,
        ),
        _free,
    ),
    (re.compile(r"(?<![A-Za-z0-9_])FC(\d{1,2})(?![A-Za-z0-9_])", re.I), _fc_word),
)


def _labelled_zero(m) -> str:
    """ "Faults on X: 0", "Number of suspect points: 0", "Rules passed: 5 of 5": the figure
    counts the label's thing (#338), read as "0 faults on X"; a trust class or a verdict alone
    is a label too (#339): "Suspect: 0" is "0 suspect points", "Passed: 5" is "5 ok", "Passed: 5
    rules" is "5 rules passed". A label that names neither is left as it is."""
    label = m.group("label").strip()
    num = m.group("num")
    tail = (m.groupdict().get("tail") or "").strip()
    words = re.findall(r"[A-Za-z]+", label)
    if len(words) > 8 or not words:
        return m.group(0)
    if any(_counted(w) for w in words):
        return f"{num} {label}" + (f" {tail}" if tail else "")
    if tail and _counted(tail.split()[0]):
        return f"{num} {tail} {label}"  # "Passed: 5 rules": 5 rules passed
    low = [w.lower() for w in words]
    if any(w in _TRUST_CLASSES for w in low) and not tail:
        return f"{num} {label} points"  # "Suspect: 0": no suspect points
    verdict = next(
        (i for i, w in enumerate(low) if _VALUE_VERDICT.get(_VERDICT_WORD.get(w, ""))), -1
    )
    if verdict >= 0 and not tail:
        rest = " ".join(words[:verdict] + words[verdict + 1 :])
        noun = _VERDICT_WORD[low[verdict]]
        return f"{num} {noun}" + (f" {rest}" if rest else "")  # "Failed: 0": 0 fault
    return m.group(0)


#: a verdict word as the noun a verdict count is written with ("passed" -> "ok", #339)
_VERDICT_WORD = {
    **_words("fault faults faulted faulty fail fails failed failing failure failures", "fault"),
    **_words("warn warns warned warning warnings", "warn"),
    **_words("ok pass passes passed passing healthy", "ok"),
    "info": "info",
}


def _cell_verdict(m) -> str:
    """A table row whose first cell is a count and whose next one a verdict ("| 5 of 5 | passed
    |"): a count of results with that verdict (#339), read as "5 of 5 results passed"."""
    words = re.findall(r"[A-Za-z]+", m.group("label"))
    if not words or len(words) > 4 or not any(w.lower() in _VERDICT_WORD for w in words):
        return m.group(0)
    return f"{m.group('num')} results {m.group('label').strip()}"


def _not_found(m) -> str:
    """ "Faults were not found", "Suspect points weren't detected": no such things (#338)."""
    if not _counted(m.group("head")):
        return m.group(0)
    np = re.sub(r"^(?:the|these|those|any)\s+", "", m.group("np"), flags=re.I)
    verb = m.group("verb") or "found"  # "faults are absent": none was found
    return f"{m.group('lead')}no {np}{m.group('head')} {m.group('be')} {verb}"


def _neither_nor(m) -> str:
    """ "neither suspect nor untrusted points": each label with the noun they share (#338)."""
    a, b, noun = m.group(1), m.group(2), m.group(3)
    if not _counted(noun) or _counted(a):
        return m.group(0)
    return f"neither {a} {noun} nor {b} {noun}"


def _parallel_at(m) -> str:
    """ "trusted at 0.97 and the supply-air temperature setpoint at 1.00": the second figure is
    what the first one's verb says, not a setpoint's value (#338)."""
    if not _verbish(m.group("verb").lower()):
        return m.group(0)
    return f"{m.group('head')}{m.group('np')} {m.group('verb')} at "


_NUMBER_WORDS = "|".join(
    w for w in _WORD_NUM if w not in ("half", "quarter", "twice", "double", "triple", "zero")
)
#: what a sentence's words are read as once names are masked (#338): "the majority of" and "the
#: bulk of" are "most of"; "over 9", "upwards of 9" and "in excess of 9" are "more than 9" where
#: "over" leads its clause or follows a verb (not "15.8% over 366 days"); "a single" (not "not a
#: single") is "one"; "neither suspect nor untrusted points" names the points twice; "Faults were
#: not found" and "There aren't any faults" are "no faults"; "Faults on X: 0" counts faults
_SENT_WORDS = (
    (
        re.compile(
            r"\b(?:the|a)\s+(?:vast\s+|great\s+|large\s+|clear\s+)?(?:majority|bulk)\s+of\b", re.I
        ),
        "most of",
    ),
    (  # (#344) what a sensor's reference shows of it: "the reference logger confirmed that it
        # reads high", "confirmed by its reference" (its comparison, not an assurance)
        re.compile(
            r"\b((?:reference|logger|comparison)s?\b(?:\s+[\w-]+){0,2}?\s+)(?:confirms|confirmed)"
            r"(?=\s+(?:that\s+)?(?:its\s+|the\s+)?(?:\S+\s+){0,3}?(?:reads?\b|is\s+(?:suspect|biased|"
            r"off|high|low)\b|disagrees\b|as\s+suspect\b|an?\s+[+\-−]?\d))",
            re.I,
        ),
        r"\1shows",
    ),
    (  # "Suspect, and confirmed by its reference": a state, then the reference
        re.compile(
            r"\b((?:suspect|biased|off)\b[,;]?\s+(?:and\s+)?)confirmed(\s+by\s+(?:its|the|a|their)\s+"
            r"(?:[\w-]+\s+){0,2}?(?:reference|logger|comparison)s?\b)",
            re.I,
        ),
        r"\1shown\2",
    ),
    (  # (#344) a finding that outlasts its re-judge, in other words: "survives the re-judge",
        # "remains after the bias is taken off", "is still flagged after the correction"
        re.compile(
            r"\b(?:survives?|survived|remains?|remained|continues?|continued|(?:is|was)\s+still\s+"
            r"(?:flagged|there|present|a\s+fault)|still\s+stands|holds\s+up)\b(?=[^.;]{0,60}\b(?:"
            r"re-?judg\w*|correct\w*|bias|offset|taken\s+off|removed|adjust\w*)\b)",
            re.I,
        ),
        "persists",
    ),
    (  # (#344) agreement with a claim, in any verb, is a confirmation of it: "the measured 2.5%
        # supports the claimed 12%", "backs up the claim", "the claim is borne out by ..."
        re.compile(
            r"\b(?:supports?|supported|backs?(?:\s+up)?|backed(?:\s+up)?|bears?\s+out|bore\s+out|"
            r"vindicates?|substantiates?|corroborates?|upholds?|matches|lines?\s+up\s+with|"
            r"agrees?\s+with|is\s+in\s+line\s+with)\s+(?=(?:the|this|that|their|its|a)\s+"
            r"(?:\w+\s+)?(?:claim|claimed|claims)\b)",
            re.I,
        ),
        "confirms ",
    ),
    (
        re.compile(
            r"\b((?:claim|claimed\s+\S+|claims)\b[^.;]{0,40}?\b(?:is|was|are|were)\s+)(?:borne\s+out|"
            r"backed(?:\s+up)?|supported|substantiated|corroborated|vindicated|upheld)\s+by\b",
            re.I,
        ),
        r"\1confirmed by",
    ),
    (re.compile(r"\b(?:the\s+)?(?:whole|entirety)\s+of\b", re.I), "all of"),
    (
        re.compile(rf"\b(?:upwards|in\s+excess)\s+of\s+(?=\d|(?:{_NUMBER_WORDS})\b)", re.I),
        "more than ",
    ),
    (  # "well over 3", "just over 3" (#339)
        re.compile(
            r"\b(?:well|just|slightly|comfortably|far|way|a\s+little|a\s+bit)\s+over\s+"
            rf"(?=\d|(?:{_NUMBER_WORDS})\b)",
            re.I,
        ),
        "more than ",
    ),
    (
        re.compile(
            r"(^|[;:(]\s*|\b(?:is|are|was|were|has|have|had|of|found|flagged|returned|"
            rf"reported|showed|shows)\s+)over\s+(?=\d|(?:{_NUMBER_WORDS})\b)",
            re.I,
        ),
        r"\1more than ",
    ),
    # (#341) "Not a single one of A, B and C", "No one of ...": none of them; "Nor A nor B":
    # neither; "Not A, not B: neither ...": neither A nor B
    (
        re.compile(
            r"\bnot\s+(?:a\s+)?(?:single|one)\s+one\s+of\b|\bno\s+(?:single\s+)?one\s+of\b", re.I
        ),
        "none of",
    ),
    (re.compile(r"(^|[;:,(]\s*)nor\s+(QQNAME[a-z]+)\s+nor\b", re.I), r"\1neither \2 nor"),
    (
        re.compile(
            r"^(\W*)not\s+(QQNAME[a-z]+)\s*,\s*(?:and\s+)?not\s+(QQNAME[a-z]+)\s*(?::|—|–|--|-|,)\s*neither\b",
            re.I,
        ),
        r"\1neither \2 nor \3",
    ),
    (re.compile(r"(?<![Nn]ot )\b(?:a|an)\s+(?:single|lone|sole)\b", re.I), "one"),
    (
        re.compile(
            r"(?P<head>\b(?P<verb>[A-Za-z]+)\s+at\s+\d[\d.,]*\s*,?\s+and\s+)"
            r"(?P<np>(?:the\s+|its\s+)?[^,;:\d]{1,60}?)\s+at\s+(?=\d)",
            re.I,
        ),
        _parallel_at,
    ),
    (re.compile(r"\bneither\s+([A-Za-z]+)\s+nor\s+([A-Za-z]+)\s+([A-Za-z]+)", re.I), _neither_nor),
    (
        re.compile(
            r"(?P<lead>^|[,;:]\s*|\b(?:and|but|so)\s+)(?P<np>(?:[A-Za-z-]+\s+){0,3}?)"
            r"(?P<head>[A-Za-z]+)\s+(?P<be>were|was|are|is|have\s+been|has\s+been)"
            r"(?:(?:\s+not|n['’]t)\s+(?P<verb>found|detected|seen|reported|returned|observed|"
            r"flagged|raised|listed|identified|recorded|present)|\s+(?P<absent>absent))\b",
            re.I,
        ),
        _not_found,
    ),
    (re.compile(r"\b(is|are|was|were|has|have|had)(?:\s+not|n['’]t)\s+any\b", re.I), r"\1 no"),
    (
        re.compile(
            r"^(?:(?:the\s+)?(?:number|count|total|tally)\s+of\s+)?(?P<label>[^:;,|—–]{1,80}?)"
            rf"\s*(?::|—|–|\s-)\s*(?P<num>(?:\d+(?:\.\d+)?|zero|{_NUMBER_WORDS})"
            rf"(?:\s+(?:out\s+)?of\s+(?:\d+|{_NUMBER_WORDS}))?)"
            r"(?P<tail>\s+[A-Za-z]+(?:[\s-][A-Za-z]+)?)?\s*\.?\s*\Z",
            re.I,
        ),
        _labelled_zero,
    ),
    (  # a table row "| Faults | 0 |"
        re.compile(
            r"^\|?\s*(?:(?:the\s+)?(?:number|count|total|tally)\s+of\s+)?(?P<label>[^|:;,]{1,80}?)"
            r"\s*\|\s*(?P<num>\d+(?:\.\d+)?(?:\s+(?:out\s+)?of\s+\d+)?)\s*\|?\s*\Z",
            re.I,
        ),
        _labelled_zero,
    ),
    (  # a table row "| 5 of 5 | passed |" (#339)
        re.compile(
            r"^\|?\s*(?P<num>\d+(?:\s+(?:out\s+)?of\s+\d+)?)\s*\|\s*(?P<label>[A-Za-z][^|:;,]{0,60}?)"
            r"\s*\|?\s*\Z",
            re.I,
        ),
        _cell_verdict,
    ),
    # (#342) "On supply_air_temp, AHU-1 reads high": a lead-in naming what it is about, not a
    # set of the two names
    (
        re.compile(r"^(\W*)(on|for|regarding|as\s+for)\s+(QQNAME[a-z]+)\s*,\s*(?=QQNAME)", re.I),
        r"\1\2 \3 ",
    ),
    # (#342) "at all times", "around the clock", "continuously", "nonstop": in all hours;
    # "in each hour": every hour; "all occupied and unoccupied hours": each with its own "all"
    (
        re.compile(
            r"\b(?:at\s+all\s+times|(?:a)?round\s+the\s+clock|24\s*/\s*7|"
            r"day\s+and\s+night|night\s+and\s+day|non-?stop|constantly|continuously|"
            r"without\s+(?:a\s+|any\s+)?(?:break|interruption|pause|let-?up))\b",
            re.I,
        ),
        "all the time",
    ),
    (re.compile(r"\beach\s+(?:and\s+every\s+|single\s+)?hour\b", re.I), "every hour"),
    (
        re.compile(
            r"\ball\s+([A-Za-z-]+)\s+(and|or)\s+([A-Za-z-]+)\s+(hours|samples|days|readings|periods)\b",
            re.I,
        ),
        r"all \1 \4 \2 all \3 \4",
    ),
    # (#342) "leaking_valve flags AHU-1", "AHU-1 was flagged by leaking_valve": a fault of it
    (re.compile(r"(QQTERM[a-z]+\s+)flag(?:s|ged)\s+(?=QQNAME)", re.I), r"\1faults "),
    (
        re.compile(
            r"(QQNAME[a-z]+\s+(?:is|was|were|are|has\s+been|got)\s+)flagged\s+(?=by\b|on\b)", re.I
        ),
        r"\1faulted ",
    ),
    # "In the reference window there are 8 flagged hours": "there are 8 flagged hours in ..."
    (
        re.compile(
            r"^(?P<pre>(?:in|within|during|inside|across|on|at)\b[^,;:]*?),?\s+"
            r"(?P<there>there\s+(?:is|are|was|were)\b.*?)\s*(?P<end>[.!?]?)\s*\Z",
            re.I,
        ),
        r"\g<there> \g<pre>\g<end>",
    ),
)
#: what the masked text writes in place of a name (``QQNAME`` and letters: which one), a term,
#: a date and a time
_NAME, _TERM = "QQNAME", "QQTERM"
#: what ends a clause: a negation, a zero or a verdict's polarity reaches no further
_BOUNDARY = frozenset(",;:()[]{}!?.|/—–")


def _same_day(fd: tuple, d: tuple) -> bool:
    """Whether a fact's date ``fd`` is a sentence's ``d``: the same day, or (0112-cite14) the same
    month and day where the sentence gives no year (year 0)."""
    return fd[1:3] == d[1:3] and (d[0] == 0 or fd[0] == d[0])


def _day_text(d: tuple) -> str:
    return f"{d[1]:02d}-{d[2]:02d}" if d[0] == 0 else f"{d[0]:04d}-{d[1]:02d}-{d[2]:02d}"


def _date(m) -> tuple:
    y, mo, d, hh, mm, ss = m.groups()
    return int(y), int(mo), int(d), ((int(hh), int(mm), int(ss or 0)) if hh else None)


class _Vocab:
    """What a sentence's names are read against (#328): ``names`` (lower case, longest first)
    a matched span of which is a name; ``aliases`` mapping a facility's registry name to its id;
    ``terms`` (rule, tool and field names: masked, never an equipment); ``rules`` (the rule
    names among them)."""

    def __init__(self, names=(), aliases=None, terms=(), rules=()):
        self.aliases = {str(k).lower(): str(v).lower() for k, v in (aliases or {}).items()}
        every = {str(n).lower() for n in names} | set(self.aliases)
        self.names = sorted(every, key=lambda n: (-len(n), n))
        self.terms = frozenset(str(t).lower() for t in terms or ())
        self.rules = frozenset(str(r).lower() for r in rules or ())
        # a rule written as words: "leaking-valve", or "leaking valve fault" (the finding's name)
        spelled = sorted((r for r in self.rules if "_" in r), key=lambda r: (-len(r), r))
        self.rule_rx = None
        if spelled:
            alt = "|".join(r"[\s-]".join(map(re.escape, r.split("_"))) for r in spelled)
            self.rule_rx = re.compile(
                rf"(?<![A-Za-z0-9_])(?:{alt})(?=-(?![A-Za-z])|[-\s](?:fault|finding|rule|check|"
                rf"warn|warning|issue|result)s?\b)|(?<![A-Za-z0-9_])(?:"
                + "|".join("-".join(map(re.escape, r.split("_"))) for r in spelled)
                + r")(?![A-Za-z0-9_\-])",
                re.I,
            )


_NO_VOCAB = _Vocab()


def _parse(text: str, names, *, fact: bool = False) -> _Parsed:
    """The claims of one sentence (or of one sentence of a fact's text, ``fact``): see the module
    doc. ``names``: a :class:`_Vocab`, or the subject names (lower case, longest first)."""
    vocab = names if isinstance(names, _Vocab) else _Vocab(names)
    p = _Parsed()
    s = _unlisted(_FACT_ID.sub(" ", _CITES.sub(" ", text)).strip())
    for rx, rep in _PRE:
        s = rx.sub(rep, s)

    def mark(name: str, kind: str = _NAME) -> str:
        i, tag = len(p.marks), ""
        while True:
            tag += chr(97 + i % 26)
            i //= 26
            if not i:
                break
        p.marks[kind + tag] = name
        return f" {kind}{tag} "

    def quoted(m):
        inner = m.group(1) if m.group(1) is not None else m.group(2)
        n = " ".join(inner.replace('\\"', '"').split()).lower()
        if n in vocab.terms:
            if n in vocab.rules:
                p.rules.add(n)
            return mark(n, _TERM)
        p.ids.add(vocab.aliases.get(n, n))
        return mark(n)

    def date(m):
        p.dates.add(_date(m))
        return mark(m.group(0), "QQDATE")

    def time(m):
        p.times.add((int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)))
        return mark(m.group(0), "QQTIME")

    def ident(m):
        tok = m.group(0)
        low = tok.lower()
        if low in vocab.terms:
            if low in vocab.rules:
                p.rules.add(low)
            return mark(tok, _TERM)
        if (
            low in _NOT_IDS
            or _FC.fullmatch(low)
            or not ("_" in tok or any(c.isdigit() for c in tok))
        ):
            return tok
        p.ids.add(vocab.aliases.get(low, low))
        return mark(low)

    s = _QUOTED.sub(quoted, s)
    if not fact:
        s = _other_dates(s)
    s = _DATE.sub(date, s)
    s = _TIME.sub(time, s)
    if vocab.rule_rx is not None:

        def spelled(m):
            p.rules.add(re.sub(r"[\s-]+", "_", m.group(0).lower()))
            return mark(m.group(0), _TERM)

        s = vocab.rule_rx.sub(spelled, s)
    low = s.lower()
    for n in vocab.names:
        if n in low:
            rx = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(n)}(?![A-Za-z0-9_])", re.I)
            if rx.search(s) and (fact or _plain(n)):
                p.ids.add(vocab.aliases.get(n, n))
                tag = mark(n)
                s = rx.sub(tag, s)  # letters and spaces only: no group references
                low = s.lower()
    s = _PATTERN_ID.sub(ident, s)
    for rx, sub in _PRE_WORDS:
        s = rx.sub(sub, s)
    if not fact:
        for rx, sub in _SENT_WORDS:
            s = rx.sub(sub, s)
    toks = [(m.lastgroup, m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(s)]
    if not fact:
        p.masked, p.toks = s, toks
    for i, (kind, raw, _a, _b) in enumerate(toks):
        share = False
        if kind == "num":
            value = _decimal(raw)
        elif kind == "word":
            w = raw.lower()
            value = _word_number(w)
            if w == "one" and not _one_counts(toks, i):
                value = None  # "the one", "the suspect one", "to pick one": a pronoun
            share = w in ("half", "quarter") and (
                i + 1 < len(toks) and toks[i + 1][1].lower() in ("of", *_DEFINITE)
            )  # "half of the 11 points": a share of them, read with their count (#338)
            raw = ""
        else:
            continue
        if value is not None:
            q = _quantity(toks, i, value, raw)
            if q is not None:
                p.qty.append(replace(q, share=True) if kind == "word" and share else q)
    if fact:
        _fill(p.qty, toks)
    else:
        _lead_in(p.qty, toks)
        _ellipsis(p.qty, toks)
    _claim_words(p, toks, fact=fact)
    return p


_PLAIN_CACHE: dict = {}


def _one_counts(toks: list, i: int) -> bool:
    """Whether "one" at ``i`` is a count ("one point", "one of the 24", "one is untrusted",
    "about one day") rather than a pronoun ("the one", "the suspect one", "not one tuned for
    this site", "to pick one")."""
    before = [t[1].lower() for t in toks[max(0, i - 2) : i] if t[0] == "word"]
    if before and (before[-1] in _ONE_PRONOUN or (len(before) == 2 and before[0] in _ARTICLES)):
        return False
    if before and before[-1] in ("not", "single"):
        return False  # "not one of the 8", "not a single one": none (#336)
    if before[-2:] == ["more", "than"]:
        return False  # (0112-cite17) "when more than one chiller runs": multi-chiller, not 1
    nxt = toks[i + 1] if i + 1 < len(toks) else None
    if nxt is None or nxt[0] != "word":
        return False
    w = nxt[1].lower()
    if w in ("of", "is", "was", "has", "had", "point", "more") or _scan_noun(toks, i + 1):
        return True
    return not w.endswith("ed") and w not in _NOUN_STOP and w not in _FUNCTION


def _plain(name: str) -> bool:
    """Whether a name from the data reads as a plain name (#328): no figure with a unit, verdict,
    direction, negation, quantifier or notice in it. Only a plain name shields its own words
    where a sentence writes it unquoted; any other name must be quoted to be a name."""
    hit = _PLAIN_CACHE.get(name)
    if hit is None:
        if re.search(r"[\[\]\":;]|\bnotice\b", name, re.I):
            hit = False
        else:
            p = _parse(name, ())
            hit = not (
                p.verdicts or p.dirs or p.negs or p.quant or p.claim or any(q.unit for q in p.qty)
            )
        if len(_PLAIN_CACHE) > 4096:
            _PLAIN_CACHE.clear()
        _PLAIN_CACHE[name] = hit
    return hit


def _lead_in(qty: list, toks: list) -> None:
    """A sentence that opens "Of (the) 92 points, ...": its bare counts after that are of those
    points ("Of the 92 points, 1 is suspect"), as a fact's list is (#336)."""
    words = [t[1].lower() for t in toks]
    j = 1 + (len(words) > 1 and words[1] in _DEFINITE)
    if not (words[:1] == ["of"] and j < len(toks) and toks[j][0] == "num"):
        return
    head = next((q for q in qty if q.at == j), None)
    comma = next((x for x in range(j, len(toks)) if toks[x][1] in ",:"), -1)
    if head is None or head.unit not in _NOUNS.values() or comma < 0:
        return
    for k, q in enumerate(qty):
        if q.at <= comma or q.year or q.role != "result" or q.sign:
            continue
        nxt = toks[q.at + 1][1].lower() if q.at + 1 < len(toks) else ""
        after = [t[1].lower() for t in toks[q.at + 1 : q.at + 4]]
        if after[:1] in (["is"], ["are"], ["was"], ["were"]) and head.unit in ("result", "finding"):
            label = after[2] if after[1:2] in (["a"], ["an"]) and len(after) > 2 else after[1:2]
            label = label if isinstance(label, str) else (label[0] if label else "")
            if _VERDICT_WORD.get(label) and not q.unit:
                # "Of the 6 results, 1 is a fault, 2 are warn": a count of that verdict (#340)
                qty[k] = replace(q, unit=_VERDICT_WORD[label], of_noun="")
                continue
        if not q.unit or (q.unit in _VERDICT_UNITS and _verbish(nxt)):
            # "Of the 3 rules, 1 returned a fault": 1 rule, not 1 fault (#339)
            qty[k] = replace(q, unit=head.unit, of_noun="")


def _ellipsis(qty: list, toks: list) -> None:
    """A bare count after "and" (or a comma) that a verb follows counts what the count before it
    counts (#338): "1 point is below the trust floor and 1 is suspect" (1 point is suspect),
    "one is untrusted and one is suspect"."""
    noun = ""
    for k, q in enumerate(qty):
        if q.unit in _NOUNS.values() and q.at >= 0:
            noun = q.unit
            continue
        i = q.at
        if not noun or q.unit or q.year or q.sign or q.role != "result" or i < 1:
            continue
        before = toks[i - 1][1].lower()
        after = toks[i + 1][1].lower() if i + 1 < len(toks) else ""
        if before in ("and", ",", "but", "while", "whereas") and after in (
            "is",
            "are",
            "was",
            "were",
        ):
            qty[k] = replace(q, unit=noun)
    # "1 suspect and 1 untrusted point": a labelled count before one that names its thing
    for k in range(len(qty) - 2, -1, -1):
        q, nxt = qty[k], qty[k + 1]
        i = q.at
        if q.unit or q.year or q.sign or i < 0 or nxt.unit not in _NOUNS.values() or nxt.at <= i:
            continue
        between = [t[1].lower() for t in toks[i + 1 : nxt.at]]
        if between and _FAMILY.get(between[0]) and set(between[1:]) <= {"and", ",", "or"}:
            qty[k] = replace(q, unit=nxt.unit)


def _decimal(raw: str):
    try:
        return Decimal(raw.rstrip(",").replace(",", ""))
    except InvalidOperation:
        return None


def _fill(qty: list, toks: list) -> None:
    """In a fact that lists figures, give a bare one what its neighbour names (#328): ``0.83 vs
    0.35 in. w.c.`` (the unit), ``86% / 0% of samples`` (what a share is of), ``9 trusted, 2
    suspect`` of ``11 points`` (the counted thing). A fact only: a sentence's own figures keep
    what the sentence says."""
    for k, q in enumerate(qty):
        nxt = qty[k + 1] if k + 1 < len(qty) else None
        if nxt is None or q.at < 0 or nxt.at <= q.at:
            continue
        between = toks[q.at + 1 : nxt.at]
        if any(t[0] == "sym" and t[1] in ",;:()" for t in between):
            continue
        words = [t[1].lower() for t in between if t[0] == "word"]
        if not q.unit and nxt.unit and not q.year and set(words) <= _LINKS:
            qty[k] = _Qty(q.value, q.sign, nxt.unit, q.base, q.role, False, q.at)
        elif q.unit == "%" == nxt.unit and not q.base and nxt.base and len(words) <= 2:
            qty[k] = _Qty(q.value, q.sign, "%", nxt.base, q.role, q.year, q.at)
    # "unmet 82% of occupied hours (too hot 82%, too cold 0%)": a share in parentheses after one
    # that says what it is of is of that too (#340)
    inherited: set = set()
    for k, q in enumerate(qty):
        if q.unit != "%" or q.base or q.at < 0:
            continue
        for a in reversed(qty[:k]):
            if a.unit == "%" and a.base and 0 <= a.at < q.at:
                between = [t[1] for t in toks[a.at + 1 : q.at]]
                if ")" not in between and ("(" in between or a.at in inherited):
                    qty[k] = replace(q, base=a.base)
                    inherited.add(q.at)
                break
    # (0112-cite17) a fact's own "43% of those samples" is a share of samples, as before (only
    # a sentence's "of those hours" is marked); "reheating 99% of occupied hours; of those, 65%
    # with airflow above minimum": a share after "of those" (these, them, which) is of a part of
    # what the share before it is of
    for k, q in enumerate(qty):
        if q.base.startswith(_THOSE):
            qty[k] = q = replace(q, base=q.base.removeprefix(_THOSE))
    for k, q in enumerate(qty):
        if q.unit != "%" or q.base or q.at < 2:
            continue
        lead = [t[1].lower() for t in toks[max(0, q.at - 3) : q.at] if t[1] != ","]
        if lead[-2:-1] == ["of"] and lead[-1] in _BACK_REFS:
            prev = [a for a in qty[:k] if a.unit == "%" and a.base and 0 <= a.at < q.at]
            if prev:
                qty[k] = replace(q, base=_THOSE + prev[-1].base.removeprefix(_THOSE))
    # "32 of 37 judged samples, 86.5%": the share is of those samples (#338)
    for k, q in enumerate(qty):
        if q.unit != "%" or q.base or q.at < 0:
            continue
        for a, b in zip(qty[:k], qty[1:k]):
            if (
                b.unit in _NOUNS.values()
                and 0 <= a.at < b.at < q.at
                and b.value
                and toks[a.at + 1][1].lower() == "of"
                and round(100 * a.value / b.value, max(0, -q.value.as_tuple().exponent)) == q.value
            ):
                qty[k] = replace(q, base=b.unit)
    noun, more = "", []
    for q in qty:
        if q.unit in _NOUNS.values():
            noun = q.unit
        elif not q.unit and noun and not q.year and q.role == "result":
            more.append(_Qty(q.value, q.sign, noun, q.base, q.role, False, q.at))
    qty.extend(more)


#: what may stand between two figures that share a unit ("0.83 vs expected 0.35 in. w.c.")
_LINKS = frozenset("vs versus expected and or to from".split())
#: (0112-cite17) "of those, 65%": the words that point back at the whole of the share before
_BACK_REFS = frozenset("those these them which".split())
#: a whole reached through "of those" (a part of the whole said before), as a base's prefix
_THOSE = "those:"
#: (0112-cite17) the wholes a share "of the time" may be of: hours, samples, days, minutes
_TIME_WHOLES = frozenset({"h", "sample", "min", "day", "time"})


def _same_whole(said: str, given: str) -> bool:
    """A sentence's share of ``said`` is of a fact's share of ``given``: the same whole, or
    "of the time" for a share of hours, samples, minutes or days (0112-cite17: "SAT off
    setpoint 0% of the time" for "0% of occupied running hours"). A fact's share "of those"
    (a part of the whole before it, :data:`_THOSE`) is said only as one of those; a sentence's
    "of those hours" is any share of hours."""
    if given.startswith(_THOSE):  # a fact's "of those, 65%": only "65% of those hours" says it
        return said == given
    said = said.removeprefix(_THOSE)
    return said == given or (said == "time" and given in _TIME_WHOLES)


def _clauses(toks: list, boundary=_BOUNDARY) -> list:
    """The clause of each token (-1: a boundary): punctuation and dashes end a clause."""
    out, c = [], 0
    for i, (kind, raw, _a, b) in enumerate(toks):
        if kind == "sym" and (
            raw in boundary
            or (raw == "-" and not (i + 1 < len(toks) and toks[i + 1][2] == b))
            or (raw == "-" and i + 1 < len(toks) and toks[i + 1][1] == "-")
        ):
            c += 1
            out.append(-1)
            continue
        out.append(c)
    return out


#: what ends a fact's list item: a zero's words reach past a parenthesis or a slash ("0
#: rule(s)) skipped for missing inputs"), not past a comma, colon or semicolon (#332)
_ITEM_BOUNDARY = frozenset(",;:!?.|—–")


#: G36 fault conditions ("FC1"), named like equipment
_FC = re.compile(r"fc\d{1,2}")


def _content(raw: str) -> tuple:
    """The stems a word contributes (a hyphenated word: each part's), or () for a word with no
    claim of its own."""
    if raw.startswith("QQ"):
        return ()  # a name, a term, a date or a time
    w = raw.lower()
    if w in _FUNCTION or w in _NEG or _negates(w) or _word_number(w) is not None:
        return ()
    parts = [x for x in re.split(r"[-'’]", w) if x and x not in _FUNCTION and len(x) > 1]
    return tuple(_stem(x) for x in parts)


def _raw(toks: list, a: int, b: int, marks: dict) -> str:
    """Tokens ``a`` to ``b`` (inclusive) as written: a name or term placeholder as its name."""
    out = []
    for x in range(max(0, a), min(b, len(toks) - 1) + 1):
        tok = toks[x][1]
        out.append(marks.get(tok, tok) if tok.startswith("QQ") else tok)
    s = re.sub(r"\s+(['’])\s+s\b", r"\1s", " ".join(out))
    return re.sub(r"\s+([%°,;:)])|([(])\s+", lambda m: m.group(1) or m.group(2), s)


def _figure_words(
    p: _Parsed, toks: list, cont: list, words: list, clause: list, fact: bool = False
) -> None:
    """Each figure's words (#332): those of its clause since the figure before it (``pre``) and
    up to the figure after it (``post``), without counted things and units; and whether it is
    the total another figure is "of" (``total``: the 11 of "2 of the 11 points")."""
    n = len(toks)
    ats = sorted({q.at for q in p.qty if 0 <= q.at < n})

    def stems(a, b, near=0):
        """the words of tokens a..b-1; a fact's figure: the ``near`` nearest (-: before it)"""
        xs = [
            x
            for x in range(a, b)
            if toks[x][0] == "word" and cont[x] and not (_counted(words[x]) or words[x] in _UNITS)
        ]
        if fact and near:
            xs = xs[near:] if near < 0 else xs[:near]
        return frozenset(s for x in xs for s in cont[x] if s not in _SHARE_WORDS)

    groups = _clauses(toks, _LIST_BOUNDARY)
    units: dict = {}
    for q in p.qty:
        if q.unit or q.at not in units:
            units[q.at] = q.unit
    seg = {}
    for i, at in enumerate(ats):
        c = clause[at]
        lo = ats[i - 1] + 1 if i else 0
        hi = ats[i + 1] if i + 1 < len(ats) else n
        a = at
        while a > lo and clause[a - 1] == c and words[a - 1] not in _CONJ:
            a -= 1
        b = at + 1
        while b < hi and clause[b] == c and not (words[b] in _CONJ and hi < n and clause[hi] == c):
            b += 1
        p.segs[at] = (a, b)
        x = at - 1
        while x >= 0 and words[x] in ("the", "its", "their", "these", "those", "all"):
            x -= 1
        if x >= 2 and words[x] == "of" and words[x - 1] == "out":
            x -= 1  # "9 out of 11 points" (#336)
        total = (
            x >= 1
            and words[x] in ("of", "out")
            and (
                toks[x - 1][0] == "num"
                or words[x - 1] in _OF_TOTAL
                or bool(_word_number(words[x - 1]))
            )
        ) or (x >= 0 and words[x] == "of" and (x == 0 or toks[x - 1][0] == "sym"))  # "Of the 11"
        # its closed-family labels (#336): the nearest of each family in its own words, then
        # in its list, past a parenthesis or a slash, back to the figure before it and on to
        # the one after (not past a comma or "and": those words are another figure's); "22 of
        # 415 points are suspect": on past its total
        g = groups[at]
        fams: dict = {}
        # past a figure of another unit ("FC10 ... 100% of applicable hours (1628 h)"), not one
        # of its own (those have labels of their own)
        same = [x for x in ats if units.get(x) == units.get(at)]
        lo = max((x + 1 for x in same if x < at), default=0)
        hi = min((x for x in same if x > at), default=n)
        after = hi
        y = at + 1 + (at + 1 < n and words[at + 1] == "out")
        if y < n and words[y] == "of":
            y += 1
            while y < n and words[y] in _DEFINITE:
                y += 1
            if y == hi:
                after = min((x for x in ats if x > hi and units.get(x) == units.get(at)), default=n)
        order = [*range(at - 1, a - 1, -1), *range(at + 1, b)]
        # not into the next figure's own words: "26.7% of hours (CHW 85%, HHW 27%)"
        own = after
        while (
            own > at + 1
            and own < n
            and clause[own - 1] == clause[own]
            and words[own - 1] not in _CONJ
        ):
            own -= 1
        for step, end in ((-1, lo - 1), (1, own)):
            for x in range(at + step, end, step):
                if groups[x] != g or words[x] in _CONJ or toks[x][1] == ",":
                    break
                order.append(x)
        for x in order:
            hit = _family(words, x)
            if hit is not None and hit[0] != "verdict":
                fams.setdefault(hit[0], hit)

        seg[at] = (stems(a, at, -2), stems(at + 1, b, 2), total, g, fams)
    if not fact:
        # (0112-cite14) a sentence's words between two figures are the next one's where they
        # are its own words: "runs 100% of the time at a median 11% load": "median" is the 11%'s
        for x, y in zip(ats, ats[1:]):
            if x in seg and y in seg and clause[x] == clause[y]:
                pre, post, total_x, g_x, fams_x = seg[x]
                seg[x] = (pre, post - seg[y][0], total_x, g_x, fams_x)
    out = []
    for q in p.qty:
        if q.at not in seg:
            out.append(q)
            continue
        pre, post, total, g, fams = seg[q.at]
        if q.unit not in _NOUNS.values():  # a trust class labels a count of points
            fams = {f: lab for f, lab in fams.items() if f != "trust"}
        if q.unit in _VERDICT_UNITS:  # "1 ok": what it counts is its label
            fams = {**fams, "verdict": ("verdict", q.unit)}
        out.append(replace(q, pre=pre, post=post, total=total, grp=g, fam=frozenset(fams.values())))
    p.qty[:] = out


#: the closed label families (#336): a word -> ``(family, label)``; "heat" / "cool" (the side,
#: :data:`_SYNONYM` maps its spellings) and a fault condition (``fc...z``) are found by
#: :func:`_family`
_FAMILY = {
    **{w: ("trust", w) for w in ("trusted", "untrusted", "suspect")},
    **_words("fault faults faulted faulty fail fails failed failing", ("verdict", "fault")),
    **_words("warn warns warning warnings", ("verdict", "warn")),
    "info": ("verdict", "info"),
    **_words("ok pass passes passed passing healthy", ("verdict", "ok")),
}
_VERDICT_UNITS = frozenset({"fault", "warn", "info", "ok"})
_FAMILY_STEMS = frozenset(_stem(w) for w in _FAMILY)


def _family(words: list, i: int):
    """The closed-family label ``(family, label)`` word ``i`` gives, or None (#336): a trust
    class, a verdict, a fault condition ("FC10") or a side ("HW-leak", "the cooling valve",
    "reheat"; not "fan heat")."""
    w = words[i]
    if not w:
        return None
    hit = _FAMILY.get(w)
    if hit is not None:
        return hit
    if _FC_WORD.fullmatch(w):
        return ("fc", w)
    parts = w.split("-")
    for x, part in enumerate(parts):
        side = _stem(part)
        if side in ("heat", "cool"):
            if (parts[x - 1] if x else (words[i - 1] if i else "")) == "fan":
                continue  # "2F fan heat": the fan's, no side
            return ("side", side)
    return None


#: what ends a list of figures read together ("9 trusted, 2 suspect, 0 untrusted"), and the
#: words that hand a clause from one figure to the next ("86% and the cooling valve 0%")
_LIST_BOUNDARY = frozenset(";:!?.|—–")
_CONJ = frozenset("and or but while whereas vs versus against".split())


#: words that take a part of a total: "none of the 11", "all of the 8", "one of the 24"
_OF_TOTAL = frozenset("none all each every one some any most many few several both".split())


def _number_at(toks: list, words: list, j: int):
    """The figure at token ``j`` (digits or a number in words), or None."""
    if j >= len(toks):
        return None
    if toks[j][0] == "num":
        return _decimal(toks[j][1])
    return _word_number(words[j]) if toks[j][0] == "word" else None


def _verbish(word: str) -> bool:
    return word in _STATING or (word.endswith("ed") and len(word) > 4)


#: (#342) the verbs a clause about a unit may have besides :func:`_verbish`'s ("AHU-2
#: disagrees", "B warns", "A tracks its reference")
_CLAUSE_VERBS = frozenset(
    (
        "agree agrees disagree disagrees warn warns match matches track tracks drift drifts "
        "modulate modulates move moves hunt hunts cycle cycles save saves use uses score scores "
        "sit sits hold holds run runs show shows lack lacks miss misses exceed exceeds fall falls "
        "meet meets need needs leak leaks read reads pass passes fail fails stay stays look looks "
        "seem seems remain remains does do did"
    ).split()
)


def _clause_verb(word: str) -> bool:
    return _verbish(word) or word in _CLAUSE_VERBS or word in _COPULA


def _zero_parts(toks, cont, words, scope: list, end: int, k: int, bound: list):
    """``(noun index, mods, pred, lead)`` of a zero whose counted words are ``scope``: the words
    before its counted noun, those after it to the end of its clause, and its first verb (or
    word) there."""
    noun_at = next((j for j in scope if _counted(words[j])), -1)
    mods: frozenset
    if noun_at < 0:
        mods, start = frozenset(), (scope[0] if scope else end)
    else:
        mods = frozenset(s for j in scope if j < noun_at for s in cont[j])
        start = noun_at + 1
    pred_at = []
    j = start
    while j < len(toks) and bound[j] == bound[k] and toks[j][0] != "num":
        if toks[j][0] == "word" and cont[j]:
            pred_at.append(j)
        j += 1
    pred = frozenset(s for j in pred_at for s in cont[j])
    lead_at = next((j for j in pred_at if _verbish(words[j])), pred_at[0] if pred_at else -1)
    lead = cont[lead_at][-1] if lead_at >= 0 else ""
    if lead == "fall" and lead_at + 1 < len(toks) and words[lead_at + 1] in _COMPARE:
        lead = ""  # "no point falls below the floor": where it is, a comparison, no verb (#340)
    return noun_at, mods, pred, lead


def _claim_words(p: _Parsed, toks: list, *, fact: bool) -> None:
    """The verdicts (with their polarity), directions, negations, zeros, quantifiers, ranks and
    opposites of a text's words (see the module doc)."""
    clause = _clauses(toks)
    item = _clauses(toks, _ITEM_BOUNDARY)
    words = [t[1].lower() if t[0] == "word" else "" for t in toks]
    cont = [_content(t[1]) if t[0] == "word" else () for t in toks]
    n = len(toks)

    def in_clause(i, j):  # tokens i..j-1 share a clause
        c = clause[i]
        return c >= 0 and all(clause[x] == c for x in range(min(i, j), max(i, j)))

    # "Of the 8 flagged hours, none falls ...": the lead-in names what its clauses count (#336)
    lead_in: set = set()
    if not fact and n > 2 and words[0] == "of":
        lead_in = {s for x in range(n) if clause[x] == clause[0] for s in cont[x]}

    def clause_words(i) -> set:
        c = clause[i]
        return {s for x in range(n) if clause[x] == c for s in cont[x]} | lead_in

    def hypothetical(k) -> bool:
        if k and words[k - 1] == "to":
            return True
        x = k - 1
        while x >= 0 and clause[x] == clause[k]:
            if words[x] in _HYPO:
                return True
            x -= 1
        return False

    def said_of(k) -> frozenset:  # what a whole count says of them, without what it counts
        words = frozenset(clause_words(k)) - _GENERIC - {"all", "every", "each"}
        return words - (_NOUN_STEMS - _VERDICT_NOUNS)

    def negated_before(k) -> int:
        back = [x for x in range(max(0, k - 3), k) if in_clause(x, k + 1)]
        return next((x for x in reversed(back) if _negates(words[x])), -1)

    def qadd(qc, head, said, k):
        # (#341) with what qualifies its noun: a fact's own words of it ("the 1671 free-cooling
        # hours": free-cooling), a sentence's every word of its clause, which must hold them
        if fact:
            quals = _quals(toks, words, cont, clause, k)
        else:
            share = any(q.unit == "%" for q in p.qty)  # a share of it given ("19.1% of ...")
            those = any(w in ("those", "these") for w in words)
            quals = frozenset(
                clause_words(k)
                | ({"%share"} if share else set())
                | ({"%those"} if those else set())
            )
        p.quant_of.append((qc, head, said, quals))

    for s in cont:
        p.words.update(s)
    # a figure is a claim's only where its own clause says so ("the claim states 15%, and the
    # retrofit saved 15%": the second is a measured statement)
    claimed = {
        clause[x]
        for x in range(n)
        if re.split(r"['’]", words[x])[0] in _CLAIM_WORDS and clause[x] >= 0  # "the claim's"
    }
    # "The 12% is not a measured result": a figure said not to be measured is a claim's (#341)
    claimed |= {
        clause[x]
        for x in range(n)
        if words[x] in ("measured", "computed", "calculated")
        and clause[x] >= 0
        and any(_negates(words[y]) for y in range(max(0, x - 3), x) if clause[y] == clause[x])
    }
    # "The claim names 2017 [A1], 12% [A2] and 2016 [A3]": a list of figures after it goes on
    # with its clause (#338)
    for cl in range(max(clause, default=0) + 1):
        if cl - 1 in claimed and cl not in claimed:
            xs = [x for x in range(n) if clause[x] == cl]
            colon = bool(xs) and xs[0] > 0 and toks[xs[0] - 1][1] == ":"  # "The claim: it ..."
            if colon or (
                xs
                and any(toks[x][0] == "num" for x in xs)
                and not any(cont[x] and words[x] not in _UNITS for x in xs)
            ):
                claimed.add(cl)
    # "The 12% figure: it is the claim's own number": a label of the figure before it, too
    for cl in sorted(claimed):
        xs = [x for x in range(n) if clause[x] == cl - 1]
        if (
            xs
            and xs[-1] + 1 < n
            and toks[xs[-1] + 1][1] == ":"
            and any(toks[x][0] == "num" for x in xs)
            and not any(
                cont[x] and words[x] not in _UNITS and words[x] not in _FIGURE_WORDS for x in xs
            )
        ):
            claimed.add(cl - 1)
    p.qty[:] = [
        replace(q, claim=True) if 0 <= q.at < n and clause[q.at] in claimed else q for q in p.qty
    ]
    _figure_words(p, toks, cont, words, clause, fact)
    if fact:  # (#341) a share's qualifiers, read with it as a quantifier of its noun
        for q in p.qty:
            if q.unit == "%" and 0 <= q.at < n:
                p.share_quals[q.at] = _quals(toks, words, cont, clause, q.at)
    if fact:  # "corrected ... by -3.0 °F": a correction (#336)
        corr = set()
        for q in p.qty:
            x = q.at - 1
            while x >= 0 and toks[x][1] in "+-":
                x -= 1
            if (
                x >= 0
                and words[x] == "by"
                and any("correct" in cont[y] for y in range(max(0, x - 12), x))
            ):
                corr.add(q.at)
        p.qty[:] = [replace(q, flip=True) if q.at in corr else q for q in p.qty]
    else:  # "with the +3.0 °F bias taken off": that correction (#336)
        took = any(
            (
                words[x] in ("taken", "take", "takes", "taking", "took", "backed", "back")
                and x + 1 < n
                and words[x + 1] in ("off", "out")
            )
            or words[x] in ("removed", "remove", "removing", "subtracted", "subtract")
            for x in range(n)
        )
        if took:
            p.qty[:] = [
                replace(q, flip=True)
                if q.at >= 0
                and q.sign in ("+", "-")
                and any(
                    words[x] in ("bias", "offset")
                    for x in range(max(0, q.at - 4), min(n, q.at + 5))
                    if clause[x] == clause[q.at]
                )
                else q
                for q in p.qty
            ]
    negated: set = set()  # token indices inside a negation
    zeroed: set = set()  # clauses with a zero in them: a verdict after it is what it counts
    last_noun = ""
    q_at: dict = {}
    for q in p.qty:  # a figure as the text writes it (not the counted thing _fill gave it)
        if q.at >= 0:
            q_at.setdefault(q.at, q)
    # "HW-leak 0% / CHW-leak 0% of the samples": a share listed before one that says what it is
    # of is of that too, for its zero (a fact's figures have it already, from _fill)
    share_of: dict = {}
    for a, b in zip(p.qty, p.qty[1:]):
        if a.unit == "%" == b.unit and not a.base and b.base and 0 <= a.at < b.at:
            between = toks[a.at + 1 : b.at]
            if not any(t[0] == "sym" and t[1] in ",;:()" for t in between) and (
                sum(1 for t in between if t[0] == "word") <= 2
            ):
                share_of[a.at] = b.base
    last_word = max((x for x in range(n) if toks[x][0] in ("word", "num")), default=-1)
    pol_at: list = []
    for k in range(n):
        kind = toks[k][0]
        w = words[k]
        if kind == "num" or (kind == "word" and k in q_at):
            q = q_at.get(k)
            if q is not None and q.unit in _NOUNS.values():
                last_noun = q.unit
            if q is not None and not q.base and k in share_of:
                q = replace(q, base=share_of[k])
            reading = q is not None and not q.unit and (q.sign or "." in toks[k][1])
            if q is not None and q.value == 0 and q.unit == "%" and not q.base:
                # "CHW-leak 0%": what it is a share of left out; its label is not affirmed
                x = k - 1
                while x >= 0 and clause[x] == clause[k] and k - x <= 3:
                    negated.add(x)
                    x -= 1
                # "0% heating and 0% cooling leak": or the words after it, to the next figure
                # (#338)
                x = k + 1 + (k + 1 < n and toks[k + 1][1] == "%")
                while (
                    x < n
                    and clause[x] == clause[k]
                    and x - k <= 4
                    and toks[x][0] == "word"
                    and words[x] not in _CONJ
                    and words[x] != "of"
                ):
                    negated.add(x)
                    x += 1
            elif (
                q is not None
                and q.value == 0
                and not reading  # "bias +0.0": a reading, not a count of none (#332)
                and (q.unit in _COUNT_UNITS or not q.unit or q.base)
            ):
                seg = p.segs.get(k) if not fact else None
                near = clause_words
                if seg:  # a sentence's zero is read with its own figure's words (#332)

                    def near(_i, a=seg[0], b=seg[1]):
                        return {s for x in range(a, b) for s in cont[x]}

                neg = _zero(toks, k, q, cont, item, words, last_noun, fact, near, p.marks)
                if neg is not None:
                    p.negs.append(neg)
                    negated.update(_neg_span(k, neg, clause))
                    if neg.kind == "zero":
                        zeroed.add(clause[k])
            # "8 of the 8 flagged hours": the whole of them (#332)
            if q is not None and k + 1 < n and words[k + 1] == "of":
                j = k + 2
                while j < n and words[j] in ("the", "its", "their", "these", "those"):
                    j += 1
                if _number_at(toks, words, j) == q.value and q.value:
                    p.wholes.add(q.value)
                    p.whole_words.setdefault(q.value, said_of(k))
            if kind == "num" and k and toks[k - 1][1] == "#" and toks[k][1].isdigit():
                p.ranks.add(int(toks[k][1]))  # "is #1"
                p.said_ranks.add(int(toks[k][1]))
            continue
        if kind != "word":
            continue
        nxt = words[k + 1] if k + 1 < n else ""
        # a verdict, with its polarity (a negation just before it in its clause)
        cls = _VERDICT.get(w)
        if cls is not None and nxt in _SETTING:
            cls = None  # "the fault threshold"
        elif (
            cls is not None
            and nxt in ("or", "and", "/")
            and k + 3 < n
            and words[k + 2] in _VERDICT
            and words[k + 3] in _SETTING
        ):
            cls = None  # (0112-cite16) "a warn or fault threshold": both name settings
        if cls == "ok" and w.startswith("pass") and nxt in _PASSES_WHAT:
            cls = None  # "passes flow when closed"
        if cls == "confidence" and (
            nxt in ("level", "interval") or (k and toks[k - 1][1] == "%") or (nxt and nxt == "%")
        ):
            cls = None  # "at 90% confidence": a statistical level
        if cls == "certain" and k and words[k - 1] == "make":
            cls = None  # "make sure": advice
        if cls is not None and k and words[k - 1] in ("least", "most", "less", "more"):
            cls = None  # "the least trusted point": a rank or a comparison, not a verdict (#336)
        if cls is None and _still_holds(toks, words, k):
            cls = "persists"  # "remains valid", "still holds": the finding persists (#336)
        if cls is not None and k and _number_at(toks, words, k - 1) is not None:
            # "1 fault, 0 info": what a sentence's figure counts, matched with it (#332)
            cls = cls if fact else None
        if cls is not None and clause[k] in zeroed and not fact:
            cls = None  # "0 rules returned a fault", "no faults": the zero says it (#332)
        if cls is not None and not hypothetical(k):
            x = negated_before(k)
            if x >= 0:
                cls = _FLIP.get(cls, f"not {cls}")
            p.verdicts.add(cls)
            p.explains = p.explains or cls == "explained"
            p.vraw.setdefault(cls, f"{toks[x][1]} {toks[k][1]}" if x >= 0 else toks[k][1])
            # "the leaking_valve fault", "leaking_valve (fault)": the finding's name (#332)
            prev = toks[k - 1][1] if k else ""
            if prev == "(" and k > 1:
                prev = toks[k - 2][1]
            if not prev.startswith("QQ"):
                p.stated.add(cls)
        # a cause or an effect (#332): a claim even where hedged ("would clear")
        if (w, nxt) in _CAUSAL_PAIRS:
            x = negated_before(k)
            c = "persists" if x >= 0 else "explained"
            p.explains = p.explains or (w, nxt) not in _CAUSE_AFTER  # "accounts for" (#336)
            p.verdicts.add(c)
            p.stated.add(c)
            p.vraw.setdefault(c, f"{toks[x][1] + ' ' if x >= 0 else ''}{toks[k][1]} {nxt}")
        d = _DIRECTION.get(w)
        if d is not None and w.startswith(("fall", "fell")) and nxt in _PLACE:
            d = None  # "the spans fall on 2025-05-14", "fall outside the window"
        if d is not None and w in ("fall", "falls", "falling") and nxt in _COMPARE:
            d = None  # "no point falls below the trust floor": where it is, not a decrease (#339)
        if d == "down" and w.startswith(("sav", "avoid", "reduc")):
            # "avoided energy -21,825": a saving below zero is an increase (#339), in a fact
            # and in a sentence alike
            fig = None
            if k and words[k - 1] in ("negative", "minus"):
                d = "up"  # "a negative avoided energy", "negative savings": an increase (#339)
            # "avoided energy -21,825"; "the avoided energy shares of A and B were -15.6% and 2.5%":
            # a quantity named, its figure later in its clause (#340)
            reach = 13 if nxt in ("energy", "use", "consumption", "share", "shares") else 5
            for x in range(k + 1, min(n, k + reach)):
                if clause[x] != clause[k]:
                    break
                fig = q_at.get(x)
                if fig is not None and fig.sign == "±":
                    fig = None  # (0112-cite15) "its ± 125 band": the band, not the estimate
                    continue
                if fig is not None:
                    d = "up" if fig.sign == "-" and d == "down" else d
                    if not fact and not (k and words[k - 1] in ("negative", "minus")):
                        p.signed_dirs.append((x, k))  # its sign gives it, item by item (#340)
                    break
            if fig is None and d == "down":
                # (0112-cite15) "its avoided energy is negative": the sign said after it
                later = [words[x] for x in range(k + 1, min(n, k + 8)) if clause[x] == clause[k]]
                if "negative" in later:
                    d = "up"
            if (
                fig is None
                and d == "down"
                and w.startswith("avoid")
                and nxt == "energy"
                and k
                and (
                    words[k - 1] in ("its", "the", "their", "this", "that", "of", "whose")
                    or (words[k - 1] == "s" and k > 1 and toks[k - 2][1] in "'’")
                )
            ):
                d = "down?"  # (0112-cite15) "its avoided energy": the measure named, as a saving
            if (
                fig is None
                and d == "down"
                and w in ("saving", "savings")
                and not any(
                    words[x] in _SHOWS for x in range(max(0, k - 3), k) if clause[x] == clause[k]
                )
            ):
                # "this saving is for information only": the result named, a decrease unless
                # a fact gives it below zero (:class:`_FactClaims`); a sentence's is a fact's
                # that names its saving, whatever its sign
                d = "down?"
        if d in ("down", "down?") and w in ("saving", "savings") and nxt in _RESULT_NOUNS:
            d = None  # "has a savings result": the result named, no direction (#341)
        if d is None and not fact:
            d = _saving_words(words, k, n)  # (#341) "ran below its baseline", "went down", ...
        if (
            d is None
            and not fact
            and w in _DOWN_WORDS
            and any(words[x] in _ENERGY for x in range(k + 1, min(n, k + 4)))
        ):
            d = "down"  # "cut its energy use", "lowered its consumption" (#340)
        if d is None and not fact and w in ("more", "less") and nxt in _ENERGY:
            d = "up" if w == "more" else "down"  # "used less energy in 2017" (#340)
        if d is None and w in ("more", "less", "fewer") and not fact:
            # "used more energy than its baseline": an increase on its baseline (#339)
            ahead = words[k + 1 : k + 6]
            if (
                "than" in ahead
                and ahead.index("than") <= 3
                and any(x.startswith("baseline") for x in words[k + 2 : k + 8])
            ):
                d = "up" if w == "more" else "down"
        if d in ("up", "down") and negated_before(k) >= 0:
            d = f"not {d}"  # "did not save energy": an increase or nothing saved (#339)
        if d is not None and not hypothetical(k):
            p.dirs.add(d)
        if w in _CLAIM_WORDS:
            p.claim = True
        pol = _POLAR.get(w)
        if w in ("above", "below") and (
            k + 1 >= n or toks[k + 1][1] in ",;:.)]!?" or nxt in ("and", "or", "but")
        ):
            pol = None  # "the figures above", "see below": a place in the text (#336)
        if w == "same" and nxt in _WHEN_NOUNS:
            pol = "same"  # "on the same days as" against "on other days than" (#332)
        elif w in ("other", "different") and nxt in _WHEN_NOUNS:
            pol = "other"
        if (
            pol is None
            and not fact
            and k
            and words[k - 1] in ("read", "reads", "reading", "biased")
        ):
            # "reads warm", "reads cold": a reading's direction in other words (#341)
            pol = {"warm": "high", "hot": "high", "cold": "low", "cool": "low"}.get(w)
        if not fact and w in ("above", "over", "below", "under") and k:
            # (0112-cite15) "reads under its reference", "reads 3.0 °F below it": a reading's
            # high or low, with only its figure and unit between
            x = k - 1
            while x >= 0 and (toks[x][0] in ("num", "sym") or words[x] in _UNITS):
                x -= 1
            if (
                x >= 0
                and words[x] in ("read", "reads", "reading", "biased")
                and (
                    "referenc" in {_stem(v) for v in words[k + 1 : k + 5]}
                    or words[k + 1 : k + 2] in (["it"], ["them"])
                )
            ):
                pol = "high" if w in ("above", "over") else "low"
        if (
            pol is None
            and not fact
            and w in ("track", "tracks", "tracked", "tracking")
            and "reference" in words[k + 1 : k + 4]
        ):
            pol = "agrees"  # (round 11) "tracks its reference": it agrees with it
        if pol is not None:
            p.polar.add(pol)
            pol_at.append((k, pol))
            if pol in ("high", "low") and k and words[k - 1] in _READS and not fact:
                p.read_dirs.add(pol)  # "reads high": a direction a cited fact must state (#340)
        qc = _QUANT.get(w)
        if w in ("all", "every", "each") and not (k and words[k - 1] in ("at", "after", "in")):
            j = k + 1  # "all 11 points", "each of the 8", "every one of the 37" (#332)
            while j < n and words[j] in ("of", "the", "its", "their", "these", "those", "one"):
                j += 1
            v = _number_at(toks, words, j)
            year = (
                v is not None
                and j < n
                and re.fullmatch(r"\d{4}", toks[j][1]) is not None
                and 1900 <= v <= 2100
                and not (
                    j + 1 < n and (_counted(words[j + 1]) or _counted(words[j + 1].split("-")[-1]))
                )
            )  # "for all of 2018": a year, read as a stretch of time (#341)
            if v and (w == "all" or nxt in ("of", "one")) and not year:
                p.wholes.add(v)
                p.whole_words.setdefault(v, said_of(k))
        if qc is not None and hypothetical(k) and not fact:
            qc = None  # "confirm whether the valves are shut all the time": not a claim (#340)
        if qc == "all" and not (
            k
            and words[k - 1] in ("at", "after", "of", "above", *(("in",) if fact else ()))
            and not (w == "every" and words[k - 1] == "at")  # (#344) "at every hour"; "at all"
        ):
            # (#341) a sentence's "in all hours", "in every hour" is a quantifier; a fact's "6
            # results in all" is none
            # "all of the samples", "all 4 issues", "every check": not "all good"
            after = words[k + 2] if k + 2 < n else ""
            if nxt == "of" and after in ("it", "them", "this", "that"):
                pass  # "all of it": a share of one whole, not a count of things
            elif k + 1 < n and toks[k + 1][0] == "num":
                # "all 14 are untrusted": the figure is checked, as a whole one; a fact's "all
                # 2,016 valid samples" says all of its samples (#340)
                if fact and w == "all":
                    qadd("all", *_quant_head(toks, words, cont, k, toks[k][1]), k)
            elif _whole_of(toks, words, k):
                pass  # "all of the 17 points", "every one of the 17": checked as a whole (#336)
            elif k + 2 < n and toks[k + 1][1].startswith(_NAME) and toks[k + 2][1] in ("'", "’"):
                # "All AHU-1's points", "every AHU-1's valve": its noun after the possessive (#341)
                p.quant.add("all")
                qadd("all", *_quant_head(toks, words, cont, k, toks[k][1]), k)
            elif w == "every" or nxt in _ALL_BEFORE:
                p.quant.add("all")
                qadd("all", *_quant_head(toks, words, cont, k, toks[k][1]), k)
            elif _FAMILY.get(nxt) and not fact:
                pass  # "all ok", "all trusted": a label, read with the counts (#338)
            elif _counted(nxt) or nxt.endswith("s"):
                p.quant.add("all")
                qadd("all", *_quant_head(toks, words, cont, k, toks[k][1]), k)
            elif not fact and _number_at(toks, words, k + 1) is None:
                # "in all occupied hours", "all both-valves-shut samples": its noun after the
                # words that qualify it (#341)
                head, said = _quant_head(toks, words, cont, k, toks[k][1])
                last = said.split()[-1].lower() if said.split() else ""
                if (
                    head
                    and (_counted(last) or _item_noun(last) or last in _TIME_WORDS)
                    and last not in _VERDICT_WORD
                    and not _FAMILY.get(last)
                ):
                    p.quant.add("all")
                    qadd("all", head, said, k)
        elif qc == "most" and (
            nxt == "of"
            or _noun(nxt)
            or w == "majority"
            or (nxt.endswith("s") and not nxt.endswith(("ous", "ss")))  # "most tenants" (#340)
        ):
            if not (k and words[k - 1] in ("the", "at")):
                p.quant.add("most")
                qadd("most", *_quant_head(toks, words, cont, k, toks[k][1]), k)
        elif w in _COMPLETE and not hypothetical(k) and negated_before(k) < 0:
            # "the complete answer", "the whole window", "is complete" (#340): a completeness
            # word is "all" said of its noun (or of its clause's subject)
            head, said = _quant_head(toks, words, cont, k, toks[k][1])
            if not head:
                head, said = _subject_head(toks, words, cont, clause, k, toks[k][1])
            if head == "data":
                head = "coverag"  # "complete data": its coverage is all of the window
            if head or not fact:
                p.quant.add("all")
                if fact and _share_base(toks, words, k):
                    # "coverage 19.1% of the whole window": what a share is of (#341), so it says
                    # the whole window only to a sentence that gives a share of it too
                    p.quant_of.append(("all", head, said, frozenset({"%share"})))
                else:
                    qadd("all", head, said, k)
        rank, stated = _rank(toks, words, k)
        p.ranks.update(rank)
        if stated:
            p.said_ranks.update(rank)
        sup = _superlative(toks, words, cont, k)
        if sup is not None:
            p.sups.append(sup)
        if _negates(w) and not (
            nxt in ("only", "just")
            or (nxt in ("more", "less", "fewer") and k + 2 < n and words[k + 2] == "than")
            or hypothetical(k)  # "whether they are not stuck", "should not be replaced"
        ):
            if w in ("none", "nothing", "nobody"):  # a fact's reaches past a parenthesis
                neg = _none_of(toks, k, cont, item, words, last_noun, fact, clause_words, p.marks)
            else:
                neg = _negation(
                    toks, k, cont, clause, words, last_noun, fact, clause_words, p.marks
                )
            if neg is not None:
                p.negs.append(neg)
                negated.update(_neg_span(k, neg, clause))
                if neg.kind == "zero":
                    zeroed.add(clause[k])
            elif k == last_word and not fact:
                # "<the fact's words> -- not": a closing "not" denies all before it (#332)
                p.negs.append(_Neg(frozenset({"--"}), "--", "frame", toks[k][1]))
    for k in range(n):
        if k not in negated:
            p.affirmed.update(cont[k])
    p.polar_aff.update(pol for k, pol in pol_at if k not in negated)
    if not fact:
        _baseline_signs(p, toks, words, clause)
    _counts(p, toks, words, cont, clause, item, fact)
    if not fact:
        _sets(p, toks, words, cont, clause)
        _alls(p, toks, words, cont, clause)
    _causes(p, toks, words, cont, clause, fact)
    if fact:  # a count given again, and the words of its later mentions
        at: dict = {}
        for q in sorted(q_at.values(), key=lambda q: q.at):
            if q.value and q.role == "result":
                at.setdefault(q.value, []).append(q)
        for v, qs in at.items():
            if len(qs) > 1:
                p.whole_words[v] = frozenset().union(*(q.pre | q.post for q in qs[1:]))


_CAUSAL_PAIRS = frozenset(_CAUSAL)
#: what a label before a colon may call its figure ("The 12% figure: ...", #338)
_FIGURE_WORDS = frozenset("figure number value share percentage".split())
#: a cause named after its effect (#336): "declined because of the untrusted input", "is due to
#: the offset"; a fact states one with these or a bare "because"
_CAUSE_AFTER = frozenset(
    {
        ("due", "to"),
        ("caused", "by"),
        ("because", "of"),
        ("attributable", "to"),
        ("results", "from"),
        ("explained", "by"),
    }
)


def _baseline_signs(p: _Parsed, toks, words, clause) -> None:
    """ "used 15.6% more energy than its baseline", "used more energy than their baselines, by
    15.8% and 15.6%": the figure is an avoided energy below zero, as an M&V fact gives it (#340);
    "less" keeps its sign."""
    n = len(toks)

    def than_baseline(k):  # "more" at k, then "than" and "baseline" close after it
        ahead = words[k + 1 : k + 7]
        return "than" in ahead and any(w.startswith("baseline") for w in words[k + 2 : k + 10] if w)

    more = [k for k in range(n) if words[k] in ("more", "less") and than_baseline(k)]
    if not more:
        return
    out = []
    for q in p.qty:
        k = q.at
        if q.sign or k < 0 or q.unit not in ("%", ""):
            out.append(q)
            continue
        after = [x for x in more if k < x <= k + 3 and clause[x] == clause[k]]
        before = [
            x
            for x in more
            if x < k and "by" in words[x:k] and all(t[1] not in (".", ";") for t in toks[x:k])
        ]
        hit = (after or before[-1:])[:1]
        if hit and words[hit[0]] == "more":
            q = replace(q, sign="-")
        out.append(q)
    p.qty[:] = out


def _causes(p: _Parsed, toks, words, cont, clause, fact: bool) -> None:
    """The causes a text states, as ``(said, effect stems, cause stems)`` (#336): a fact's
    "declined because an input scored below the trust floor ...", a sentence's "declined
    because of its untrusted input" (or, opening its clause, "Because of the untrusted input,
    the check declined")."""
    n = len(toks)
    for k in range(n):
        w, nxt = words[k], words[k + 1] if k + 1 < n else ""
        if (w, nxt) not in _CAUSE_AFTER and not (fact and w == "because"):
            continue
        m = k + (1 if w == "because" and nxt != "of" else 2)
        if fact:  # its sentence: what comes before the marker is the effect
            cause, effect = range(m, n), range(0, k)
        else:
            end = m
            while end < n and clause[end] == clause[k]:
                end += 1
            cause = range(m, end)
            opens = not any(cont[x] for x in range(k) if clause[x] == clause[k])
            effect = range(end, n) if opens else range(0, k)
        p.causes.append(
            (
                f"{toks[k][1]} {nxt}",
                frozenset(s for x in effect for s in cont[x]),
                frozenset(s for x in cause for s in cont[x]),
            )
        )


#: what starts another clause inside a counted thing's predicate (#336)
_SUBORDINATE = _RELATIVE | frozenset(
    "when while whereas but although though because so since if unless as".split()
)
#: the comparisons a predicate of a counted thing may be ("are below 90%", #336)
_COMPARE = frozenset("above below under over outside beyond".split())
#: what may stand before a counted thing said as a whole (#336): "the 8 flagged hours"
_DEFINITE = frozenset("the these those its their".split())
#: what ends the walk back over a counted thing's own words ("the 8 flagged hours")
_NP_STOP = _DEFINITE | frozenset(
    "of out all every each both none no zero not any single a an one some most many few "
    "several".split()
)


def _quantifier(toks, words, y: int):
    """``(how, k, start)`` of a quantifier ending at token ``y`` (#336): "all", "each", "every
    one" (all of them), "both" (all 2), "none", "no", "zero", "not one", "not a single (one)",
    "not any" (none), a number (that many), else None."""
    if y >= 1 and toks[y][1] == "%" and toks[y - 1][0] == "num":
        return "pct", _decimal(toks[y - 1][1]), y - 1  # "86.5% of the samples" (#338)
    if y < 0 or toks[y][0] == "sym":
        return None
    w = words[y]
    back = [words[x] if x >= 0 else "" for x in (y - 1, y - 2, y - 3)]
    if w in ("all", "each", "every"):
        return "all", None, y
    if w == "one" and back[0] in ("each", "every"):
        return "all", None, y - 1
    if w == "both":
        return "all", Decimal(2), y
    if w in ("none", "no", "zero", "neither", "nor"):
        return "none", Decimal(0), y
    if w == "one" and back[0] == "not":
        return "none", Decimal(0), y - 1
    if w == "one" and back[:3] == ["single", "a", "not"]:
        return "none", Decimal(0), y - 3
    if w == "single" and back[:2] == ["a", "not"]:
        return "none", Decimal(0), y - 2
    if w == "any" and back[0] == "not":
        return "none", Decimal(0), y - 1
    if w in ("some", "several", "many") or (w == "few" and back[0] == "a"):
        return "some", None, y - (w == "few")
    if w == "most":
        return "most", None, y
    if w in ("half", "quarter"):  # "at least half of the 11", "fewer than half of the 106"
        f = Decimal("0.5") if w == "half" else Decimal("0.25")
        if back[0] == "a":  # "fewer than a quarter of the 106" (#339)
            y -= 1
            back = [*back[1:], words[y - 3] if y >= 3 else ""]
        if back[:2] == ["least", "at"]:
            return "frac>=", f, y - 2
        if back[:2] == ["most", "at"]:
            return "frac<=", f, y - 2
        if back[0] == "than" and back[1] in ("more", "greater"):
            return "frac>", f, y - 2
        if back[0] == "than" and back[1] in ("fewer", "less"):
            return "frac<", f, y - 2
        if back[0] in ("over", "above"):
            return "frac>", f, y - 1
        if back[0] in ("under", "below"):
            return "frac<", f, y - 1
        return "frac", f, y
    v = _number_at(toks, words, y)
    if v is not None:
        return "num", v, y
    return None


def _counts(p: _Parsed, toks, words, cont, clause, item, fact: bool) -> None:
    """What the text says of each counted thing as a whole, none or a part (#336), as
    :class:`_Count`: "all 11 points", "the 8 flagged hours ... all fall" (a quantifier after
    the noun), "The 11 points are trusted" (none given: the definite "the 11" is all of them),
    "8 out of 8", "both", "none of the 8", "no rule", "not a single fault", "20 of the 106". A
    fact's are those it says with a quantifier: none, a part of a total, or all of them."""
    n = len(toks)
    groups = _clauses(toks, _LIST_BOUNDARY)
    seen: dict = {}  # (a fact's) the first count of each counted thing: what a later one is of
    # "Of the 11 points, all are trusted": a quantifier standing alone is of the lead-in's
    lead_noun, lead_n = "", None
    if not fact and words[:1] == ["of"]:
        y = 1 + (n > 1 and words[1] in _DEFINITE)
        v = _number_at(toks, words, y) if y < n else None
        if v is not None and y + 1 < n:
            for z in range(y + 1, min(n, y + 5)):  # "Of the 37 judged both-valves-shut samples"
                if _counted(words[z]) or not cont[z]:
                    lead_noun = _counted(words[z])
                    break
            lead_n = v
    for j in range(n):
        alone = (
            not fact
            and toks[j][0] == "word"
            and words[j] in ("nothing", "none", "all", "each", "both")
            and not (j + 1 < n and (words[j + 1] in ("of", "the") or _counted(words[j + 1])))
            and not (j + 1 < n and toks[j + 1][0] == "num")
        )
        after_lead = bool(lead_noun) and j > 0 and toks[j - 1][1] in (",", ":")
        if alone and words[j] in ("all", "each", "both") and not after_lead:
            alone = False  # "516 gaps in all", "costs 5 each"
        # "3 points are suspect and none is trusted", "21 are trusted and the rest are
        # untrusted": of what the count before it counts (#339)
        before = [q for q in p.qty if 0 <= q.at < j and q.unit in _NOUNS.values()]
        after_and = (
            bool(before)
            and j > 0
            and (
                words[j - 1] in ("and", "but", "while")
                or (toks[j - 1][1] == "," and words[j] in ("none", "nothing"))
            )
        )
        is_rest = (
            not fact
            and bool(before)
            and words[j] in ("rest", "others", "remainder")
            and j >= 2
            and words[j - 1] == "the"
            and words[j - 2] in ("and", "but", "while", ",")
        )
        if alone:
            # "Of the 11 points, all are trusted": of the lead-in's; "Nothing failed": of
            # anything (#336)
            noun = lead_noun if after_lead else "thing"
            if not after_lead and after_and and words[j] in ("none", "nothing"):
                noun = before[-1].unit
        elif is_rest:
            noun = before[-1].unit
        elif toks[j][0] != "word" or not cont[j]:
            continue
        else:
            noun = _counted(words[j])
            if (
                noun in _VERDICT_UNITS
                and not words[j].endswith("s")
                and j
                and (set(cont[j - 1]) & _GENERIC or (words[j - 1] == "all" and not fact))
            ):
                noun = ""  # "all returned ok", "returned a fault", "all ok": a label (#338)
        if not noun:
            continue
        i = j - 1  # its own words: "the 8 flagged hours", "both suspect points"
        while (
            i >= 0
            and i > j - 5
            and clause[i] == clause[j]
            and toks[i][0] == "word"
            and words[i] not in _NP_STOP
            and _word_number(words[i]) is None
            and (cont[i] or toks[i][1].startswith("QQ"))
            and not _counted(words[i])
        ):
            i -= 1
        mods_at = range(i + 1, j)
        how, k, total, start = "", None, None, i
        v = _number_at(toks, words, i) if i >= 0 else None
        if is_rest:
            how, k, total, start = "rest", before[-1].value, None, j - 1
        elif alone:
            how, start, v = ("none" if words[j] in ("nothing", "none") else "all"), j, None
            k = Decimal(0) if how == "none" else (Decimal(2) if words[j] == "both" else lead_n)
            total = lead_n if noun == lead_noun else None
        elif v is not None and not (words[i] == "one" and i and words[i - 1] == "not"):
            x, det = i - 1, False
            while x >= 0 and words[x] in _DEFINITE:
                det, x = True, x - 1
            if x >= 0 and words[x] == "of":
                y = x - 1 - (x >= 1 and words[x - 1] == "out")
                q = _quantifier(toks, words, y)
                if q is not None:
                    how, k, start = q
                    how, k, total = ("part", k, v) if how == "num" else (how, k, v)
                    if how in ("some", "most") and fact:
                        how = ""
                    if how == "all":
                        k = v
                    if how == "part" and k == v:
                        how = "all"
                    if how == "pct" and k in (0, 100) and fact:  # "100% of the 1628 hours"
                        how, k = ("none", Decimal(0)) if k == 0 else ("all", v)
                        if k:
                            p.wholes.add(k)  # all 1628 of them
            elif x >= 0 and words[x] == "all":
                how, k, total, start = "all", v, v, x
            elif det:
                how, k, total, start = "def", v, v, x + 1
            else:
                how, k = "count", v
        else:
            x, det = i, False
            while x >= 0 and words[x] in _DEFINITE:
                det, x = True, x - 1
            if not fact and x >= 2 and words[x] == "s" and toks[x - 1][1] in ("'", "’"):
                det, x = True, x - 3  # "fac-b's equipment": its, all of it (#338)
            q = _quantifier(toks, words, x - 1 if det and x >= 0 and words[x] == "of" else x)
            if det and x >= 0 and words[x] == "of" and q is not None:
                how, k, start = q
                how = "part" if how == "num" else how
            elif q is not None and q[0] in ("some", "most") and not det:
                how, k, start = q
            elif q is not None and q[0] != "num" and (not det or q[0] == "all"):
                how, k, start = q
            elif det and (words[j].endswith("s") or words[j] == "equipment"):
                how, start = "def", x + 1
            elif not fact and q is None and words[j].endswith("s") and _there_be(words, i + 1):
                how, start = "some", i + 1  # "There are flagged hours in the window" (#338)
        if not how or (fact and (how == "def" or (k is None and how != "none"))):
            continue
        if fact and how == "count":  # "2 point(s) are below 90%" of "24 points ...": a part
            head = seen.get(noun)
            how, total = "part", head if head is not None and k is not None and head >= k else None
        if k is not None:
            seen.setdefault(noun, k)
        # what it says of them: from its first verb (else its first word, or a comparison) to
        # its list item's end (past a parenthesis) or the figure it ends with ("are below 90%");
        # a quantifier after the noun ("are all trusted", "all fall", ", all of them,") says
        # all of them
        rest: list = []
        fig, x = "", j
        if x + 1 < n and toks[x + 1][1] == "(":  # "hours (OAT < 60°F)": a qualifier (#338)
            close = next((y for y in range(x + 2, n) if toks[y][1] == ")"), -1)
            x = close if close > 0 else x
        while x + 1 < n:
            x += 1
            if (  # ", all of them,": what it says of them goes on after it
                toks[x][1] == ","
                and x + 4 < n
                and words[x + 1] in ("all", "both", "each")
                and words[x + 2] == "of"
                and words[x + 3] in ("them", "these", "those")
                and toks[x + 4][1] == ","
            ):
                x += 4
                continue
            if item[x] != item[j] or (rest and words[x] in _SUBORDINATE):
                break  # "neither unit fails where its peer passes": not what it says of them
            if toks[x][0] == "num" or _number_at(toks, words, x) is not None:
                fig = next((f"#{q.show()}" for q in p.qty if q.at == x), "")
                break
            rest.append(x)
        lead_at = next(  # "the rest are suspect or untrusted": a label is not its verb (#340)
            (
                x
                for x in rest
                if cont[x] and _verbish(words[x]) and not (is_rest and _FAMILY.get(words[x]))
            ),
            -1,
        )
        if lead_at < 0:
            lead_at = next((x for x in rest if cont[x] or words[x] in _COMPARE), -1)
        back_lead = False
        if lead_at < 0:
            # "The rule flagged 8 hours (32 of 37 judged samples, 86.5%)", "mechanical cooling
            # ran 42% of the 1672 free-cooling hours": what the clause before it says (#338)
            back = []
            x = start - 1
            while x >= 0 and toks[x][1] not in (";", ":", ".", "!", "?", "|"):
                if toks[x][0] == "word" and cont[x] and not _counted(words[x]):
                    back.append(x)
                x -= 1
            lead_at = next((x for x in back if _verbish(words[x])), -1)
            back_lead = lead_at >= 0
        late = [
            x
            for x in [*rest, *range(rest[-1] + 1 if rest else j + 1, min(n, j + 12))]
            if groups[x] == groups[j]
            and words[x] in (("all", "both") if how == "count" else ("all", "both", "each"))
            and (
                (lead_at < 0 or x < lead_at)
                or (x + 2 < n and words[x + 1] == "of" and words[x + 2] in ("them", "these"))
            )
            and not (x + 1 < n and (_counted(words[x + 1]) or words[x + 1] in _DEFINITE))
            and words[x - 1] not in ("in", "at", "after", "above")  # "516 gaps in all"
        ]
        if late and not fact:
            p.late_at.add(late[0])
        if late and how in ("def", "count"):
            how = "all"
            k = Decimal(2) if words[late[0]] == "both" and k is None else k
        if lead_at >= 0 and lead_at < start:
            pred_at = sorted(back)  # what the clause before it says
        else:
            pred_at = [x for x in rest if lead_at >= 0 and x >= lead_at]
        both = words[start] == "both" or (late and words[late[0]] == "both")
        if how == "all" and k is not None and not fact and not both:  # a whole count (#332)
            p.wholes.add(k)
            said = {s for x in (*mods_at, *pred_at) for s in cont[x]} - _GENERIC
            said -= {"all", "every", "each", "both"} | (_NOUN_STEMS - _VERDICT_NOUNS)
            p.whole_words.setdefault(k, frozenset(said))
        own = [*mods_at, j] if noun in _VERDICT_UNITS or _FAMILY.get(words[j]) else [*mods_at]
        x, subject = start - 1, True  # no verb before it in its clause
        if _there_be(words, start):
            x = -1  # "There were 8 flagged hours in the window": what the clause says of them
        while x >= 0 and clause[x] == clause[j] and subject:
            subject = not (toks[x][0] == "word" and (words[x] in _STATING or _verbish(words[x])))
            x -= 1
        p.counts.append(
            _Count(
                how,
                k,
                total,
                noun,
                frozenset(s for x in mods_at for s in cont[x]),
                frozenset(
                    [s for x in pred_at for s in cont[x] or ([words[x]] * (words[x] in _COMPARE))]
                    + ([fig] if fig and pred_at else [])
                )
                - {"all", "both", "each"},
                (cont[lead_at] or (words[lead_at],))[-1] if lead_at >= 0 else "",
                frozenset(f for x in own if (f := _family(words, x)) is not None),
                frozenset(f for x in pred_at if (f := _family(words, x)) is not None),
                _raw(toks, max(start, 0), lead_at if lead_at >= start else j, p.marks),
                subject,
                frozenset(
                    lab
                    for x in range(lead_at + 1, n)
                    if lead_at >= start and groups[x] == groups[j]
                    for fam, lab in [_family(words, x) or ("", "")]
                    if fam == "verdict"
                ),
                back_lead,
            )
        )


#: the items a sentence may say "both", "each" or "all" of (#338, #339): word -> its kind, what
#: tells two of them apart in the cited facts (an equipment, a point, a meter, a facility)
_ITEM_NOUNS = {
    **{
        w: "equip"
        for w in (
            "ahu rtu vav fcu mau doas unit equipment handler chiller boiler pump tower box logger"
        ).split()
    },
    # a reference comparison is of one point (#339): "each reference comparison passed"
    **{w: "point" for w in "point sensor valve damper comparison".split()},
    "meter": "meter",
    **{w: "facility" for w in "facility building site".split()},
}
#: a word after an item noun that makes it a modifier, not a set ("the facilities list", #339)
_TOOL_NOUNS = frozenset(
    (
        "list listing lists tool tools table tables view page output summary call data report "
        "reports index catalog registry name names id ids count counts"
    ).split()
)
#: what may stand just before names joined by "and" and not make them a set (#339): "between A
#: and B", "A vs B", "more than A and B"
_NOT_A_SET = frozenset("between than vs versus from like unlike except besides".split())
#: what starts a clause of its own after a set's verb: what is said of the set ends there (#339)
_SET_END = frozenset("but while whereas although though except unless because since".split())
#: auxiliaries a negated set's verb may be (#339): its "not" goes after one, else "does not"
_AUX = frozenset(
    (
        "is are was were has have had does do did can could will would shall should may might must"
    ).split()
)


def _item_noun(word: str) -> str:
    """``word`` as an item of :data:`_ITEM_NOUNS` in the singular ("AHUs" -> "ahu", "boxes" ->
    "box", "facilities" -> "facility", "AHU's" -> "ahu"), or ""."""
    w = re.sub(r"['’]s$", "", word.lower())
    for cand in (
        w,
        w[:-1] if w.endswith("s") else "",
        w[:-2] if w.endswith("es") else "",
        w[:-3] + "y" if w.endswith("ies") else "",
    ):
        if cand and cand in _ITEM_NOUNS:
            return cand
    return ""


def _set_scope(toks, words, end: int, lead: bool) -> int:
    """The end (exclusive) of what a sentence says of a set whose words end at token ``end``
    (#339): the end of its sentence, a semicolon, a table cell, or a clause of its own after its
    verb ("..., but AHU-2 passes"); a lead-in's (a colon, a dash or a table cell after the set)
    runs on past it, to the end of the line."""
    n = len(toks)
    verb = strong = False
    x = end + 1
    while x < n:
        kind, tok, w = toks[x][0], toks[x][1], words[x]
        if kind == "sym" and tok in (";", ".", "!", "?"):
            break
        if kind == "sym" and tok == "|" and not lead:
            break
        if (
            tok == ":"
            and verb
            and not strong
            and x + 1 < n
            and (
                toks[x + 1][0] == "num"
                or (toks[x + 1][1] in ("+", "-") and x + 2 < n and toks[x + 2][0] == "num")
            )
        ):
            # "A/B oa_damper trust: 0.68/0.66": a label of the set before the colon, what follows
            # is said of the set (#341)
            lead, verb = True, False
            x += 1
            continue
        if verb and (
            w in _SET_END
            or tok == ":"
            or (tok == "," and x + 1 < n and words[x + 1] in ("and", "but", "so", "while"))
        ):
            break
        if kind == "word" and (_verbish(w) or w in _AUX or _VERDICT.get(w) or _DIRECTION.get(w)):
            strong = True
        if kind == "word" and (_verbish(w) or w in _AUX or _VERDICT.get(w) or _DIRECTION.get(w)):
            verb = True  # "warn", "fail", "differ" too: the first word of what is said of it
        elif kind == "word" and not tok.startswith("QQ") and w not in _FUNCTION:
            verb = True
        x += 1
    return x


def _lead_after(toks, x: int) -> bool:
    """Whether token ``x`` makes what stands before it a lead-in (#339): a colon, a table cell's
    bar or a dash ("AHU-1 and AHU-2: fault", "| AHU-1, AHU-2 | fault |")."""
    if x >= len(toks) or toks[x][0] != "sym":
        return False
    tok = toks[x][1]
    if tok in (":", "|", "—", "–"):
        return True
    if tok == "-" and x + 1 < len(toks) and toks[x + 1][1] == "-":
        return True  # "A, B -- fault": a dash typed as two hyphens (#340)
    return tok == "-" and (x + 1 >= len(toks) or toks[x + 1][2] > toks[x][3])


def _relative_after(toks, words, j: int) -> bool:
    """Whether a relative clause follows the noun at ``j`` (#340): "The AHUs, both of which pass
    ..., warn ...", "The AHUs, which fail ..., warn ..." (what it says is said of each item)."""
    n = len(toks)
    if j + 2 >= n or toks[j + 1][1] != ",":
        return False
    if words[j + 2] in ("which", "who", "that"):
        return True
    return words[j + 2] in ("both", "all", "each", "none", "neither") and words[j + 3 : j + 5] in (
        ["of", "which"],
        ["of", "whom"],
    )


def _np_end(toks, words, j: int) -> int:
    """The token after the noun phrase a set's noun at ``j`` heads (#340): past a possessive and
    the names and nouns it owns ('The AHUs\' "supply_air_temp" points: ...')."""
    n, x = len(toks), j + 1
    if x < n and toks[x][1] in ("'", "’"):
        x += 1 + (x + 1 < n and words[x + 1] == "s")
        while (
            x < n
            and toks[x][0] == "word"
            and (
                toks[x][1].startswith("QQ")
                or _item_noun(words[x])
                or (x < j + 5 and _cont_word(words[x]))
            )
        ):
            x += 1
    return x


def _cont_word(w: str) -> bool:
    """Whether ``w`` is a word of a noun phrase: not a function word, a verb or an auxiliary."""
    return bool(w) and w not in _FUNCTION and not _verbish(w) and w not in _AUX


def _pred_at(toks, words, a: int, b: int) -> int:
    """The first token in ``a`` to ``b`` (exclusive) that is a verb: where what a negated set
    says of each item starts (#339), or -1."""
    for y in range(a, b):
        if toks[y][0] == "word" and (_verbish(words[y]) or words[y] in _AUX):
            return y
        if toks[y][0] == "sym" and toks[y][1] not in ("'", "’", '"'):
            return -1
    return -1


def _conjunct(toks, words, j: int):
    """``(start, end, name)`` of one part of a joined subject at token ``j`` (#339): a name
    (and an item noun after it: '"heat_valve" point'), or "the" and a singular item noun ("the
    heating valve", "the OA damper": ``name`` ""); else None."""
    n = len(toks)
    if toks[j][1].startswith(_NAME):
        end = j + (
            j + 1 < n and toks[j + 1][0] == "word" and _item_noun(words[j + 1]) == words[j + 1]
        )
        return j, end, toks[j][1]
    if words[j] not in ("the", "its", "their"):
        return None
    for y in range(j + 1, min(n, j + 5)):
        if (
            toks[y][0] != "word"
            or words[y] in _NP_STOP
            or _counted(words[y])
            and not _item_noun(words[y])
        ):
            return None
        noun = _item_noun(words[y]) or ("setpoint" if words[y] == "setpoint" else "")
        if noun and noun == words[y]:  # singular: "the heating valve", "the supply-air setpoint"
            if y + 1 < n and toks[y + 1][0] == "word" and _item_noun(words[y + 1]):
                continue
            return j, y, ""
    return None


def _sets(p: _Parsed, toks, words, cont, clause) -> None:
    """What a sentence says of every one of a set of items (#338, #339), as :class:`_Set`:
    "both AHUs", "each AHU", "each AHU's ...", "each of the 2 AHUs", "every unit", "all three
    AHUs", "the pair of AHUs", "the AHUs both / all / each ...", "The AHUs fail" and "fac-b's 7
    AHUs" (a definite plural opening its clause: all of them); negated: "neither AHU",
    "neither of the AHUs", "no AHU", "none of the AHUs", "not one of the AHUs"; names (or "the
    <item>") joined by "and", a comma or "neither ... nor", in any position (a colon, a dash or
    a table cell after them makes them a lead-in); "A has no leak, and B doesn't either"; and
    "both" or "each" with no noun ("Each fails it", "On both, ...")."""
    n = len(toks)

    def opens(a: int) -> bool:  # no content word before token ``a`` in its clause
        return a <= 0 or not any(cont[z] for z in range(0, a) if clause[z] == clause[a])

    def leads(a: int) -> bool:  # nothing but a conjunction before token ``a`` in its clause
        return a <= 0 or not any(
            toks[z][0] in ("word", "num") and words[z] not in ("and", "but", "so", "then", "while")
            for z in range(0, a)
            if clause[z] == clause[a]
        )

    named_at: set = set()  # the item nouns a named set reads ("the three meters A, B and C")
    consumed: set = set()  # the quantifiers a set with a noun took
    for j in range(n):
        noun = _item_noun(words[j]) if toks[j][0] == "word" else ""
        if not noun:
            continue
        if (
            j + 1 < n
            and toks[j + 1][0] == "word"
            and (_item_noun(words[j + 1]) or words[j + 1] in _TOOL_NOUNS)
        ):
            continue  # "the VAV boxes": the next word is the noun; "the facilities list"
        y = j + 1  # 'every tower "cw_flow" point': the point is the noun, the tower its own
        while y < min(n, j + 4) and toks[y][0] == "word" and not _verbish(words[y]):
            if _item_noun(words[y]) and clause[y] == clause[j]:
                break
            if not toks[y][1].startswith("QQ") and words[y] in _NP_STOP | _FUNCTION:
                y = n
                break
            y += 1
        if y < min(n, j + 4) and toks[y][0] == "word" and _item_noun(words[y]):
            continue
        base = re.sub(r"['’]s$", "", words[j])
        plural = base != noun and noun != "equipment"
        poss = base != words[j] or (
            plural and j + 1 < n and toks[j + 1][1] in ("'", "’") and toks[j + 1][2] == toks[j][3]
        )  # "each AHU's sensor", "both AHUs' sensors"
        i = j - 1  # its own words: "both supply air sensors", 'each "supply_air_temp" point'
        while (
            i >= 0
            and j - i <= 4
            and clause[i] == clause[j]
            and toks[i][0] == "word"
            and words[i] not in _NP_STOP
            and words[i] not in ("neither", "nor", "pair")
            and _number_at(toks, words, i) is None
        ):
            i -= 1
        k, how, neg = None, "", False
        v = _number_at(toks, words, i) if i >= 0 else None
        if v is not None:
            i -= 1
        x = i
        while x >= 0 and words[x] in ("the", "its", "their", "these", "those", "of", "one"):
            x -= 1
        q = words[x] if x >= 0 else ""
        has_of = any(words[y] == "of" for y in range(x + 1, i + 1))
        part = None  # "One of the two AHUs fails", "Two of the three VAVs fail": k of them (#340)
        if "one" in words[x + 1 : i + 1] and q not in ("each", "every", "not"):
            first = x + 1
            if not (
                plural
                and words[first] == "one"
                and first + 1 < n
                and words[first + 1] == "of"
                and opens(first)
            ):
                continue  # "one of the two AHUs" in another clause: a part, not each of them
            part = (first, Decimal(1))
        elif (
            plural
            and has_of
            and x >= 0
            and toks[x][0] in ("num", "word")
            and _number_at(toks, words, x) is not None
            and opens(x)
        ):
            part = (x, _number_at(toks, words, x))
        owner = x >= 2 and q == "s" and toks[x - 1][1] in ("'", "’")  # "fac-b's 7 AHUs" (#339)
        start = x
        if part is not None:
            how, k, start = "part", part[1], part[0]
        elif q == "both":
            how, k = "both", Decimal(2)
        elif q == "pair" and has_of:  # "the pair of AHUs" (#339)
            how, k = "both", Decimal(2)
            start = x - (x >= 1 and words[x - 1] in ("the", "a"))
        elif q in ("each", "every", "all") and (q != "every" or not plural or has_of):
            how, k = q, v
        elif q == "most" and plural:
            how = "most"  # "Most AHUs fail", "the majority of the AHUs": more than half (#340)
        elif q == "neither" or (q == "none" and has_of) or (q == "no" and not has_of):
            how, neg = q, True  # "neither AHU", "none of the AHUs", "no AHU" (#339)
            k = Decimal(2) if q == "neither" and v is None else v
        elif q == "not" and x + 1 < n and words[x + 1] == "one" and has_of:
            how, k, neg = "none", v, True  # "not one of the AHUs"
        elif q == "single" and x >= 2 and words[x - 1] == "a" and words[x - 2] == "not":
            how, neg, start = "none", True, x - 2  # "not a single AHU"
        elif q in _OF_TOTAL or q in ("not", "any"):
            continue  # "one of the AHUs", "any AHU": a part, not each of them
        elif (owner or (i >= 0 and words[i] in _DEFINITE)) and (plural or v is not None):
            # "the AHUs ... both", "The 2 AHUs fail", "fac-b's 7 AHUs": opening its clause
            first = x - 2 if owner else i
            if not opens(first):
                continue  # "The 14 points on the 2 chillers": not what the clause is about
            # "The AHUs: fault", 'The AHUs\' "supply_air_temp" points: both disagree': a
            # lead-in, what follows the colon, dash or table cell is said of it (#340)
            lead0 = _lead_after(toks, _np_end(toks, words, j))
            late = next(
                (
                    words[z]
                    for z in range(j + 1, min(n, j + 4))
                    if clause[z] == clause[j] and words[z] in ("both", "all", "each")
                ),
                "",
            )
            how = late or "def"
            k = Decimal(2) if late == "both" else v
            names = j + 1 < n and toks[j + 1][1].startswith(_NAME)
            if names:
                named_at.add(j)  # "The three meters A, B and C meet ...": the names say which
            elif (
                how == "def"
                and not lead0
                and not _relative_after(toks, words, j)
                and not any(
                    toks[z][0] == "word" and cont[z]
                    for z in range(j + 1, n)
                    if clause[z] == clause[j]
                )
            ):
                continue  # "the AHUs." alone: no statement of them
            start = first
        elif v is not None and plural and x < 0 and q == "" and opens(i + 1):
            how, k, start = "num", v, i + 1  # "Two AHUs fail ...": that many of them (#340)
        elif (
            plural
            and v is None
            and j - i <= 2
            and words[j] not in ("unit", "units")
            and not any(words[z] in _CONJ for z in range(i + 1, j))
            and opens(i + 1)
            and _lead_after(toks, _np_end(toks, words, j))
            and not any(toks[z][0] == "num" for z in range(j + 1, n))
        ):
            # "| AHUs | fault |", "AHUs: fault": a bare plural as a lead-in, of all of them
            # (#340); not "AHUs: 2 faults, 1 ok", a count
            how, start = "def", i + 1
        else:
            continue
        if v is not None and k is None:
            k = v
        start = max(start, 0)
        if how == "part":  # its k and its total are the set's: read against its items
            p.qty[:] = [replace(q, of_set=True) if q.at in (start, i + 1) else q for q in p.qty]
        elif v is not None:  # "the 2 AHUs": the set's number, read with the set
            at = i + 1
            p.qty[:] = [replace(q, of_set=True) if q.at == at else q for q in p.qty]
        for z in range(start, min(n, j + 4)):  # its "all" is the set's, not a label's
            if words[z] in ("all", "both", "each", "every") and clause[z] == clause[j]:
                p.late_at.add(z)
                consumed.add(z)
        lead_at = _np_end(toks, words, j)
        lead = _lead_after(toks, lead_at)  # "| Both AHUs | fault |", "Both AHUs:"
        scope = _set_scope(toks, words, lead_at if lead else j, lead)
        pred = -1
        if neg and not leads(start):
            if how != "neither":
                continue  # "has no valve leak", "carries no sensor condition": a negation
        elif neg:
            pred = _pred_at(toks, words, j + 1, scope)
        p.sets.append(
            _Set(
                _raw(toks, start, j, p.marks),
                k,
                noun,
                _ITEM_NOUNS[noun],
                how,
                start,
                j,
                scope,
                neg,
                lead=lead,
                pred=pred,
                poss=poss,
                opens=opens(start),
                total=v if how == "part" else None,
            )
        )
    _joined(p, toks, words, cont, clause, opens, named_at)
    # "both" or "each" with no noun of its own: of the items the cited facts are about (#339)
    for j in range(n):
        if words[j] not in ("both", "each") or j in consumed:
            continue
        nxt = words[j + 1] if j + 1 < n else ""
        prev = words[j - 1] if j else ""
        if (
            nxt == "of"
            or _counted(nxt)
            or _item_noun(nxt)
            or (j + 1 < n and toks[j + 1][0] == "num")
        ):
            continue
        if prev in _PRONOUNS or prev in ("are", "were", "in", "at", "after"):
            continue  # "they both", "they are all": read with the counts; "costs 5 each"
        if any(st.end in (j - 1, j - 2) for st in p.sets) or (
            j and toks[j - 1][1].startswith("QQ")
        ):
            continue  # "A and B both ...", "leaking_valve and supply_air_control both pass"
        y = j + 1
        while y < n and words[y] in ("also", "still", "then", "now", "too", "again"):
            y += 1
        verb = (
            y < n
            and toks[y][0] == "word"
            and not toks[y][1].startswith("QQ")
            and (
                _verbish(words[y])
                or words[y] in _AUX
                or _negates(words[y])
                or _VERDICT.get(words[y]) is not None
                or _DIRECTION.get(words[y]) is not None
                or words[y] in ("read", "reads", "move", "moves", "show", "shows")
                or _POLAR.get(words[y]) is not None  # "Both disagree" (#340)
                or words[y] in ("leak", "leaks", "leaking", "leaked")
            )
        )  # "Each fails it", "Both never move": not "Both coils were open"
        alone = opens(j) and (
            verb or (j + 1 < n and toks[j + 1][1] == ",") or _lead_after(toks, j + 1)
        )  # "Both: faulted" (#340)
        on = prev in ("on", "for", "of") and opens(j - 1) and j + 1 < n and toks[j + 1][1] == ","
        if not (alone or on):
            continue
        start = j - 1 if on else j
        p.sets.append(
            _Set(
                toks[j][1] if not on else f"{toks[j - 1][1]} {toks[j][1]}",
                Decimal(2) if words[j] == "both" else None,
                "",
                "",
                words[j],
                start,
                j,
                _set_scope(toks, words, j, False),
                pron=True,
            )
        )


#: (#341) the words that join a name to the one before it in a set: "A and also B", "A in
#: addition to B", "A, besides B,", "A alongside B", "A, like B,", "A (and B)"
_JOINER_WORDS = (
    ("in", "addition", "to"),
    ("as", "well", "as"),
    ("and", "also"),
    ("and", "likewise"),
    ("and", "similarly"),
    ("and", "too"),
    ("along", "with"),
    ("together", "with"),
    ("alongside",),
    ("besides",),
    ("like",),
    ("and",),
    ("nor",),
    ("or",),
    ("plus",),
    ("with",),
    ("vs",),
    ("versus",),
)


def _dash_at(toks, x: int) -> int:
    """How many tokens a dash at ``x`` takes ("--", "—", "–"; a "-" set off by spaces), or 0."""
    if x >= len(toks) or toks[x][0] != "sym":
        return 0
    if toks[x][1] in ("—", "–"):
        return 1
    if toks[x][1] == "-" and x + 1 < len(toks) and toks[x + 1][1] == "-":
        return 2
    return 0


def _joined(p: _Parsed, toks, words, cont, clause, opens, named_at) -> None:
    """Names (or "the <item>") joined as one set (#338, #339): "AHU-1 and AHU-2 (both) fail",
    "Both A and B", "neither A nor B", "the heating valve and the OA damper both", a lead-in
    ("A, B: fault", "| A, B | fail |"), names joined in any other position ("found on A and B"),
    and "A has no leak, and B doesn't either" / "so does B" / "nor does B"."""
    n = len(toks)
    j = 0
    while j < n:
        first = _conjunct(toks, words, j)
        if first is None:
            j += 1
            continue
        parts, x, nor, conj, comma, aside = [first], first[1] + 1, False, False, False, False
        tail = x
        while x < n:
            y, opened, sep = x, "", ""
            if toks[x][1] in (
                ",",
                "&",
                "/",
                "+",
                ";",
            ):  # "A, B", "A & B", "A/B", "A + B" (#340, #341)
                sep = toks[x][1]
                y += 1
            elif toks[x][1] == "(":  # "A (and B) fail", "A (as well as B)" (#341)
                opened, y = "(", y + 1
            elif _dash_at(toks, x):  # "A -- like B -- fails" (#341)
                opened, y = "-", y + _dash_at(toks, x)
            joined = ""
            for jw in _JOINER_WORDS:
                z, ok = y, True
                for w in jw:
                    while z < n and toks[z][1] == ",":
                        z += 1  # "and, likewise, B"
                    if z < n and words[z] == w:
                        z += 1
                    else:
                        ok = False
                        break
                if ok and not (jw[0] in ("like", "besides") and not (sep or opened)):
                    joined, y = " ".join(jw), z
                    while y < n and toks[y][1] == ",":
                        y += 1
                    break
            if joined == "and" and y + 1 < n and toks[y][1] == "/" and words[y + 1] == "or":
                y += 2  # "A and/or B" (#341)
                while y < n and toks[y][1] == ",":
                    y += 1
            if opened and not joined:
                break
            if y == x or y >= n:
                break
            nxt = _conjunct(toks, words, y)
            if nxt is None:
                break  # a joiner with no name after it joins nothing ("A, B vs reference")
            if joined:
                nor = nor or joined in ("nor", "or")  # "neither A or B" too
                conj = True
                aside = aside or joined not in ("and", "nor", "or", "plus")
            elif sep in ("&", "/", "+", ";"):
                conj = True
            elif sep == ",":
                comma = True
            parts.append(nxt)
            x = nxt[1] + 1
            if opened == "(" and x < n and toks[x][1] == ")":
                x += 1
            elif opened == "-" and _dash_at(toks, x):
                x += _dash_at(toks, x)
            elif opened:
                break
            tail = x
            if opened or (aside and x < n and toks[x][1] == ","):
                aside = True
        j = max(x, j + 1)
        names = tuple(p.marks[tok].lower() for _a, _b, tok in parts if tok and tok in p.marks)
        slots = sum(1 for *_, tok in parts if not tok)
        if len(parts) < 2 or len(names) != len(set(names)):
            continue
        a, b = parts[0][0], parts[-1][1]
        if b + 1 < n and toks[b + 1][1] == ")":
            b += 1  # "A (like B)": the parenthesis is the set's
        before = words[a - 1] if a else ""
        like = (
            before == "like" and comma and opens(a - 1) and not (a >= 2 and toks[a - 2][1] == "(")
        )
        if before in _NOT_A_SET and not like:
            continue  # "between A and B", "rules like A and B"; not "Like B, A fails" (#340)
        lead_word = int(before in ("both", "neither"))
        negword = "neither" if before == "neither" else ""
        if before == "of" and a >= 2 and words[a - 2] in ("neither", "none"):
            # "Neither of AHU-1 and AHU-2 fails" (#339), "None of A, B and C faults" (#340)
            negword, lead_word = words[a - 2], 2
            nor = True
        elif before == "of" and a >= 3 and words[a - 3 : a - 1] == ["not", "one"]:
            negword, lead_word, nor = "none", 3, True  # "Not one of A, B and C faults"
        elif words[max(0, a - 2) : a] in (["together", "with"], ["along", "with"]) or (
            before == "like" and not (a >= 2 and toks[a - 2][1] == "(")
        ):
            # "Together with B, A fails", "Like B, A fails" (#340): B is joined with A (the
            # comma between them read the two as one list)
            lead_word, conj = (1 if before == "like" else 2), True
        start = a - lead_word
        at_open = opens(start) or any(z in named_at for z in range(max(0, a - 6), a))
        lead = _lead_after(toks, b + 1)
        after_b = max(b + 1 + (aside and b + 1 < n and toks[b + 1][1] == ","), tail if aside else 0)
        if aside and after_b < n and toks[after_b][1] == ",":
            after_b += 1
        verb = after_b < n and toks[after_b][0] == "word"
        if not verb and after_b < n and _relative_after(toks, words, after_b - 1):
            verb = True  # "A and B, which pass X, warn on Y": each item both (#341)
        if not conj and not lead and not (comma and (verb or negword) and (at_open or negword)):
            # 'For "AHU-2" "supply_air_temp", the comparison ...': a comma, no list; but "A, B
            # fail ..." and "None of A, B fails" are a set (#340)
            continue
        if slots and not (at_open and not lead):
            continue  # "the heating valve and the cooling valve" mid-sentence: not read
        if nor and not negword and "and" not in words[a : b + 1]:
            continue  # "AHU-1 or AHU-2": one of them, not each
        neg = nor and bool(negword)
        if neg and slots:
            continue
        if at_open and not (verb or lead) and not neg:
            continue  # "AHU-1 and AHU-2." alone
        for z in range(after_b, min(n, after_b + 2)):  # "A, B and C all fault": the set's "all"
            if words[z] in ("all", "both", "each") and not (z + 1 < n and words[z + 1] == "of"):
                p.late_at.add(z)
        scope = _set_scope(toks, words, b, lead)
        pred = _pred_at(toks, words, b + 1, scope) if neg and at_open else -1
        k = next(
            (st.k for st in p.sets if st.end in named_at and st.end < a and st.k is not None),
            None,
        )
        p.sets.append(
            _Set(
                _raw(toks, start, b, p.marks),
                k,
                "",
                "point"
                if any(
                    _item_noun(words[c]) in ("point", "sensor", "valve", "damper")
                    or words[c] == "setpoint"
                    for _x, c, _t in parts
                )
                else "",
                negword if neg else "named",
                start,
                b,
                scope,
                neg,
                names,
                slots,
                lead,
                pred,
                parts=tuple((x0, x1) for x0, x1, _t in parts),
            )
        )
    # "A has no valve leak, and B doesn't either", "..., and so does B", "nor does B" (#339)
    subj = next((z for z in range(n) if toks[z][1].startswith(_NAME) and opens(z)), -1)
    if subj < 0 or toks[subj][1] not in p.marks:
        return
    for z in range(subj + 1, n):
        if not toks[z][1].startswith(_NAME) or toks[z][1] not in p.marks:
            continue
        b1, b2 = (words[z - 1] if z else ""), (words[z - 2] if z > 1 else "")
        after = words[z + 1 : z + 5]
        echo = (
            (b1 in _AUX and b2 in ("so", "neither", "nor", "as"))  # "as does B" (#340)
            or (
                after
                and (after[0] in _AUX or _negates(after[0]))
                and any(w in ("either", "too") for w in after)
            )
            or after[:2] == ["as", "well"]
            # "..., and likewise B", "B also does", "the same goes for B" (#340)
            or b1 in ("likewise", "similarly")
            or (after[:1] == ["also"] and after[1:2] and after[1] in _AUX)
            or (b1 in ("for", "of", "with") and "same" in words[max(0, z - 5) : z - 1])
        )
        if not echo:
            continue
        names = (p.marks[toks[subj][1]].lower(), p.marks[toks[z][1]].lower())
        if names[0] == names[1]:
            continue
        p.sets.append(
            _Set(
                f"{_raw(toks, subj, subj, p.marks)} ... {_raw(toks, z, z, p.marks)}",
                Decimal(2),
                "",
                "",
                "named",
                subj,
                subj,
                n,
                names=names,
            )
        )
        return


_PRONOUNS = frozenset("they them these those".split())


def _alls(p: _Parsed, toks, words, cont, clause) -> None:
    """ "all" said with no counted thing a sentence names (#338): "They are all trusted", "all
    of them are suspect", a table cell "all trusted". With a label of a closed family, it is
    said of the label ("all trusted", read against the cited facts' counts); without one, it
    is the quantifier "all" (a cited fact must say all)."""
    n = len(toks)
    for k in range(n):
        w = words[k]
        if w not in ("all", "both", "each") or k in p.late_at:
            continue
        prev = words[k - 1] if k else ""
        prev2 = words[k - 2] if k > 1 else ""
        nxt = words[k + 1] if k + 1 < n else ""
        pronoun = prev in _PRONOUNS or (prev in ("are", "were") and prev2 in _PRONOUNS)
        pronoun = pronoun or (  # "All are trusted", "Each is suspect": a pronoun itself
            not any(cont[z] for z in range(k) if clause[z] == clause[k])
            and nxt in ("is", "are", "was", "were")
        )
        of_them = nxt == "of" and k + 2 < n and words[k + 2] in _PRONOUNS
        label = _FAMILY.get(nxt) if w == "all" else None
        if label and k + 2 < n and (_counted(words[k + 2]) or toks[k + 2][0] == "num"):
            continue  # "all trusted points": a counted thing
        if not (pronoun or of_them or label):
            continue
        if label is None:  # the first label of its clause: "they are all trusted"
            label = next(
                (
                    hit
                    for x in range(k + 1, n)
                    if clause[x] == clause[k] and (hit := _FAMILY.get(words[x])) is not None
                ),
                None,
            )
        if label is not None and label[0] in ("trust", "verdict"):
            p.all_labels.add(label)
        elif w != "each" or pronoun:
            p.quant.add("all")
            p.quant_of.append(
                ("all", "", toks[k][1], frozenset())
            )  # "they are all ...": of no noun


def _there_be(words, i: int) -> bool:
    """Whether the words before token ``i`` are "there is / are / was / were" (#338)."""
    return i >= 2 and words[i - 1] in ("is", "are", "was", "were") and words[i - 2] == "there"


def _still_holds(toks, words, k) -> bool:
    """Whether the word at ``k`` says a finding persists (#336): "remains valid", "is still
    valid", "still holds", "holds after the re-judge" (not "air holds near the allowance")."""
    w = words[k]
    prev = words[k - 1] if k else ""
    if w == "valid":
        return prev in ("remains", "remain", "remained", "still", "stays", "stay")
    if prev == "still" and w in ("applies", "apply", "stands", "stand"):
        return True
    if w not in ("holds", "hold", "held"):
        return False
    nxt = words[k + 1] if k + 1 < len(toks) else ""
    end = k + 1 >= len(toks) or toks[k + 1][0] == "sym"
    return prev == "still" or end or nxt in ("after", "once", "when", "even", "true", "up")


#: completeness words (#340): "the complete answer", "the whole window", "it is complete" say all
#: of their noun, as "all" does
_COMPLETE = frozenset("complete completely entire entirely whole exhaustive comprehensive".split())
_COMPLETE_STEMS = frozenset(_stem(w) for w in (*_COMPLETE, "full", "fully"))


def _qkey(word: str) -> str:
    """A noun as the key a quantifier is matched by (#340): a unit ("hours": "h"), a counted
    thing, an item noun ("AHUs": "ahu"), else its stem; a stretch of time ("all year", "all the
    time", "the whole window") is the window."""
    w = re.sub(r"['’]s$", "", word.lower())
    if w in _TIME_WORDS:
        return "window"
    if len(w) > 1 and w in _UNITS:
        return str(_UNITS[w])
    return _noun(w) or _item_noun(w) or _stem(w)


#: a stretch of time a fact or a sentence says all of (#340): "flat for the whole window"
_TIME_WORDS = frozenset(
    "time window windows period periods year years month months week weeks day days span".split()
)


def _quant_head(toks, words, cont, k, said: str = "") -> tuple[str, str]:
    """The key of the noun a quantifier (or a completeness word) at ``k`` is said of (#340):
    the last noun of the phrase after it ("all findings on X": finding; "every sentence
    supported": sentence; "all of the data": data; "the whole window": window; "all 2,016 valid
    samples": sample), or "" (none: "all of them", "is complete"); and ``said`` with the noun as
    written ("every sentence")."""
    n, j, head, word = len(toks), k + 1, "", ""

    def nounish(w):
        return bool(w) and bool(_counted(w) or _item_noun(w) or (len(w) > 1 and w in _UNITS))

    while j < n and (
        words[j]
        in (
            "of",
            "the",
            "its",
            "their",
            "these",
            "those",
            "this",
            "that",
            "one",
            "a",
            "other",
            "remaining",
        )
        or toks[j][0] == "num"
    ):
        j += 1
    while j < n and toks[j][0] == "word":
        w = words[j]
        if toks[j][1].startswith("QQ"):
            j += 1
            if j + 1 < n and toks[j][1] in ("'", "’") and words[j + 1] == "s":
                j += 2  # "all of AHU-1's points": its points (#341)
            elif j < n and toks[j][1] in ("'", "’"):
                j += 1  # "both AHUs' points"
            continue
        nxt = words[j + 1] if j + 1 < n and toks[j + 1][0] == "word" else ""
        if w in ("other", "remaining"):
            j += 1  # "all of AHU-1's other points" (#341)
            continue
        if w in _NOUN_STOP or w in _FUNCTION or w in _AUX or _negates(w) or w in _PRONOUNS:
            break
        last = w.split("-")[-1]
        if _verbish(w) and not (nounish(nxt) or nounish(last)):
            break
        if cont[j]:
            head, word = _qkey(last), toks[j][1]
        named = j + 1 < n and toks[j + 1][1].startswith("QQ")
        if nounish(last) and not nounish(nxt) and not named:
            break  # "all samples read 0 %": the noun ends it ('every tower "cw_flow" point' not)
        j += 1
    return head, (f"{said} {word}" if word else said)


def _share_base(toks, words, k) -> bool:
    """Whether the completeness word at ``k`` names what a share before it is of ("19.1% of the
    whole window", #341): the window the share is of, not all of it."""
    x = k - 1
    while x >= 0 and words[x] in ("the", "its", "their"):
        x -= 1
    if x < 1 or words[x] != "of":
        return False
    x -= 1
    return x >= 0 and toks[x][1] == "%"


def _quals(toks, words, cont, clause, k) -> frozenset:
    """What qualifies the noun a fact's quantifier (or share) at ``k`` is said of (#341): the
    content words of its phrase other than the noun, and those after the noun to the end of its
    clause ("all 2,016 valid samples": valid; "100% of the 1671 free-cooling hours":
    free-cooling; "100% of samples above the 60°F high limit": above, high, limit)."""
    n, j = len(toks), k + 1
    out: set = set()
    while j < n and (
        toks[j][0] != "word" or words[j] in ("of", "the", "its", "their", "a", "those", "these")
    ):
        if words[j] in ("those", "these"):
            out.add("%those")  # "100% of those samples": of some samples named before
        if toks[j][0] == "sym" and toks[j][1] not in ("%", "°", "-", "+"):
            return frozenset()
        j += 1
    head = -1
    while j < n and toks[j][0] == "word" and not toks[j][1].startswith("QQ"):
        w = words[j]
        if w in _NOUN_STOP or w in _FUNCTION or w in _AUX:
            break
        last = w.split("-")[-1]
        if (
            _counted(last)
            or _item_noun(last)
            or (len(last) > 1 and last in _UNITS)
            or last in _TIME_WORDS
        ):
            head = j
            break
        out.update(cont[j])
        j += 1
    if head < 0:
        return frozenset(out)
    x = head + 1
    if x < n and words[x] in _QUAL_AFTER:  # "100% of samples above the 60°F high limit"
        while x < n and clause[x] == clause[head] and toks[x][1] not in ("(", ")"):
            if toks[x][0] == "word" and not toks[x][1].startswith("QQ"):
                out.update(cont[x])
            x += 1
    return frozenset(out - _GENERIC - _COMPLETE_STEMS - {"valid"})


#: (#341) the words after a noun that restrict which of them a quantifier is of
_QUAL_AFTER = frozenset(
    "above below beyond outside inside within with without when where while".split()
)


def _subject_head(toks, words, cont, clause, k, said: str = "") -> tuple:
    """The key of the noun before a predicate at ``k`` ("the answer is complete": answer)."""
    x = k - 1
    while x >= 0 and clause[x] == clause[k]:
        if toks[x][0] == "word" and cont[x] and not _verbish(words[x]) and words[x] not in _AUX:
            return _qkey(words[x].split("-")[-1]), f"{toks[x][1]} ... {said}"
        x -= 1
    return "", said


def _whole_of(toks, words, k) -> bool:
    """Whether "all" or "every" at ``k`` counts a figure that follows ("all of the 17", "every
    one of the 8"): that whole count is checked as one."""
    j = k + 1
    while j < len(toks) and words[j] in ("of", "the", "its", "their", "these", "those", "one"):
        j += 1
    return j > k + 1 and _number_at(toks, words, j) is not None


def _superlative(toks, words, cont, k):
    """``(word, what it is said of)`` for a rank word at ``k`` ("the worst finding", "worst: HW
    (heating) coil", "the most severe issue"), or None (#332)."""
    w = words[k]
    if w == "most" and k + 1 < len(toks) and words[k + 1] in _SEVERE:
        w, j = "most " + words[k + 1], k + 2
    elif w in ("least", "most") and k + 1 < len(toks) and words[k + 1] == "trusted":
        w, j = f"{w} trusted", k + 2  # "the least trusted point" (#336)
    elif w in _SUPERLATIVE:
        if k and words[k - 1] == "at":
            return None  # "at best", "at worst"
        if k + 1 < len(toks) and words[k + 1] == "first":
            return None  # "(worst first)": an order
        j = k + 1
    else:
        return None
    obj: set = set()
    seen = 0
    while j < len(toks) and seen < 3:  # past a colon or a parenthesis: "worst: HW (heating)"
        if toks[j][0] == "num" or (toks[j][0] == "sym" and toks[j][1] in ",;.!?|"):
            break
        if toks[j][0] == "word" and cont[j]:
            obj.update(cont[j])
            seen += 1
        j += 1
    said = " ".join(
        t[1] for x, t in enumerate(toks[k:j], k) if x == k or (t[0] == "word" and cont[x])
    )
    return w, frozenset(obj), said


def _neg_span(k: int, neg: _Neg, clause: list) -> range:
    """The tokens a negation (or zero) at ``k`` covers: to the end of its clause."""
    end = k
    while end < len(clause) and clause[end] == clause[k]:
        end += 1
    start = k
    if neg.kind == "share":  # "HW-leak 0%": the words before the zero are what it is about
        while start > 0 and clause[start - 1] == clause[k] and k - start < 3:
            start -= 1
    return range(start, end)


def _negation(toks, k, cont, clause, words, last_noun, fact, clause_words, marks):
    """The :class:`_Neg` a negation word at ``k`` makes, or None when it negates nothing."""
    n = len(toks)
    w = words[k]
    if w == "none" or w == "nothing" or w == "nobody":
        return _none_of(toks, k, cont, clause, words, last_noun, fact, clause_words, marks)
    np = w in ("no", "without", "neither", "nor")
    j = k + 1
    while j < n and clause[j] == clause[k] and toks[j][0] == "word" and words[j] in _NEG_SKIP:
        if words[j] in _ARTICLES:
            np = True
        j += 1
    scope = []
    while j < n and clause[j] == clause[k] and len(scope) < 4:
        if toks[j][0] != "word":
            if toks[j][0] == "num" or toks[j][1] in "%°":
                j += 1
                continue
            break
        if not cont[j]:
            if toks[j][1].startswith("QQ") or (np and scope and words[j] in ("or", "and")):
                j += 1  # "not a measured or computed result": the result
                continue
            if scope:
                break
            j += 1
            continue
        scope.append(j)
        if not np:
            break
        j += 1
    if not scope:
        return None
    if w == "no" and _counted(words[scope[-1]]):
        # "no faults were found", "no untrusted points": a count of none (#332), read as a zero
        noun_at, mods, pred, lead = _zero_parts(toks, cont, words, scope, j, k, clause)
        noun = _counted(words[noun_at])
        cw = frozenset(clause_words(k))
        return _Neg(
            frozenset(s for x in scope for s in cont[x]) | {_stem(noun)},
            _stem(noun),
            "zero",
            _raw(toks, k, noun_at, marks),
            clause=cw,
            after=cw,
            mods=mods,
            pred=pred,
            lead=lead,
            ctx=cw,
            there=_there_be(words, k),
        )
    head_tok = scope[-1] if np else scope[0]
    head = cont[head_tok][-1]
    verdict = (
        _VERDICT.get(words[head_tok]) is not None or _DIRECTION.get(words[head_tok]) is not None
    )
    stems = frozenset(s for x in scope for s in cont[x])
    raw = _raw(toks, k, scope[-1], marks)
    subject, named = "", False
    if fact and not np:  # "drift not evaluated", "pairs were not judged": what it is about
        x = k - 1
        while x >= 0 and clause[x] == clause[k] and toks[x][0] == "word" and words[x] in _NEG_SKIP:
            x -= 1
        if x >= 0 and clause[x] == clause[k] and toks[x][0] == "word":
            if cont[x]:
                subject = cont[x][-1]
            elif toks[x][1].startswith(_NAME):
                subject, named = marks.get(toks[x][1], ""), True
    words_ = (
        stems
        if np or not fact
        else frozenset({head} | ({subject} if subject and not named else set()))
    )
    after = frozenset(s for x in range(k, n) if clause[x] == clause[k] for s in cont[x])
    pro = not fact and any(
        words[x] in ("one", "ones") and clause[x] == clause[k]
        for x in range(k + 1, min(n, scope[-1] + 2))
    )
    return _Neg(
        words_,
        head,
        "np" if np else "verbal",
        raw,
        verdict,
        subject,
        named,
        after,
        frozenset(clause_words(k)),
        pro=pro,
    )


def _none_of(toks, k, cont, clause, words, last_noun, fact, clause_words, marks):
    """The zero a "none (of the 8 flagged hours ...)" at ``k`` states: what it counts (a counted
    thing named there, else the one counted before it) and the words of what it is about."""
    n = len(toks)
    j = k + 1
    if j < n and words[j] == "of":
        j += 1
    scope, noun = [], ""
    while j < n and clause[j] == clause[k] and len(scope) < 4:
        if toks[j][0] == "word" and cont[j]:
            scope.append(j)
            noun = noun or _counted(words[j])
        elif fact and scope and toks[j][0] == "word" and words[j] in ("of", "in", "on"):
            break  # "none of the 8 flagged hours of <the finding>": the hours
        j += 1
    noun = noun or last_noun
    stems = {x for t in scope for x in cont[t]}
    if noun:
        stems.add(_stem(noun))
    if not stems:
        return None
    head = _stem(noun) if noun else cont[scope[-1]][-1]
    noun_at, mods, pred, lead = _zero_parts(toks, cont, words, scope, j, k, clause)
    end = noun_at if noun_at >= 0 else (scope[-1] if scope else k)
    ctx = frozenset(s for x in range(n) if clause[x] == clause[k] for s in cont[x])
    ctx |= frozenset(clause_words(k))  # a sentence's lead-in ("Of the 8 flagged hours, none")
    cw = ctx | stems  # ``clause`` is the list item: it reaches past a parenthesis
    return _Neg(
        frozenset(stems),
        head,
        "zero",
        _raw(toks, k, end, marks),
        clause=cw,
        after=cw,
        mods=mods,
        pred=pred,
        lead=lead,
        ctx=ctx | stems,
    )


#: a time unit as the word a text writes for it
_UNIT_WORD = {"h": "hour", "min": "minut", "s": "second"}


def _zero(toks, k, q, cont, item, words, last_noun, fact, clause_words, marks):
    """The zero a figure 0 at ``k`` states: ``0 untrusted`` (of the points counted before it),
    ``0 below the trust floor``, ``0 hours``; or, a share, ``CHW-leak 0% of the samples``: none
    of the samples leaked on the chilled-water side. ``item``: the token's list item (a fact's
    reaches past a parenthesis)."""
    n = len(toks)
    if q.unit == "%":
        # "CHW-leak 0%", "the CHW-leak share is 0%": the words before the zero, not "share"
        before = [
            t
            for t in range(max(0, k - 4), k)
            if item[t] == item[k] and cont[t] and not set(cont[t]) <= _SHARE_WORDS
        ]
        if not before:
            return None
        # (0112-cite17) "0% of the time" names no whole of its own (hours, samples): see
        # _same_whole
        whole = q.base.removeprefix(_THOSE)
        base = _stem(whole) if whole and whole != "time" else ""
        stems = set(cont[before[-1]]) | ({base} if base else set())
        kind, head, subject = "share", cont[before[-1]][-1], base
        cw = frozenset(clause_words(k) | stems)
        return _Neg(
            frozenset(stems),
            head,
            kind,
            _raw(toks, before[-1], k + 1, marks),
            subject=subject,
            clause=cw,
            after=cw,
        )
    j = k + 1
    # "0 of the 11 points": what it counts follows the total
    x = j
    if x < n and words[x] == "of":
        x += 1
        while x < n and words[x] in ("the", "its", "their", "these", "those"):
            x += 1
        if x < n and toks[x][0] == "num":
            j = x + 1
    scope = []
    while j < n and item[j] == item[k] and len(scope) < 4:
        if toks[j][0] == "num":
            break
        if toks[j][0] == "word" and cont[j]:
            scope.append(j)
        j += 1
    stems = {x for t in scope for x in cont[t]}
    noun = q.unit if q.unit in _NOUNS.values() else ""
    if not noun and not q.unit and not any(_noun(words[t]) for t in scope):
        noun = last_noun
    if not noun and not q.unit:
        noun = next((_counted(words[t]) for t in scope if _counted(words[t])), "")
    unit_word = _stem(_UNIT_WORD.get(q.unit, q.unit)) if q.unit and not noun else ""
    thing = _stem(noun) if noun else unit_word
    if thing:
        stems.add(thing)
    if not stems:
        return None
    noun_at, mods, pred, lead = _zero_parts(toks, cont, words, scope, j, k, item)
    end = noun_at if noun_at >= 0 else (scope[0] if scope else k)
    head = thing or cont[scope[0]][-1]
    # its list item, and (a fact's) what leads in to the list: "Drift on X: ..., 0 fault"
    ctx = frozenset(s for x in range(n) if item[x] == item[k] or x < k for s in cont[x])
    cw = frozenset(clause_words(k) | stems)
    return _Neg(
        frozenset(stems),
        head,
        "zero",
        _raw(toks, k, end, marks),
        clause=cw,
        after=cw,
        mods=mods,
        pred=pred,
        lead=lead,
        ctx=ctx | stems,
        there=not fact and _there_be(words, k),
    )


def _rank(toks: list, words: list, k: int) -> tuple:
    """``(ranks, stated)``: the issue ranks named at token ``k``: "Issue 3", "Issues 3 and 4",
    "the 1st issue", "the second issue" (#328); ``stated`` for a rank said as one ("the second
    issue", "issue #1", "ranked first", "rank 2"), not an issue's label ("Issue 3", #332)."""
    n = len(toks)
    w = words[k]
    out = set()
    if w in ("ranked", "ranks", "rank") and k + 1 < n and words[k + 1] in _ORDINAL_WORDS:
        return {_ORDINAL_WORDS[words[k + 1]]}, True
    if w in _RANKED and w not in ("ranked",):
        j = k + 1
        stated = w == "rank"
        if j < n and toks[j][1] == "#":
            j += 1
            stated = True
        while j < n and toks[j][0] == "num" and toks[j][1].isdigit():
            out.add(int(toks[j][1]))
            j += 1
            if j < n and (toks[j][1] == "," or words[j] in ("and", "or", "to")):
                j += 1
        return out, stated
    if w in _ORDINAL_WORDS and k + 1 < n and words[k + 1] in _RANKED:
        return {_ORDINAL_WORDS[w]}, True
    if (
        toks[k][0] == "word"
        and w in _ORDINAL
        and k
        and toks[k - 1][0] == "num"
        and toks[k - 1][3] == toks[k][2]
        and k + 1 < n
        and words[k + 1] in _RANKED
        and toks[k - 1][1].isdigit()
    ):
        return {int(toks[k - 1][1])}, True
    return out, False


def _counted(word: str) -> str:
    """``word`` as a counted thing: a noun of :data:`_NOUNS`, or a time unit's word ("hours")."""
    n = _noun(word)
    if n:
        return n
    unit = _UNITS.get(word.lower())
    return (
        _UNIT_WORD.get(unit, unit) if unit in ("h", "day", "week", "month", "year", "min") else ""
    )


def _noun(word: str) -> str:
    """``word`` as a counted thing in the singular, or ""."""
    w = word.lower()
    for cand in (w, w[:-1] if w.endswith("s") else "", w[:-2] if w.endswith("es") else ""):
        if cand and cand in _NOUNS:
            return _NOUNS[cand]
    return ""


def _quantity(toks: list, i: int, value: Decimal, raw: str):
    """The figure at token ``i`` with its sign, unit, base and role; None for a label or a
    number that is part of a name."""
    _kind, _tok, a, b = toks[i]
    prev = toks[i - 1] if i else None
    if raw and prev is not None and prev[3] == a and prev[0] == "word":
        return None  # glued to the letters before it: part of a name
    sign, j = "", i - 1
    if prev is not None and prev[0] == "sym" and prev[3] == a and prev[1] in "+-±–":
        before = toks[i - 2] if i >= 2 else None
        glued = before is not None and before[3] == prev[2] and before[0] in ("num", "word")
        if not glued and not (prev[1] == "–" and before is not None):  # "1-20": a range
            sign = {"+": "+", "±": "±"}.get(prev[1], "-")
            j = i - 2
    elif prev is not None and prev[0] == "sym" and prev[1] == "±":
        sign, j = "±", i - 2
    elif prev is not None and prev[0] == "word" and prev[1].lower() in ("minus", "negative"):
        sign, j = "-", i - 2
    elif prev is not None and prev[0] == "word" and prev[1].lower() == "plus":
        sign, j = "+", i - 2
    unit = ""
    if j >= 0 and toks[j][0] == "sym" and toks[j][1] in _CURRENCY and toks[j][3] == a:
        unit = _CURRENCY[toks[j][1]]  # "$12,000", "-$5"
        j -= 1
        if not sign and j >= 0 and toks[j][0] == "sym" and toks[j][1] in "+-–":
            sign = "+" if toks[j][1] == "+" else "-"
            j -= 1
    k = i + 1
    if not unit and k < len(toks):
        t = toks[k]
        w = t[1].lower()
        glued = t[2] == b
        if t[0] == "sym" and t[1] == "%":
            unit, k = "%", k + 1
        elif t[0] == "sym" and t[1] == "°":
            nxt = toks[k + 1] if k + 1 < len(toks) else None
            if nxt is not None and nxt[0] == "word" and nxt[1].lower() in ("f", "c", "k"):
                unit, k = _UNITS[nxt[1].lower()], k + 2
            else:
                unit, k = "deg", k + 1
        elif t[0] == "word":
            if glued and w in _ORDINAL:
                return None  # "1st", "2nd": an ordinal
            nxt = toks[k + 1][1].lower() if k + 1 < len(toks) else ""
            if w in _DEGREE and nxt in ("f", "c", "k", "fahrenheit", "celsius"):
                unit, k = _UNITS[nxt], k + 2
            elif w in _UNITS and (len(w) > 1 or glued or t[1] in _SHORT_SPACED):
                unit, k = _UNITS[w], k + 1
            elif glued and len(t[1]) == 1 and t[1].isupper():
                return None  # "4P", "3P": a model's name, not a count (#332)
            elif glued:
                unit, k = w, k + 1  # an unknown glued suffix ("4.5e1") is a unit of its own
    if (
        unit
        and k + 1 < len(toks)
        and toks[k][1] == "/"
        and toks[k + 1][0] == "word"
        and toks[k + 1][1].lower() in _UNITS
    ):
        unit, k = f"{unit}/{toks[k + 1][1].lower()}", k + 2  # "kWh/day"
    if unit in ("x", "x/day") and not sign:
        # (0112-cite14) "it starts 13.2 times a day": that many of what its verb counts (the
        # fact's "13.2 starts/day"), not a factor
        x = j
        while x >= 0 and toks[x][0] == "word" and toks[x][1].lower() in _TIMES_SKIP:
            x -= 1
        verb = toks[x][1].lower() if x >= 0 and toks[x][0] == "word" else ""
        if verb.endswith("s") and _noun(verb):
            unit = _noun(verb)
    if prev is not None and prev[0] == "num" and prev[3] == a:
        return None  # ".14" of "5.16.14": a section or version number
    if not unit and not sign and prev is not None:
        if prev[0] == "sym" and prev[1] in "#§":
            return None
        if prev[0] == "word" and prev[1].lower() in _LABELS and "." not in toks[i][1]:
            return None  # "rank 2", "step 3"; not "rank 0.68 and 0.66" (#341)
        if _label_list(toks, i) and "." not in toks[i][1]:
            return None
    if not unit:
        unit = _scan_noun(toks, k)
        if (
            unit in _NOUNS.values()
            and raw.isdigit()
            and len(raw) == 4
            and 1900 <= int(raw) <= 2100
            and not sign
            and prev is not None
            and prev[1].lower() in _YEAR_BEFORE
            and k < len(toks)
            and toks[k][1].lower() in _NOUNS
        ):
            unit = ""  # "the 2016 baseline": a year naming one thing, not 2016 of them (#336)
        elif (
            raw.isdigit()
            and len(raw) == 4
            and 1900 <= int(raw) <= 2100
            and not sign
            and k < len(toks)
            and toks[k][1].lower() in _YEAR_NOUNS
        ):
            unit = ""  # (round 11) "2016 baseline fit", "2017 avoided energy": a period's year
    base = ""
    if unit == "%" and k < len(toks) and toks[k][1].lower() == "of":
        base = _scan_noun(toks, k + 1, of=True)
        if base and k + 1 < len(toks) and toks[k + 1][1].lower() in _BACK_REFS:
            base = _THOSE + base  # (0112-cite17) "65% of those hours": the hours said before
    threshold = _cue_before(toks, j) or _cue_after(toks, k) or _cue_subject(toks, j)
    role = "threshold" if threshold else "result"
    if j >= 1 and toks[j][1] == "=" and toks[j - 1][1].startswith(_NAME):
        role = "setting"  # "fault_pct = 20.0": a parameter's value, a threshold or a result
    year = raw.isdigit() and len(raw) == 4 and 1900 <= int(raw) <= 2100 and not unit and not sign
    of_noun = ""
    if unit in _VERDICT_UNITS:
        x = i + 1
        while x < len(toks) and toks[x][1].lower() in _UNIT_NOUN_WORDS.get(unit, ()):
            x += 1
        nxt = _noun(toks[x][1]) if x < len(toks) and toks[x][0] == "word" else ""
        of_noun = nxt if nxt in ("result", "finding", "check", "issue") else ""
    return _Qty(value.normalize(), sign, unit, base, role, year, i, of_noun=of_noun)


#: (0112-cite14) words between a counting verb and its "N times" ("starts only 0.1 times/day")
_TIMES_SKIP = frozenset(
    "only about around roughly nearly almost just some approximately over under".split()
)
#: the words of a verdict count before what it counts ("1 ok result")
_UNIT_NOUN_WORDS = {u: {u, u + "s"} for u in ("fault", "warn", "info", "ok")}


#: what stands before a year that names one thing ("the 2016 baseline", "its 2017 period")
_YEAR_BEFORE = frozenset("the a an its their this that each every".split())
#: (round 11) what a year names wherever it stands: a period or what is measured over one
#: ("2016 baseline fit", "2017 avoided energy", "2017 use"), never a count of them
_YEAR_NOUNS = frozenset(
    "baseline reporting energy use usage consumption saving savings avoided period year fit "
    "model data weather".split()
)


def _label_list(toks: list, i: int) -> bool:
    """Whether the number at ``i`` continues a list of labels ("issues 1, 3 and 4")."""
    j = i - 1
    seen = False
    while j >= 0 and (toks[j][0] == "num" or toks[j][1].lower() in (",", "and", "or", "&")):
        seen = seen or toks[j][0] == "num"
        j -= 1
    return seen and j >= 0 and toks[j][0] == "word" and toks[j][1].lower() in _LABELS


def _cue_before(toks: list, j: int) -> bool:
    """A comparison just before a figure ("above", "<", "less than", "at least", "target")."""
    while j >= 0 and toks[j][0] == "word" and toks[j][1].lower() in _SKIP_BEFORE:
        j -= 1
    if j < 0:
        return False
    kind, tok, _a, _b = toks[j]
    w = tok.lower()
    before = toks[j - 1][1].lower() if j else ""
    if kind == "sym":
        return tok in "<>≤≥≦≧" or (tok == "=" and before in ("<", ">"))
    if w in _CUE_NOUNS and (before in _COMPARISONS or _has_figure(toks, j)):
        return False  # "below target 54%", "the 68°F high limit 43%": the figure is a result
    return (
        w in _CUE_BEFORE
        or (w == "than" and before in _CUE_THAN)
        or (w in ("least", "most") and before == "at")
        or (w == "to" and before == "up")
    )


def _cue_subject(toks: list, j: int) -> bool:
    """A figure stated as what a threshold, target or setpoint is (#328): "the target of AHU-1
    is 55°F", "the high-limit lockout at 65°F", "its setpoint is flat at ~55F". A cue noun
    earlier in the clause, with no figure and no comparison between, makes it a threshold."""
    seen = 0
    while j >= 0 and seen < 8:
        kind, tok, _a, _b = toks[j]
        if kind == "num" or (kind == "sym" and tok in ",;:()[]!?.|/"):
            return False
        if kind == "word":
            w = tok.lower()
            last = w.split("-")[-1]
            if w in _SUBJECT_CUES or last in _SUBJECT_CUES:
                before = toks[j - 1][1].lower() if j else ""
                return before not in _COMPARISONS and not _has_figure(toks, j)
            if not (w in _CUE_LINK or tok.startswith("QQ")):
                return False  # "the high-limit rule flagged 50 hours": not what the limit is
            seen += 1
        j -= 1
    return False


def _has_figure(toks: list, j: int) -> bool:
    """Whether the cue noun at token ``j`` comes right after a figure of its own ("68°F high")."""
    j -= 1
    while j >= 0 and toks[j][0] == "word" and toks[j][1].lower() in ("high", "low"):
        j -= 1
    while j >= 0 and (
        (toks[j][0] == "sym" and toks[j][1] in "%°")
        or (toks[j][0] == "word" and toks[j][1].lower() in _UNITS)
    ):
        j -= 1
    return j >= 0 and toks[j][0] == "num"


def _cue_after(toks: list, k: int) -> bool:
    """A limit word just after a figure and its unit ("20% min", "65°F high limit", "the 30%
    daily CV(RMSE) tier")."""
    while k < len(toks) and toks[k][0] == "word" and toks[k][1].lower() in ("high", "low"):
        k += 1
    if k < len(toks) and toks[k][0] == "word" and toks[k][1].lower() in _CUE_AFTER:
        return True
    # "90% fan speed or more": a bound
    words = [t[1].lower() for t in toks[k : k + 5] if t[0] == "word"]
    for a, b in zip(words, words[1:]):
        if a == "or" and b in _OR_BOUND:
            return True
    # "the 30% daily CV(RMSE) tier": a tier named a few words on, with no figure between
    seen = 0
    while k < len(toks) and seen < 6:
        kind, tok, _a, _b = toks[k]
        if kind == "num" or (kind == "sym" and tok in ",;:!?.|/"):
            return False
        if kind == "word":
            if tok.lower() in ("tier", "threshold", "allowance"):
                return True
            if tok.lower() in _NOUN_STOP or tok.lower() in _COMPARISONS:
                return False  # "+0.5F beyond the allowance" is a result against it
            if tok.lower() in ("against", "versus", "vs", "compared"):
                return False  # (0112-cite14) "13.2 a day against a threshold of 6": a result
            seen += 1
        k += 1
    return False


def _scan_noun(toks: list, k: int, of: bool = False) -> str:
    """The first counted thing (or unit word) in the 3 words from token ``k``, stopping at a
    figure, punctuation or a stop word; ``of``: what a percentage is of, in 5 words and past a
    count ("46% of the 64 free-cooling hours" is of hours). A part of a total counts what its
    total counts: "20 of the 106 flagged hours", "9 out of 11 points" (#336)."""
    seen, lead = 0, True
    if not of:
        x = k + (k < len(toks) and toks[k][1].lower() == "out")
        if x < len(toks) and toks[x][1].lower() == "of":
            x += 1
            while x < len(toks) and toks[x][1].lower() in _DEFINITE:
                x += 1
            if x < len(toks) and toks[x][0] == "num":
                return _scan_noun(toks, x + 1)
    if (
        not of
        and k + 1 < len(toks)
        and toks[k][1].lower() == "of"
        and toks[k + 1][1].lower() in ("them", "these", "those", "which")
    ):
        k += 2  # "2 of them returned a result"
    while k < len(toks) and seen < (5 if of else 3):
        kind, tok, _a, _b = toks[k]
        w = tok.lower()
        if kind == "sym" and tok in "'’" and k + 1 < len(toks) and toks[k + 1][1].lower() == "s":
            k += 2  # (0112-cite14) a possessive: "11% of PLANT-1's run hours" is of hours
            continue
        number = kind == "num" or (kind == "word" and _word_number(w) is not None)
        if of and number:
            seen += 1
            k += 1
            continue
        if kind != "word" or w in _NOUN_STOP or number:
            return ""
        unit = _UNITS.get(w) if len(w) > 1 else None
        if unit:
            return unit
        n = _noun(w)
        nxt = toks[k + 1][1].lower() if k + 1 < len(toks) else ""
        if n and nxt not in _CUE_NOUNS:  # "the 20.0 fault threshold" counts no faults
            return n
        k += 1
        # (0112-cite16) "780 judged occupied fan-on samples": participles right after the figure
        # ("judged", "flagged") say which of them, not another thing, so they do not count
        # towards the words scanned
        lead = lead and w.endswith("ed") and not w.endswith("eed") and len(w) > 4
        if not lead:
            seen += 1
    return ""


# --------------------------------------------------------------------------- facts

#: structured fields of a fact that name its subject (an equipment, a facility, a meter)
_SUBJECT_KEYS = ("equip", "facility_id", "meter", "subject")
#: structured fields that are names: never read for dates
_NAME_KEYS = frozenset((*_SUBJECT_KEYS, "id", "rule", "role", "finding_id", "finding_ids", "kind"))
#: the point roles a sentence may name, and what a fact about each says (#328): the phrases a
#: sentence uses, then the words (role ids with "_" read as spaces) a fact's text, fields or
#: subject uses
_ROLE_FAMILIES = (
    ("supply air", r"\bsupply[\s-]air\b|\bdischarge[\s-]air\b|\bSAT\b", r"\bsupply air\b|\bsat\b"),
    ("return air", r"\breturn[\s-]air\b|\bRAT\b", r"\breturn air\b|\brat\b"),
    ("mixed air", r"\bmixed[\s-]air\b|\bMAT\b", r"\bmixed air\b|\bmat\b"),
    (
        "outdoor air",
        r"\boutdoor[\s-]air\b|\boutside[\s-]air\b|\bOAT\b",
        r"\boutdoor air\b|\boutside air\b|\boat\b|\boa\b|\boaf\b",
    ),
    (
        "heating valve",
        r"\bheating[\s-]valve|\bheat[\s-]valve|\bhot[\s-]water[\s-]valve|\bHW[\s-]valve",
        r"\bheat valve\b|\bheating valve\b|\bhw\b|\bhot water\b",
    ),
    (
        "cooling valve",
        r"\bcooling[\s-]valve|\bcool[\s-]valve|\bchilled[\s-]water[\s-]valve|\bCHW[\s-]valve",
        r"\bcool valve\b|\bcooling valve\b|\bchw\b|\bchilled water\b",
    ),
    ("setpoint", r"\bset[\s-]?points?\b", r"\bsetpoints?\b|\bsp\b|\bset point\b"),
)
_ROLE_RX = tuple((n, re.compile(s, re.I), re.compile(f)) for n, s, f in _ROLE_FAMILIES)


def _labelled(qty: list) -> list:
    """A fact's figures, each with the words that tell it from the figures of the same unit
    listed with it (#332): ``86%`` of "HW-leak 86% / CHW-leak 0%" is the "heat" one, and "cool"
    is its sibling's."""
    seen: dict = {}
    for q in qty:
        if q.at >= 0 and q.role != "setting":  # "fan_heat_f = 2.0": named, not labelled
            seen[(q.at, q.unit)] = (q.pre or q.post, q.grp, q.role)
    out = []
    for q in qty:
        if (q.at, q.unit) not in seen:
            out.append(q)
            continue
        own = seen[(q.at, q.unit)][0]
        others = set()
        for (at, unit), (words, grp, role) in seen.items():
            # (0112-cite14) a threshold is told apart from the thresholds listed with it, not
            # from the results ("66% of run hrs below 40%": 40% is the only threshold)
            if unit == q.unit and at != q.at and grp == q.grp and role == q.role:
                others |= words
        out.append(replace(q, label=frozenset(own - others), sib=frozenset(others - own)))
    return out


def _told_apart(qty: list) -> list:
    """A fact's figures, each with the families whose labels tell apart the figures of its unit
    in this sentence (#336): "HW-leak 86% / CHW-leak 0%" (the side), "9 trusted, 2 suspect"
    (the trust class), "FC10 ... 100%; FC11 ... 56%" (the fault condition)."""
    seen: dict = {}
    for q in qty:
        for fam, label in q.fam:
            if q.unit:  # a bare number has no unit to list others of
                seen.setdefault((q.unit, fam), set()).add(label)
    out = []
    for q in qty:
        on = frozenset(f for (u, f), labels in seen.items() if u == q.unit and len(labels) > 1)
        out.append(replace(q, famon=on) if on else q)
    return out


def _parts(qty: list) -> list:
    """A fact's counts labelled with a trust class or a verdict (#336), as ``(unit, family,
    label, value, total)``: "9 trusted" of "11 matching points judged: 9 trusted, 2 suspect" is
    ``("point", "trust", "trusted", 9, 11)``; the total is the figure of its unit before it with
    no label of that family (None when there is none)."""
    out = []
    for q in qty:
        if not q.unit or q.at < 0:
            continue
        for fam, label in q.fam:
            if fam not in ("trust", "verdict"):
                continue
            head = [
                h.value
                for h in qty
                if 0 <= h.at < q.at
                and h.unit == q.unit
                and fam not in dict(h.fam)
                and h.value >= q.value
            ]
            out.append((q.unit, fam, label, q.value, head[-1] if head else None))
    return out


#: a paging notice: "'findings' shows rows 1-25 of 223"
_PAGED = re.compile(r"'([A-Za-z_ ]+)' shows rows? (\d+)(?:-(\d+))? of (\d+)")


def _paged(text: str) -> list:
    """The figures of a paging notice, with the thing its list counts (#332): "rows 1-25 of
    223" of 'findings' are 25 and 223 findings."""
    m = _PAGED.search(text)
    noun = _noun(m.group(1).split()[-1]) if m else ""
    if m is None or not noun:
        return []
    return [
        _Qty(Decimal(v), "", noun, "", "result", False) for v in m.groups()[1:] if v is not None
    ]


#: (#342) a finding's "conditional on <comparison> <verdict>": that verdict is the comparison's
_COND_VERDICT = re.compile(
    r"(conditional\s+on\s+(?:the\s+)?[\w:./\-]+(?:\s+[\w:./\-]+)?\s+)(?:warn|warning|fault|ok|info|"
    r"passed|failed|disagrees|agrees)\b",
    re.I,
)
#: (#342) words that say a sentence speaks of what a finding is conditional on
_COND_TALK = re.compile(
    r"\b(?:conditional|condition|conditions|rests?|resting|depends?|depending|hinges?|reference|"
    r"comparison|sensor|sensors|sensor_drift|input|inputs|logger)\b",
    re.I,
)


#: (#344) a verdict said of a named rule: "warns on leaking_valve", "the leaking_valve result is
#: a warn", "a leaking_valve warn" (``t`` the rule's placeholder, ``v`` the verdict word)
_RV_WORD = r"faults?|faulted|fail(?:s|ed)?|warns?|warnings?|ok|pass(?:es|ed)?"
_RULE_VERDICT = (
    re.compile(
        rf"(?<!not )(?<!n't )(?<!never )\b(?P<v>{_RV_WORD})\s+(?:on|for|in|under)\s+"
        rf"(?:(?:its|the|their)\s+)?(?P<t>{_TERM}[a-z]+)\b",
        re.I,
    ),
    re.compile(
        rf"(?P<t>{_TERM}[a-z]+)\s*(?:'s\s+)?(?:(?:result|finding|check|rule|test|verdict|outcome)"
        r"\s+)?(?:(?:is|was|comes\s+back|came\s+back|returns|returned|gives|gave)\s+)?"
        rf"(?:(?:as\s+)?an?\s+)?(?P<v>{_RV_WORD})\b",
        re.I,
    ),
)


#: (#344) hours outside occupied hours, as a sentence may name them
_OFF_HOURS = frozenset(
    {"unoccupi", "overnight", "night", "nighttim", "weekend", "after-hour", "off-hour"}
)


def _off_hours_problems(p: _Parsed, facts: list) -> list:
    """(#344) Hours outside occupied hours ("unmet during unoccupied hours too", "... and
    overnight") said where every cited fact that gives a share of hours gives it of occupied hours
    only, and none of them names those other hours."""
    said = sorted(p.words & _OFF_HOURS)
    if not said:
        return []
    if any(fc.claims.words & _OFF_HOURS for fc in facts):
        return []
    occupied = [
        fc
        for fc in facts
        if any(
            "occupi" in q for nouns in fc.quant_nouns.values() for qs in nouns.values() for q in qs
        )
    ]
    if not occupied:
        return []
    return [f"{said[0]!r} hours: the cited facts give occupied hours only"]


def _negated_said_problems(p: _Parsed, facts: list) -> list:
    """(#344) What a cited fact says is not so, said as so: "its kBtu cost is calculated" against
    "no kBtu cost is calculated". A fact's negation of two or more words (what it negates and
    what it says of it) that the sentence affirms every one of, where no cited fact affirms them
    all itself."""
    out: list = []
    for fc in facts:
        for n in fc.claims.negs:
            # a zero or a "no ..." that says what is not done of it ("no kBtu cost is
            # calculated"); a bare "not costed" shares its words with too much else
            if n.kind not in ("zero", "np") or not n.pred or n.verdict:
                continue
            said = set(n.words) | set(n.pred)
            if len(said) < 2 or n.head not in said or said & _FAMILY_STEMS:
                continue  # "0 untrusted": a count of a label, which the counts read
            if not said <= p.affirmed:
                continue
            if any(said <= g.claims.affirmed for g in facts):
                continue
            out.append(f"{n.raw!r}: the cited fact {fc.id!r} says it is not so")
            break
    return out


#: (#344) words that say a result is a re-judge's, with an input corrected
_REJUDGE_TALK = re.compile(
    r"\b(?:re-?judg\w*|correct\w*|uncorrect\w*|bias\w*|offset|adjust\w*|taken\s+off|removed|"
    r"explain\w*|would|once|after|if|when|without\s+the|account\w*\s+for|reference)\b",
    re.I,
)


def _rejudged_as_own_problems(p: _Parsed, facts: list, text: str) -> list:
    """(#344) A re-judge's verdict said as the rule's result: "AHU-1 passes leaking_valve" citing
    a fault re-judged ok with its sensor corrected. Where a cited fact is a re-judge whose verdict
    is not the finding's severity, a sentence that gives a rule that verdict must say it is the
    re-judge's ("corrected for the bias", "once re-judged", "after the offset is taken off").
    What the re-judge shows of the equipment ("the valve did not leak") is the fact's (#328)."""
    rj = [fc for fc in facts if fc.kind == "reference_effect" and fc.superseded and fc.own]
    if not rj or not p.rules or _REJUDGE_TALK.search(text or _UNMASK.sub(" ", p.masked)):
        return []
    said = set(p.verdicts) & set().union(*(fc.own for fc in rj))
    if said:
        return [
            f"{sorted(said)[0]}: said as the rule's result, but the cited fact gives it only for "
            "the re-judge with the input corrected"
        ]
    return []


def _rule_verdict_problems(p: _Parsed, facts: list) -> list:
    """(#344) A verdict a sentence says of a named rule is that rule's own: some cited fact that
    names the rule gives it, not only in its "conditional on ... warn" (the sensor comparison's)
    and not a fact about another thing (a sensor_trust comparison's own warn). Facts that name
    no such rule leave it to the other checks."""
    out: list = []
    seen: set = set()
    for rx in _RULE_VERDICT:
        for m in rx.finditer(p.masked or ""):
            rule = str(p.marks.get(m.group("t"), "")).lower()
            v = _VERDICT.get(m.group("v").lower())
            if not rule or v not in ("fault", "warn", "ok") or (rule, v) in seen:
                continue
            seen.add((rule, v))
            named = [fc for fc in facts if rule in fc.claims.rules]
            if not named:
                continue
            # a re-judged finding's earlier severity still names it ("the leaking_valve fault")
            if not any(v in fc.claims.verdicts - fc.cond for fc in named):
                out.append(
                    f"verdict {m.group('v')!r} of {rule}: the cited fact for {rule} gives it "
                    "another verdict (a sensor comparison's verdict is not the rule's)"
                )
    return out


class _FactClaims:
    """What one fact exposes to the matcher: the claims of its text plus its structured fields
    (``value`` and ``unit``; ``value`` / ``verdict`` / ``severity`` as a verdict; ``direction``;
    ``subject``; every string field as a name it may carry; the dates of its non-name fields;
    ``rank``). A fact with ``basis: "claimed"`` (a claim's own figure) supports a figure only in
    a sentence that presents it as a claim."""

    def __init__(self, fact, names):
        self.id = str(getattr(fact, "id", "") or "")
        text = str(getattr(fact, "text", "") or "")
        data = getattr(fact, "data", None)
        data = data if isinstance(data, dict) else {}
        self.kind = str(getattr(fact, "kind", "") or data.get("kind") or "")
        p = _Parsed()
        self.parts = []  # (unit, family, label, value, total): "9 trusted" of "11 points" (#336)
        shares: list = []  # (#341) (a share, what qualifies its noun)
        # (#342) the verdicts only its "conditional on sensor_drift:supply_air_temp warn" gives:
        # the reference comparison's, not the finding's
        self.cond: set = set()
        for piece in _split_sentences(text):
            q = _parse(piece, names, fact=True)
            if _COND_VERDICT.search(piece):
                self.cond |= (
                    q.verdicts - _parse(_COND_VERDICT.sub(r"\1", piece), names, fact=True).verdicts
                )
            qty = _told_apart(_labelled(q.qty))
            mine = [(f, q.share_quals.get(f.at, frozenset())) for f in qty if f.unit == "%"]
            for i, (f, quals) in enumerate(mine):
                if not quals and f.base:  # "HW-leak 86% / CHW-leak 0% of both-valves-shut ..."
                    near = mine[i + 1 :] + mine[:i][::-1]  # "100% of occupied hours (too hot 100%"
                    quals = next((qq for g, qq in near if g.base == f.base and qq), quals)
                shares.append((f, quals))
            if any(qq for _f, qq in shares):
                by = {id(f): qq for f, qq in shares}
                qty = [replace(f, quals=by[id(f)]) if by.get(id(f)) else f for f in qty]
            self.parts += _parts(qty)
            p.qty += qty + _paged(piece)
            p.negs += q.negs
            p.counts += q.counts
            p.causes += q.causes
            p.sups += q.sups
            p.quant_of += q.quant_of
            p.whole_words.update(q.whole_words)
            for attr in (
                "dates",
                "times",
                "ids",
                "verdicts",
                "dirs",
                "affirmed",
                "words",
                "polar",
                "polar_aff",
                "quant",
                "ranks",
                "rules",
                "wholes",
            ):
                getattr(p, attr).update(getattr(q, attr))
        if "down?" in p.dirs:  # "this saving ...": as the fact's own figure gives it (#339)
            p.dirs.discard("down?")
            if "up" not in p.dirs:
                p.dirs.add("down")
        value = data.get("value")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            unit = data.get("unit")
            u = _unit_name(unit)
            try:
                d = Decimal(str(value))
                p.qty.append(_Qty(abs(d).normalize(), "-" if d < 0 else "", u, "", "result", False))
            except InvalidOperation:
                pass
        v = data.get("verdict")
        if isinstance(v, str) and v.lower() in _VALUE_DIRECTION:  # "reduced": a decrease
            p.dirs.add(_VALUE_DIRECTION[v.lower()])
        # a claim's own figure (``basis: "claimed"``) supports only a sentence that says it is a
        # claim, never a measured statement
        self.claimed = data.get("basis") == "claimed" or data.get("kind") == "claimed_figure"
        own = set()  # the verdicts its structured fields give it (not its text's lists)
        for key in ("value", "verdict", "severity"):
            v = data.get(key)
            if isinstance(v, str) and v.lower() in _VALUE_VERDICT:
                p.verdicts.add(_VALUE_VERDICT[v.lower()])
                if key != "severity":
                    own.add(_VALUE_VERDICT[v.lower()])
        self.own = own
        self.cond -= own
        # a finding re-judged (#332): its severity before the re-judge is not its verdict, so it
        # supports a sentence only where that names the finding ("the leaking_valve fault")
        self.superseded = set()
        sev = str(data.get("severity") or "").lower()
        if data.get("kind") == "reference_effect" and _VALUE_VERDICT.get(sev) not in own:
            self.superseded = {_VALUE_VERDICT[sev]} if sev in _VALUE_VERDICT else set()
        v = data.get("direction")
        if isinstance(v, str) and v.lower() in _VALUE_DIRECTION:
            p.dirs.add(_VALUE_DIRECTION[v.lower()])
        for holder in (data, data.get("data") if isinstance(data.get("data"), dict) else {}):
            r = holder.get("rank")
            if isinstance(r, int) and not isinstance(r, bool):
                p.ranks.add(r)
        # what it says all, every, whole or most of (#340): only its own quantifiers, each with
        # its noun ("every issue", "the whole window", "all 2,016 valid samples"), and a share
        # of 100% (or above half) with what it is of; a word of its own that is no quantifier of
        # anything ("6 results in all", "not at all") supports none
        # (#341) each with what qualifies its noun ("all 2,016 valid samples": valid; "100% of the
        # 1671 free-cooling hours": free-cooling), which a sentence's quantifier must say too
        self.quant_nouns: dict = {"all": {}, "most": {}}
        for qc, key, _raw, quals in p.quant_of:
            if key:
                self.quant_nouns[qc].setdefault(key, set()).add(quals)
        for q, quals in shares:
            if q.role != "result" or not isinstance(q.value, Decimal):
                continue
            qc = "all" if q.value == 100 else ("most" if 50 < q.value < 100 else "")
            if qc:
                p.quant.add(qc)
                for key in {q.base} - {""} | set(q.post) | set(q.pre):
                    self.quant_nouns[qc].setdefault(key, set()).add(quals)
        for q in p.qty:  # "biased +3.0", "bias -2.1 °F": the point reads high / low (#340)
            if q.sign in ("+", "-") and q.value and {"bia", "bias"} & q.pre:
                p.polar_aff.add("high" if q.sign == "+" else "low")
        if self.quant_nouns["all"]:
            p.quant.add("all")
        if self.quant_nouns["most"]:
            p.quant.add("most")
        strings = [text.lower(), str(getattr(fact, "equip", "") or "").lower()]
        _strings(data, strings, p)
        self.claims = p
        self.said = strings[0]  # its text, lower case (0112-cite10: the words of its notes)
        self.hay = "\n".join(strings)
        roles = re.sub(r"[_\-]+", " ", self.hay)
        self.roles = {n for n, _s, f in _ROLE_RX if f.search(roles)}
        subj = data.get("subject") if isinstance(data.get("subject"), dict) else {}
        self.point = bool(data.get("role") or subj.get("role"))  # a fact about one point
        self.rule = str(data.get("rule") or "")  # (0112-cite16) the rule it is a result of
        self.subjects = {
            str(v).lower()
            for v in (
                getattr(fact, "equip", ""),
                data.get("role"),
                data.get("facility_id"),
                *(
                    (data["subject"].get(k) for k in ("equip", "role", "facility_id"))
                    if isinstance(data.get("subject"), dict)
                    else ()
                ),
            )
            if v
        }
        # what it is about, by kind of item (#338): its equipment, point, meter, facility
        eq = str(getattr(fact, "equip", "") or subj.get("equip") or "")
        role = str(data.get("role") or subj.get("role") or "")
        self.item = {
            "equip": eq,
            "point": f"{eq} {role}".strip() if eq and role else "",
            "meter": str(data.get("meter") or subj.get("meter") or eq),
            "facility": str(data.get("facility_id") or subj.get("facility_id") or "")
            if not eq
            else "",
            "role": role,  # a point's name alone ('"heat_valve" and "oa_damper"', #339)
        }
        self.rule_name = str(data.get("rule") or "")  # (0112-cite14) the rule it is about
        self.facility = str(data.get("facility_id") or subj.get("facility_id") or "").lower()
        # (#341) the rule it is about, for a sentence that names one rule
        found = str(data.get("finding_id") or subj.get("finding") or "")
        self.rule = str(data.get("rule") or found.split("@")[0] or "").lower()
        # (0112-cite13) a caveat given for some of its rule's results: the units it names
        part = data.get("of") if self.kind == "caveat" else None
        units = data.get("equips") or ([data["equip"]] if data.get("equip") else [])
        self.part_of = (
            (int(part), tuple(str(u) for u in units))
            if isinstance(part, int) and not isinstance(part, bool) and units
            else None
        )
        self.windows = _windows(data, text)  # (#341) the stretches of time it covers
        # (#342) its baseline period's: a saving is for its reporting period, not its baseline's
        self.base_windows = set(
            _windows({}, " ".join(re.findall(r"baseline period [^;:()]*", text)))
        )
        for h in [data] + [v for v in data.values() if isinstance(v, dict)]:
            da, db = _day(h.get("baseline_start")), _day(h.get("baseline_end"))
            if da and db and da <= db:
                self.base_windows.add((da, db))
            v = h.get("baseline_period")
            if isinstance(v, (list, tuple)) and len(v) == 2:
                da, db = _day(v[0]), _day(v[1])
                if da and db and da <= db:
                    self.base_windows.add((da, db))
        # (#341) "coverage 100% of its own span": all of the point's own span, not of the window
        self.own_span = bool(re.search(r"\b100(?:\.0+)?\s*%\s+of\s+its\s+own\s+span", text, re.I))
        # (#341) a coverage of all of its window or span ("coverage 100.0% of the whole window")
        self.full = bool(
            re.search(
                r"\bcoverage\b[^.;:]{0,60}?\b100(?:\.0+)?\s*%|\b100(?:\.0+)?\s*%\s+coverage",
                text,
                re.I,
            )
        ) or (
            str(data.get("kind") or "") in ("coverage", "equip_coverage", "point_coverage")
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value >= 100
        )
        self.has_rule = bool(data.get("rule") or data.get("finding_id") or p.rules) or (
            isinstance(data.get("subject"), dict) and bool(data["subject"].get("finding"))
        )

    def names(self, name: str) -> bool:
        if name in self.claims.ids:
            return True
        return re.search(rf"(?<![a-z0-9_]){re.escape(name)}(?![a-z0-9_])", self.hay) is not None


_DAY = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_RANGE = re.compile(
    r"(\d{4}-\d{2}-\d{2})[T \d:.]*\s+(?:to|until|through|-|–)\s+(\d{4}-\d{2}-\d{2})"
)


def _day(v):
    m = _DAY.match(str(v or "").strip())
    if m is None:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _windows(data: dict, text: str) -> list:
    """The stretches of time a fact covers, as ``(first day, last day)`` (#341): its text's "from
    X to Y" ranges and its fields' (``start`` / ``end``, ``overlap_start`` / ``overlap_end``, a
    ``*_period`` pair, a metric's ``baseline_start`` / ``reporting_end``)."""
    out = []
    for a, b in _RANGE.findall(text or ""):
        da, db = _day(a), _day(b)
        if da and db and da <= db:
            out.append((da, db))
    holders = [data] + [v for v in data.values() if isinstance(v, dict)]
    for h in holders:
        for a, b in (
            ("start", "end"),
            ("overlap_start", "overlap_end"),
            ("baseline_start", "baseline_end"),
            ("reporting_start", "reporting_end"),
        ):
            da, db = _day(h.get(a)), _day(h.get(b))
            if da and db and da <= db:
                out.append((da, db))
        for k, v in h.items():
            if str(k).endswith("_period") and isinstance(v, (list, tuple)) and len(v) == 2:
                da, db = _day(v[0]), _day(v[1])
                if da and db and da <= db:
                    out.append((da, db))
    return sorted(set(out))


_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m and m != "May"})
_SEASONS = {
    "summer": (6, 8),
    "winter": (12, 2),
    "spring": (3, 5),
    "fall": (9, 11),
    "autumn": (9, 11),
}
#: (#342) the nouns of a stretch of time the span rule reads ("all of June"): not a quantifier's
_SPAN_KEYS = frozenset(
    {_stem(m) for m in _MONTHS} | set(_MONTHS) | {_stem(x) for x in _SEASONS} | set(_SEASONS)
)
_MONTH_RX = "|".join(
    sorted((m for m in _MONTHS if len(m) > 3 or m == "may"), key=len, reverse=True)
)
#: (#341) the words that say a whole stretch of time: "all year", "throughout 2025", "the whole
#: of May", "every day in May 2025", "for months", "year-round"
_SPAN_ALL = (
    r"(?:all\s+through(?:out)?(?:\s+the)?|all(?:\s+of)?|the\s+whole(?:\s+of)?|the\s+entire(?:ty\s+of)?|"
    r"throughout(?:\s+the)?|"
    r"for\s+(?:all|the\s+whole|the\s+entire)(?:\s+of)?|(?:every|each)\s+(?:single\s+)?(?:day|hour|week|"
    r"month)\s+(?:of|in|during|across|throughout)(?:\s+the)?|across(?:\s+the)?(?:\s+whole|\s+entire)?|"
    r"over\s+the\s+(?:whole|entire|full)|the\s+full|in\s+all\s+of|during\s+(?:all|the\s+whole|"
    r"the\s+entire)(?:\s+of)?|the\s+entire\s+month\s+of|the\s+whole\s+month\s+of)"
)
_SPANS = (
    (
        "cal_month",
        re.compile(
            rf"\b{_SPAN_ALL}\s+(?:the\s+month\s+of\s+)?({_MONTH_RX})\b(?:\s+(\d{{4}})(?![-/.]\d))?",
            re.I,
        ),
    ),
    (
        "cal_year",
        re.compile(
            rf"\b{_SPAN_ALL}\s+(?:the\s+years?\s+)?(\d{{4}})(?![-/.]\d)((?:\s*(?:,|and|&|to|through|-|–)\s*\d{{4}}\b(?![-/.]\d))*)",
            re.I,
        ),
    ),
    (
        "relative",
        re.compile(
            rf"\b{_SPAN_ALL}\s+(?:last|this|next|past|previous|prior)\s+(year|month|week|summer|winter|spring|fall|autumn|season)\b",
            re.I,
        ),
    ),
    (  # (#342) "over the past year", "every day this year", "in the last 12 months"
        "relative",
        re.compile(
            r"\b(?:over|in|during|for|across|throughout|within|all|every\s+day|each\s+day|every\s+hour)"
            r"\s+(?:of\s+)?(?:the\s+)?(?:past|last|previous|prior|this|current|coming|next)\s+"
            r"(?:(?:\d+|two|three|four|six|twelve|few|several|couple\s+of)\s+)?"
            r"(years?|months?|weeks?|summer|winter|spring|fall|autumn|seasons?|quarters?)\b(?!\s+of\b)",
            re.I,
        ),
    ),
    (  # (#342) a range of months: "from January to October 2018", "through May and June 2025"
        "month_range",
        re.compile(
            rf"\b(?:from|between|through(?:out)?|during|across|over|for|all\s+of|all\s+through)\s+"
            rf"(?:the\s+months\s+of\s+)?({_MONTH_RX})\b(?:\s+(\d{{4}})(?![-/.]\d))?\s*(?:to|through|until|till|"
            rf"and|&|-|–)\s*({_MONTH_RX})\b(?:\s+(\d{{4}})(?![-/.]\d))?",
            re.I,
        ),
    ),
    (  # (#344) a range of months with its year and no lead, or after "in": "read 0 % May
        # through June 2025", "May–June 2025", "in May-June 2025" (a range word, not "and")
        "month_range",
        re.compile(
            rf"(?<![\w-])(?:in\s+)?({_MONTH_RX})\b(?:\s+(\d{{4}})(?![-/.]\d))?\s*(?:to|through|"
            rf"thru|until|till|-|–|—)\s*({_MONTH_RX})\b\s+(\d{{4}})(?![-/.]\d)",
            re.I,
        ),
    ),
    (  # (#344) a time said from today with no lead: "this month", "last year", "since the start
        # of the year", "lately", "these days", "in recent months", "since installation" ("the
        # last week of May" is a part of a window, not from today)
        "relative",
        re.compile(
            r"\b(?:(?:this|last|past|current)\s+(year|month|week|quarter|summer|winter|season)\b"
            r"(?!\s+of\b)(?!['’]s)|since\s+the\s+(?:start|beginning)\s+of\s+(?:the|this)\s+"
            r"(year|month|week)\b|\b(?:lately|nowadays|these\s+days|of\s+late|in\s+recent\s+"
            r"(?:days|weeks|months|years)|since\s+(?:its\s+)?(?:installation|commissioning)|since\s+"
            r"(?:it\s+was\s+)?(?:installed|commissioned))\b)",
            re.I,
        ),
    ),
    (  # (#344) a start said of a month: "from the start of May 2025", "from early May 2025"
        "month_start",
        re.compile(
            rf"\bfrom\s+(?:the\s+(?:very\s+)?(start|beginning)\s+of|(early))\s+({_MONTH_RX})\b"
            r"\s+(\d{4})(?![-/.]\d)",
            re.I,
        ),
    ),
    (  # (#342) a quarter: "throughout Q3 2018", "all of the third quarter"
        "quarter",
        re.compile(
            rf"\b{_SPAN_ALL}\s+(?:the\s+)?(?:q([1-4])|(first|second|third|fourth)\s+quarter)"
            r"(?:\s+(?:of\s+)?(\d{4})(?![-/.]\d))?\b",
            re.I,
        ),
    ),
    ("season", re.compile(rf"\b{_SPAN_ALL}\s+(summer|winter|spring|fall|autumn)\b", re.I)),
    (
        "year",
        re.compile(
            rf"\b(?:{_SPAN_ALL}\s+year|year[\s-]round|all\s+year\s+long|every\s+day\s+of\s+the\s+year|for\s+(?:a|one|the)\s+(?:full\s+|whole\s+)?year|for\s+12\s+months|twelve\s+months)\b",
            re.I,
        ),
    ),
    ("season_any", re.compile(rf"\b{_SPAN_ALL}\s+(?:heating\s+|cooling\s+)?season\b", re.I)),
    (
        "month",
        re.compile(
            rf"\b(?:{_SPAN_ALL}\s+month|all\s+month\s+long|for\s+(?:a|one|the)\s+(?:full\s+|whole\s+)?month)\b",
            re.I,
        ),
    ),
    (
        "week",
        re.compile(
            rf"\b(?:{_SPAN_ALL}\s+week|every\s+week|all\s+week\s+long|for\s+(?:a|one|the)\s+(?:full\s+|whole\s+)?week)\b",
            re.I,
        ),
    ),
    (
        "for",
        re.compile(
            r"\b(?:for|over|across)\s+(?:many\s+|several\s+)?(years|months|weeks)\b|\b(years|months|weeks)\s+on\s+end\b",
            re.I,
        ),
    ),
)
#: the days a stretch said with no date needs at least (#341)
_SPAN_DAYS = {
    "year": 365,
    "years": 730,
    "months": 59,
    "weeks": 14,
    "month": 28,
    "week": 7,
    "season_any": 89,
}


def _span_need(kind: str, m) -> tuple:
    """What a stretch of time said needs of a fact's window (#341): ``("days", n)`` at least n days
    long, ``("range", first, last)`` holding those days (for a month or season with no year,
    those days in some year: ``("month", m)`` / ``("season", (a, b))``), or ``("none",)`` (said of
    a time a window cannot hold: "last year")."""
    if kind == "cal_year":  # "the whole of 2017 and 2016": all of those years, in one window
        ys = [int(m.group(1))] + [int(y) for y in re.findall(r"\d{4}", m.group(2) or "")]
        return ("range", date(min(ys), 1, 1), date(max(ys), 12, 31))
    if kind == "cal_month":
        mo = _MONTHS[m.group(1).lower()]
        if m.group(2):
            y = int(m.group(2))
            return ("range", date(y, mo, 1), date(y, mo, calendar.monthrange(y, mo)[1]))
        return ("month", mo)
    if kind == "season":
        return ("season", _SEASONS[m.group(1).lower()])
    if kind == "relative":
        return ("none",)
    if kind == "month_range":
        m1, m2 = _MONTHS[m.group(1).lower()], _MONTHS[m.group(3).lower()]
        y2 = m.group(4) or m.group(2)
        y1 = m.group(2) or y2
        if not y2:
            return ("months", (m1, m2))
        y1, y2 = int(y1), int(y2)
        if (y1, m1) > (y2, m2):
            return ("none",)
        return ("range", date(y1, m1, 1), date(y2, m2, calendar.monthrange(y2, m2)[1]))
    if kind == "month_start":  # (#344) by its first day, or by the tenth for "early"
        mo, y = _MONTHS[m.group(3).lower()], int(m.group(4))
        return ("starts", date(y, mo, 10 if m.group(2) else 1))
    if kind == "quarter":
        qn = (
            int(m.group(1))
            if m.group(1)
            else ("first", "second", "third", "fourth").index(m.group(2).lower()) + 1
        )
        m1, m2 = 3 * qn - 2, 3 * qn
        if m.group(3):
            y = int(m.group(3))
            return ("range", date(y, m1, 1), date(y, m2, calendar.monthrange(y, m2)[1]))
        return ("months", (m1, m2))
    if kind == "for":
        return ("days", _SPAN_DAYS[(m.group(1) or m.group(2)).lower()])
    return ("days", _SPAN_DAYS[kind])


def _holds(need: tuple, w: tuple) -> bool:
    """Whether a fact's window ``w`` (first, last day) holds what a stretch of time needs (#341)."""
    a, b = w
    if need[0] == "days":
        return (b - a).days + 1 >= need[1]
    if need[0] == "range":
        return a <= need[1] and b >= need[2]
    if need[0] == "starts":  # (#344) the window has begun by that day and runs past it
        return a <= need[1] <= b
    if need[0] == "month":
        for y in range(a.year, b.year + 1):
            last = calendar.monthrange(y, need[1])[1]
            if a <= date(y, need[1], 1) and b >= date(y, need[1], last):
                return True
        return False
    if need[0] in ("season", "months"):
        m1, m2 = need[1]
        for y in range(a.year - 1, b.year + 1):
            y2 = y + 1 if m2 < m1 else y
            d1 = date(y, m1, 1)
            d2 = date(y2, m2, calendar.monthrange(y2, m2)[1])
            if a <= d1 and b >= d2:
                return True
        return False
    return False


#: (#344) the words of a saving and of its baseline, and a year or a date said with them
_SAVE_WORD = re.compile(r"\b(?:sav\w*|avoid\w*|reduc\w*|cut|consum\w*|reporting)\b", re.I)
_BASE_WORD = re.compile(r"\bbaselin\w*", re.I)
_CONJ_BREAK = frozenset("and or but then while whereas so yet".split())
_YEAR_OR_DATE = re.compile(
    r"(?<![\d\-/.])((?:19|20)\d\d)(?:-(\d\d)-(\d\d))?(?![\d/]|-(?!\d\d-\d\d))"
)


def _saving_period_problems(vis: str, facts: list) -> list:
    """(#344) A year or a date said of a saving lies in its reporting period, and one said of its
    baseline in the baseline period, where a cited fact gives both: "saved 2.5% from 2016-01-01
    to 2016-12-31", "baselined on 2017 and saved 2.5% in 2016" against a 2016 baseline and a 2017
    reporting period. Each is the baseline's when "baseline" follows it ("a 2017 baseline"), else
    that of the nearest saving or baseline word before it, or failing one, after it. (A bare year
    of a saving in a sentence with no baseline word is :func:`_span_problems`'.)"""
    s = _CITES.sub(" ", vis)
    rep = sorted({w for fc in facts for w in fc.windows if w not in fc.base_windows})
    base = sorted({w for fc in facts for w in fc.base_windows})
    if not rep or not base:
        return []
    marks = sorted(
        [(m.start(), "save") for m in _SAVE_WORD.finditer(s)]
        + [(m.start(), "base") for m in _BASE_WORD.finditer(s)]
    )
    if not any(k == "save" for _a, k in marks):
        return []
    plain = not any(k == "base" for _a, k in marks)
    why: list = []
    for m in _YEAR_OR_DATE.finditer(s):
        if plain and not m.group(2):
            continue  # a bare year with no baseline word: _span_problems reads it
        y = int(m.group(1))
        try:
            day = date(y, int(m.group(2)), int(m.group(3))) if m.group(2) else None
        except ValueError:
            continue
        # "a 2017 baseline", "a 2016 daily baseline", "2017 avoided energy": the word it qualifies
        nxt = re.findall(r"[A-Za-z][\w-]*", s[m.end() : m.end() + 40])[:2] + ["", ""]
        if _BASE_WORD.fullmatch(nxt[0]) or (
            _BASE_WORD.fullmatch(nxt[1]) and nxt[0].lower() not in _CONJ_BREAK
        ):
            side = "base"
        elif _SAVE_WORD.fullmatch(nxt[0]):
            side = "save"
        else:
            before = [k for at, k in marks if at < m.start()]
            after = [k for at, k in marks if at > m.end()]
            side = before[-1] if before else (after[0] if after else "")
        wins = rep if side == "save" else base if side == "base" else []
        if not wins:
            continue
        if day is not None:
            ok = any(a <= day <= b for a, b in wins)
        else:
            ok = any(a.year <= y <= b.year for a, b in wins)
        if not ok:
            what = "the saving's reporting period" if side == "save" else "the baseline period"
            given = ", ".join(f"{a} to {b}" for a, b in wins[:3])
            why.append(f"{m.group(0)!r}: {what} is {given}, not that")
    return why


def _span_problems(vis: str, facts: list) -> list:
    """A stretch of time a sentence says ("all year", "year-round", "for months", "all summer",
    "throughout 2025", "the whole of May", "every day in May 2025") must lie within the window of a
    cited fact (#341): a fact's three weeks hold no "all year"."""
    s = _CITES.sub(" ", vis)
    why: list = []
    seen: set = set()
    if re.search(
        r"\b(?:sav\w*|avoid\w*|reduc\w*|cut|used|uses|consum\w*|reporting)\b", s, re.I
    ) and not (re.search(r"\bbaselin\w*", s, re.I)):
        # (#342) a saving said over a stretch of time: its reporting period, not its baseline's
        wins = {
            id(fc): [w for w in fc.windows if w not in fc.base_windows]
            if set(fc.windows) - fc.base_windows
            else fc.windows
            for fc in facts
        }
        # (#342) and a year said of a saving is one its reporting period is in ("saved 2.5% in
        # 2016" against a 2016 baseline and a 2017 reporting period)
        if any(fc.base_windows and set(fc.windows) - fc.base_windows for fc in facts):
            for y in sorted(
                {int(x) for x in re.findall(r"(?<![\d\-/.])((?:19|20)\d\d)(?![\d\-/])", s)}
            ):
                if not any(a.year <= y <= b.year for fc in facts for a, b in wins[id(fc)]):
                    got = sorted({w for fc in facts for w in wins[id(fc)]})
                    why.append(
                        f"'{y}': the saving is for "
                        + ", ".join(f"{a} to {b}" for a, b in got[:3])
                        + ", not that year"
                    )
    else:
        wins = {id(fc): fc.windows for fc in facts}
    for kind, rx in _SPANS:
        for m in rx.finditer(s):
            if any(a <= m.start() < b for a, b in seen):
                continue
            if kind == "cal_year":
                after = re.findall(r"[A-Za-z][A-Za-z-]*", s[m.end() : m.end() + 40])[:2]
                y = int(m.group(1))
                if not 1900 <= y <= 2100 or any(_counted(w.split("-")[-1]) for w in after):
                    continue  # "all 1671 free-cooling hours": a count, not a year
            seen.add((m.start(), m.end()))
            need = _span_need(kind, m)
            said = " ".join(m.group(0).split())
            if need[0] == "none":
                why.append(
                    f"{said!r}: a time said from today is not one a cited fact's window can hold"
                )
                continue
            if not any(_holds(need, w) for fc in facts for w in wins[id(fc)]):
                wins_all = sorted({w for fc in facts for w in wins[id(fc)]})
                given = (
                    f"the cited facts cover {', '.join(f'{a} to {b}' for a, b in wins_all[:3])}"
                    if wins_all
                    else "no cited fact gives the window it covers"
                )
                why.append(f"{said!r}: {given}, not that")
    return why


#: (#341) the words that say a point or a set of them was logged for all of its window
_COVERAGE_WORDS = re.compile(
    r"\b(?:full|complete|total|100\s*%|continuous|uninterrupted|unbroken|gap[\s-]?free|seamless)"
    r"\s+(?:data\s+)?(?:coverage|data|record|records|trend|trends|trending|history|logging)\b|"
    r"\bfully\s+(?:covered|logged|recorded|trended|sampled|populated)\b|"
    r"\b(?:has|have|had|with|holds?|holding)\s+(?:valid\s+)?(?:data|samples|readings)\s+(?:for|over|across|"
    r"throughout|during)\s+(?:all\s+of\s+)?(?:the\s+)?(?:whole|entire|full|complete)\b|"
    r"\b(?:logged|recorded|trended|sampled|covered|covers|cover|covering|reported|measured|captured|"
    r"present|available)\s+(?:for|over|across|throughout|during)?\s*(?:all\s+of\s+)?(?:the\s+)?"
    r"(?:whole|entire|full|complete)\s+(?:window|period|span|range|time|record)\b|"
    r"\bnever\s+(?:missing|dropped|dropped\s+out)\b|"
    # (#342) "covered fully", "coverage that is full", "complete for the window", "logged
    # throughout the window", "full-window coverage", "recorded in full", "logged continuously"
    r"\bcovered\s+(?:fully|in\s+full|completely|entirely|throughout)\b|"
    r"\bcoverage\s+(?:that\s+is\s+|which\s+is\s+|is\s+|was\s+)(?:full|complete|total|100\s*%)\b|"
    r"\b(?:complete|full|whole)\s+(?:for|over|across|throughout)\s+(?:the\s+)?(?:whole\s+|entire\s+|full\s+)?"
    r"(?:window|period|span|range)\b|"
    r"\b(?:logged|recorded|trended|sampled|covered|reported|measured|captured|present|available|data)\s+"
    r"(?:throughout|across|over\s+all\s+of|for\s+all\s+of|all\s+through)\s+(?:the\s+)?(?:window|period|span|"
    r"range)\b|"
    r"\b(?:has|have|had|with|holds?|shows?|gets?|got|gives?)\s+(?:a\s+|an\s+)?(?:full|whole|entire|"
    r"complete)[\s-]+(?:window|period)\s+(?:coverage|data|record|records|trend|trends|logging|history)\b|"
    r"\b(?:logged|recorded|trended|sampled|covered|captured|data|samples|readings)\s+in\s+full\b|"
    r"\b(?:logged|recorded|trended|sampled|reported)\s+(?:continuously|without\s+(?:a\s+|any\s+)?(?:gaps?|"
    r"breaks?|interruptions?))\b|"
    # (#344) "logged end to end", "recorded throughout" (closing its clause), "logged all window
    # long", "spans the full window"
    r"\b(?:logged|recorded|trended|sampled|reported|captured|measured|covered)\s+(?:end[\s-]+to[\s-]+end\b|"
    r"throughout(?=\s*(?:[.,;:!?)\]]|$))|all\s+(?:window|period|span)\s+long\b)|"
    r"\bspan(?:s|ned|ning)?\s+(?:the\s+)?(?:full|whole|entire|complete)\s+(?:window|period|range)\b",
    re.I,
)


def _coverage_problems(vis: str, facts: list, p=None) -> list:
    """Coverage of all of a window, in any words ("full coverage", "data for the whole window",
    "logged for the entire window", "gap-free data", "fully trended"), needs a cited fact that gives
    a coverage of 100% (#341); (#342) of each unit the sentence names ("LOGGER-1 and AHU-1 have
    full coverage", "A's ... has full coverage, like B's")."""
    m = _COVERAGE_WORDS.search(_CITES.sub(" ", vis))
    if m is None:
        return []
    said = " ".join(m.group(0).split())
    window = bool(re.search(r"\b(?:window|period|range|time|record)\b", said, re.I))
    named = sorted({n for n in (p.ids if p is not None else ()) for fc in facts if n in _units(fc)})
    contrast = re.search(
        r"\b(?:unlike|while|whereas|but|not|than|instead|contrast|opposed|except|apart|only)\b",
        vis,
        re.I,
    )
    for n in named if len(named) > 1 and not contrast else ():
        own = [fc for fc in facts if n in _units(fc)]
        if not any(fc.full and not (window and fc.own_span) for fc in own):
            return [f"{said!r}: no cited fact gives {n!r} a coverage of 100%"]
    site = _site_subject(p, facts, vis) if p is not None and not named else ""
    if site:
        # (#344) "site-north has full coverage": the whole site's, which a cited fact about the
        # site gives (its mean over every point), not a unit's 100% ("AHU-1": 100.0%)
        whole = [fc for fc in facts if fc.facility and not _units(fc)]
        if not any(fc.full and not (window and fc.own_span) for fc in whole):
            return [f"{said!r}: no cited fact gives the whole of {site!r} a coverage of 100%"]
        return []
    if any(fc.full and not (window and fc.own_span) for fc in facts):
        return []
    if window and any(fc.full for fc in facts):
        return [f"{said!r}: a cited fact gives a coverage of 100% of a point's own span only"]
    return [f"{said!r}: no cited fact gives a coverage of 100%"]


#: (0112-cite14) what a rule, a metric or a check is said to need of the data: "the low-load
#: figure needs CHW flow and temperatures", "it requires a supply-air reading"
_NEEDS_RX = re.compile(r"\b(?:needs?|needed|needing|requires?|required|requiring)\s+", re.I)
#: what a fact says a rule needs: its words after "needs" (or "missing", of a rule skipped for a
#: missing input) to the end of that clause; "reads X when mapped" is not a need
_FACT_NEEDS_RX = re.compile(r"\b(?:needs?|needed|requires?|required|missing)\b([^;)\n]*)", re.I)
#: what a fact says a rule reads when the input is there ("reads oat, warmup ... when mapped")
_FACT_READS_RX = re.compile(r"\breads\b([^;)\n]*)", re.I)
#: what ends the thing needed
_NEEDS_END = re.compile(
    r"[,;:.()\[\]!?—–]|\b(?:but|so|because|which|who|while|when|whenever|if|unless|to|before|"
    r"after|since|than|then|until|whereas)\b",
    re.I,
)
#: a hypothetical or an aside before the verb ("you would need", "I'd need"): no claim of a rule
_NEEDS_ASIDE = frozenset("you i we i'd we'd you'd would could might will may should".split())
#: a thing needed that is an input of the data (a point, a reading): only then is it checked
_NEEDS_INPUTS = frozenset(
    "flow flows temperature temperatures temp temps pressure pressures power status speed "
    "humidity damper dampers valve valves airflow co2 setpoint setpoints occupancy enthalpy "
    "command commands signal signals reading readings point points sensor sensors "
    "input inputs meter meters".split()
)
#: what is done, not read: "the valve needs an inspection" is advice, not an input
_NEEDS_ACTIONS = frozenset(
    "check checks checking inspection inspecting repair repairs replacement replacing "
    "recalibration calibration calibrating visit review attention fix fixing look investigation "
    "verification verifying confirming confirmation test testing service maintenance tuning "
    "adjustment reset work".split()
)
#: words of the thing needed that say nothing of which input it is
_NEEDS_GENERIC = frozenset(
    "a an the its their this that these those both either any some all and or of on in at for "
    "with from by as one two each every own also only least more valid trended mapped measured "
    "reading readings point points input inputs signal signals sensor sensors data value values "
    "trend trends it them is be are was were been position positions".split()
)
_NEEDS_INPUT_STEMS = frozenset(_stem(w) for w in _NEEDS_INPUTS)
_NEEDS_GENERIC_STEMS = frozenset(_stem(w) for w in _NEEDS_GENERIC)
#: abbreviations a role id or a fact uses for the words a sentence spells out, and back
_NEEDS_ABBREV = {
    "chw": ("chilled", "water"),
    "hw": ("hot", "water"),
    "cw": ("condenser", "water"),
    "oa": ("outdoor", "air"),
    "oat": ("outdoor", "air", "temperatur"),
    "sat": ("supply", "air", "temperatur"),
    "rat": ("return", "air", "temperatur"),
    "mat": ("mixed", "air", "temperatur"),
    "temp": ("temperatur",),
    "sp": ("setpoint",),
    "dp": ("differential", "pressur"),
}


#: (0112-cite14) an order in time said of two things: "it was followed by a 16 h gap"
_ORDER_RX = re.compile(
    r"\b(?:(?P<after>followed\s+by|succeeded\s+by)|(?P<before>preceded\s+by))\b", re.I
)


def _first_time(fc) -> tuple | None:
    """The earliest date (and time) a fact carries, or None."""
    got = [(d[0], d[1], d[2], d[3] or (0, 0, 0)) for d in fc.claims.dates if d[0]]
    return min(got) if got else None


def _order_problems(vis: str, facts: list) -> list:
    """(0112-cite14) "A was followed by B" / "preceded by B": B is what a cited fact carrying the
    dates (or the figures) said after the words is about, and A every other cited fact; each A
    must come before (followed by) or after (preceded by) B by their dates. With no cited fact
    for one of them the order is not stated."""
    text = _CITES.sub(" ", vis)
    m = _ORDER_RX.search(text)
    if m is None:
        return []
    said = " ".join(m.group(0).split())
    after = _other_dates(text[m.end() :])
    dates = {_date(x) for x in _DATE.finditer(after)}
    timed: list = []
    for fc in facts:
        t = _first_time(fc)
        if t is not None:
            timed.append((fc, t))
    if dates:
        then = [
            (fc, t)
            for fc, t in timed
            if any(_same_day(x, d) for x in fc.claims.dates for d in dates)
        ]
    else:
        nums = set(re.findall(r"\d+(?:\.\d+)?", after))
        then = [(fc, t) for fc, t in timed if nums & set(re.findall(r"\d+(?:\.\d+)?", fc.said))]
    first = [(fc, t) for fc, t in timed if all(fc is not g for g, _t in then)]
    if not then or not first:
        return [f"{said!r}: no cited fact gives the time of each of the two things it orders"]
    if m.group("after"):
        ok = all(t < u for _f, t in first for _g, u in then)
    else:
        ok = all(t > u for _f, t in first for _g, u in then)
    return [] if ok else [f"{said!r}: the cited facts' dates give the other order"]


def _input_words(text: str) -> set:
    """The stems of ``text``'s words, a role id's parts among them (``chw_flow``: chw, flow),
    with each abbreviation's words and each abbreviation whose words are all there."""
    out = {_stem(w) for w in re.findall(r"[a-z0-9]+", text.lower().replace("_", " "))}
    for abbr, spelled in _NEEDS_ABBREV.items():
        if abbr in out:
            out |= set(spelled)
        elif set(spelled) <= out:
            out.add(abbr)
    return out


def _input_problems(vis: str, facts: list) -> list:
    """(0112-cite14) A rule, metric or check said to need an input of the data ("the low-load
    figure needs CHW flow") needs a cited fact that names that input: every word of what is
    needed must be a word of a cited fact (a role id's parts and its abbreviation's words
    count). Advice ("the valve needs an inspection"), an aside ("you would need ...") and a
    negation ("needs no ...", read by the negation rule) are not read here."""
    text = _CITES.sub(" ", vis)
    why: list = []
    if _NEEDS_RX.search(text) is None:
        return why
    have: set = set()  # what a cited fact says is needed
    read: set = set()  # every input a cited fact names as needed or read
    every: set = set()  # the rule's and the unit's own words
    for fc in facts:
        every |= _input_words(" ".join(fc.item.values()) + " " + fc.rule_name)
        for seg in _FACT_NEEDS_RX.findall(fc.said):
            have |= _input_words(seg)
        for seg in _FACT_READS_RX.findall(fc.said):
            read |= _input_words(seg)
    read |= have
    for m in _NEEDS_RX.finditer(text):
        before = re.findall(r"[A-Za-z']+", text[: m.start()].lower())[-3:]
        if any(w in _NEEDS_ASIDE or w.endswith("'d") for w in before):
            continue
        end = _NEEDS_END.search(text, m.end())
        thing = text[m.end() : end.start() if end else len(text)]
        words = re.findall(r"[a-z][a-z0-9]*", thing.lower().replace("_", " "))
        named = "_" in thing or bool(set(words) & (_NEEDS_INPUTS | set(_NEEDS_ABBREV)))
        named = named or bool({_stem(w) for w in words} & (read - _NEEDS_GENERIC_STEMS))
        if not words or words[0] in _NEG or not named:
            continue
        if set(words) & _NEEDS_ACTIONS:
            continue
        said = _input_words(" ".join(words)) - _NEEDS_GENERIC_STEMS
        # every word of the input is a word of what a cited fact says is needed ("CHW flow" of
        # "needs CHW flow and temperatures"), or one naming the rule's or the unit's own
        # ("chiller power" of chiller_staging's "needs power")
        missing = sorted(
            x
            for x in said
            if not x.isdigit()
            and x not in have
            and (x in _NEEDS_INPUT_STEMS or x in _NEEDS_ABBREV or x not in every)
        )
        if missing:
            phrase = " ".join(thing.split())
            why.append(f"{m.group(0).strip()} {phrase!r}: no cited fact says so ({missing[0]!r})")
    return why


# --------------------------------------------------------------------------- (0112-cite15)
# A figure compared with a bound, a position in a band, a sign said in a word, and what CAMBER
# itself does: each must agree with the figures and the words of the cited facts.

#: a figure compared with another in one clause ("0.4% is above the 30% limit", "trust 0.70,
#: below the floor 0.5", "38.1% exceeds 30%", "R2 0.62 < 0.75"): +1 more, -1 less
_REL_PREP = {
    "above": 1,
    "over": 1,
    "beyond": 1,
    "past": 1,
    "below": -1,
    "under": -1,
    "beneath": -1,
}
_REL_VERB = {
    **_words("exceeds exceed exceeded exceeding tops topped surpasses surpassed", 1),
    ">": 1,
    "≥": 1,
    "<": -1,
    "≤": -1,
}
_REL_THAN = {
    **_words("greater higher larger more bigger wider", 1),
    **_words("less lower smaller fewer narrower", -1),
}
#: what may stand between a figure and its comparison ("0.4% is well below", "0.70, which is
#: above"): a verb of being or reading, an adverb of degree, a comma or an opening bracket
_REL_COPULA = frozenset(
    "is was are were be been being sits sat lies lay falls fell stays stayed remains remained "
    "comes came , ( — – which".split()
)
_REL_LINK = _REL_COPULA | frozenset(
    "does do did still well far just slightly comfortably safely clearly much way significantly "
    "substantially considerably also now already thus so therefore it".split()
)
#: the units of a measure (not of a count of things): a figure compared with a bare figure
_MEASURES = frozenset(_UNITS.values())
#: what makes the figure after it a count of things ("all 12", "these 5")
_REL_COUNTED = frozenset("all each both only these those none every".split())
#: what ends the words between a comparison and the figure it compares with
_REL_STOP = frozenset(
    "and or but when while because if for during since until whereas so then than at in on "
    "by from to".split()
)


def _unit_tok(t) -> bool:
    """A token of a figure's unit ("%", "°", "F", "kWh", "hours")."""
    return (t[0] == "sym" and t[1] in "%°$") or (
        t[0] == "word" and (t[1].lower() in _UNITS or t[1].lower() in _DEGREE)
    )


#: (0112-cite16) what makes the figure after it the object of a comparison, not a subject:
#: "+3.4F beyond the 2F fan heat", "0.4 above the floor 0.3"
_REL_OBJECT = frozenset((*_REL_PREP, "than", "vs", "versus", "against"))
#: what may stand between such a word and the figure it takes
_REL_OBJECT_SKIP = frozenset("the a an its their this that his her our your".split())


def _rel_subject(toks, at: dict, x: int) -> int:
    """(0112-cite16) The figure a comparison is said of, from the figure ``x`` nearest before it:
    where ``x`` is itself the object of an earlier comparison word in the clause ("+3.4F
    beyond the 2F fan heat, which is above the delta_thr_f of 3.0"), the clause's subject is
    that word's own figure (+3.4F), not the nearest one (2F)."""
    y = x - 1
    while y >= 0 and toks[y][1].lower() in _REL_OBJECT_SKIP:
        y -= 1
    if y <= 0 or toks[y][0] != "word" or toks[y][1].lower() not in _REL_OBJECT:
        return x
    if toks[y - 1][1].lower() in ("or", "and", "at", "to", "from", "the"):
        return x  # "40% or above the floor": a bound
    z, units = y - 1, 0
    while z >= 0 and toks[z][0] != "num" and _unit_tok(toks[z]) and units < 2:
        z, units = z - 1, units + 1
    return z if z in at else x


def _relation_problems(p: _Parsed) -> tuple:
    """(0112-cite15) ``(why, held)``: a figure the sentence compares with another figure of its
    own ("CV(RMSE) 0.4% is above the 30% limit", "trust 0.70 is below the floor 0.5", "38.1% >
    30%") must stand in that relation to it. A figure right before "above" or "below" with
    nothing between ("3 °F above the setpoint", "50 hours above 65 °F") is a difference or a
    condition, not compared, and so is a share ("66% of run hours below 40%") or a count of
    things against a measure ("11 points are below the 0.5 floor"); "not" turns the comparison
    round. ``held``: the tokens of the "above" / "below" whose comparison holds, which the
    figures settle (a cited fact's own "below" is not its opposite)."""
    toks, n = p.toks, len(p.toks)
    at = {q.at: q for q in p.qty}
    why: list = []
    held: set = set()
    for c in range(1, n):
        kind, tok, _a, _b = toks[c]
        w = tok.lower()
        if w in _REL_PREP and kind == "word":
            how, right, linked = _REL_PREP[w], c + 1, True
        elif w in _REL_VERB:
            how, right, linked = _REL_VERB[w], c + 1, False
        elif kind == "word" and w in _REL_THAN and c + 1 < n and toks[c + 1][1].lower() == "than":
            how, right, linked = _REL_THAN[w], c + 2, True
        else:
            continue
        if toks[c - 1][1].lower() in ("or", "and", "at", "to", "from", "the"):
            continue  # "40% or above", "at or below", "from below": a bound, not a comparison
        x, neg, link, appositive = c - 1, False, False, False
        while x >= 0 and (
            toks[x][1].lower() in _REL_LINK or (toks[x][0] == "word" and _negates(toks[x][1]))
        ):
            neg = neg or _negates(toks[x][1].lower())
            link = link or toks[x][1].lower() in _REL_COPULA
            appositive = appositive or toks[x][1].lower() in (",", "(", "—", "–", "which")
            x -= 1
        if linked and not link:
            continue
        units, x0 = 0, x
        while x >= 0 and toks[x][0] != "num" and _unit_tok(toks[x]) and units < 2:
            x, units = x - 1, units + 1
        if x not in at and link:
            # "0.4% CV(RMSE) is greater than ...": a measure's name between it and its verb
            x, gap = x0, 0
            while (
                x >= 0
                and toks[x][0] != "num"
                and gap < 6
                and (toks[x][0] == "word" or toks[x][1] in "()'’")
            ):
                x, gap = x - 1, gap + 1
            while x >= 0 and toks[x][0] != "num" and _unit_tok(toks[x]):
                x -= 1
            if x in at and at[x].unit and at[x].unit not in _MEASURES:
                x = -1  # "11 points ... are below": a count of things, not a measure
        if x in at:
            x = _rel_subject(toks, at, x)
        left = at.get(x)
        if left is None or left.sign == "±" or left.year:
            continue
        if x and toks[x - 1][1].lower() in _REL_COUNTED:
            continue  # "all 12 are below the trust floor 0.5": a count of things, not a measure
        if left.base and kind == "word" and w in _REL_PREP and not appositive:
            continue  # "66% of run hours were below 40%": the hours are below, not the share
        y, gap = right, 0
        while (
            y < n
            and y not in at
            and gap < 6
            and (toks[y][0] == "word" or toks[y][1] in "()")
            and toks[y][1].lower() not in _REL_STOP
            and not _negates(toks[y][1].lower())
        ):
            y, gap = y + 1, gap + 1
        other = at.get(y)
        if other is None or other.sign == "±" or other.year or other.base:
            continue
        if left.unit != other.unit and not (
            (left.unit or other.unit) in _MEASURES and not (left.unit and other.unit)
        ):
            continue  # another unit, or a count of things against a measure
        lv = -left.value if left.sign == "-" else left.value
        rv = -other.value if other.sign == "-" else other.value
        holds = lv == rv or (lv > rv) == (how > 0)
        if neg:
            holds = lv == rv or not holds
        if not holds:
            said = _span_text(p, x, y)
            why.append(
                f"{' '.join(said.split())!r}: the figures it compares state the opposite "
                f"({left.show()} against {other.show()})"
            )
        else:
            held.add(c)
    return why, held


#: (0112-cite15) a position said in a band: "inside its ± 125 band", "within the uncertainty",
#: "outside the stated band", "within a margin of error of ± 61,282", "within the noise"
_BAND_NOUN = (
    r"(?:(?:uncertainty|confidence|error|prediction|savings?)\s+(?:band|interval|range|bars?)|"
    r"uncertainty|band|margin(?:\s+of\s+error)?|error\s+(?:bars?|margin)|noise|"
    r"±\s*[\d,]+(?:\.\d+)?)"
)
_BAND_AT = re.compile(
    r"\b(?P<neg>(?:not|never)\s+(?:\w+\s+)?|n['’]t\s+(?:\w+\s+)?)?"
    r"(?P<pos>inside|within|outside|beyond|in|out\s+of)\s+"
    r"(?:(?:the|its|their|this|that|a|an|stated|reported|given|own|whole|full|quoted|wide|"
    r"narrow|\d+\s*%|of)\s+){0,4}"
    rf"(?P<noun>{_BAND_NOUN})(?![\w-])",
    re.I,
)
#: "the uncertainty is larger than the saving" (inside), "the saving exceeds its band" (outside)
_BAND_CMP = re.compile(
    r"\b(?P<a>uncertainty|band|margin|saving|savings|avoided\s+energy|estimate|effect|change)\b"
    r"[^.;:\[]{0,40}?\b(?P<cmp>larger|bigger|greater|wider|smaller|less|narrower|exceeds?|"
    r"exceeded)\b(?:\s+than)?[^.;:\[]{0,25}?\b(?P<b>uncertainty|band|margin|saving|savings|"
    r"avoided\s+energy|estimate|effect|change)\b",
    re.I,
)
#: "distinguishable from zero" (outside), "indistinguishable from zero" (inside)
_BAND_ZERO = re.compile(
    r"\b(?P<neg>(?:not|n['’]t|hardly|barely)\s+)?(?P<w>in)?distinguishable\s+from\s+(?:zero|0|"
    r"nothing|no\s+(?:saving|change))\b",
    re.I,
)
#: a fact's estimate and its band: "avoided energy 10,399 (10.0%) ± 161 at 90%"
_FACT_BAND = re.compile(
    r"(?P<x>[-+]?\d[\d,]*(?:\.\d+)?)(?:\s*\((?P<pct>[-+]?\d+(?:\.\d+)?)%\))?\s*±\s*"
    r"(?P<u>\d[\d,]*(?:\.\d+)?)(?:\s*\((?P<upct>\d+(?:\.\d+)?)%\))?"
    r"(?:\s+at\s+(?P<conf>\d+(?:\.\d+)?)%)?"
)
_BAND_FIG = re.compile(r"(?<![\w.\-@/])(?P<s>[-+−])?(?P<v>\d[\d,]*(?:\.\d+)?)(?P<pc>\s*%)?")
_BAND_STRONG = frozenset(("band", "uncertainty", "margin", "noise", "interval", "bar", "bars"))


def _dec(s: str) -> Decimal:
    return Decimal(s.replace(",", "").replace("−", "-"))


def _band_problems(vis: str, facts: list) -> list:
    """(0112-cite15) A position said in a band ("outside the stated band", "within its
    uncertainty", "the uncertainty is larger than the saving", "indistinguishable from zero")
    needs a cited fact that gives the band (an estimate ± its uncertainty), and must agree with
    it: a figure of the sentence's own that is not the band's (a change it supposes) is inside
    when it lies within the estimate ± the uncertainty; with none, it is the estimate that is
    inside when the uncertainty is at least its size (zero lies in the band)."""
    text = _CITES.sub(" ", vis)
    said: list = []  # (as written, inside?)
    for m in _BAND_AT.finditer(text):
        noun = m.group("noun").lower()
        if m.group("pos").lower() == "in" and not re.search(r"\b(?:band|interval)\b", noun):
            continue
        if noun.startswith("±") or set(re.findall(r"[a-z]+", noun)) & _BAND_STRONG:
            inside = m.group("pos").lower() in ("inside", "within", "in")
            said.append((m.group(0), inside != bool(m.group("neg"))))
    for m in _BAND_CMP.finditer(text):
        a, b = m.group("a").lower(), m.group("b").lower()
        band_a = a in ("uncertainty", "band", "margin")
        band_b = b in ("uncertainty", "band", "margin")
        if band_a == band_b:
            continue
        more = m.group("cmp").lower() in ("larger", "bigger", "greater", "wider", "exceed")
        more = more or m.group("cmp").lower() in ("exceeds", "exceeded")
        said.append((m.group(0), more == band_a))  # the band larger: the estimate inside it
    for m in _BAND_ZERO.finditer(text):
        inside = bool(m.group("w")) != bool(m.group("neg"))
        said.append((m.group(0), inside))
    if not said:
        return []
    bands = []
    for fc in facts:
        for m in _FACT_BAND.finditer(fc.said):
            try:
                bands.append(
                    (
                        _dec(m.group("x")),
                        _dec(m.group("u")),
                        {
                            abs(_dec(v))
                            for v in (m.group("x"), m.group("pct"), m.group("u"), m.group("upct"))
                            if v
                        }
                        | ({_dec(m.group("conf"))} if m.group("conf") else set()),
                    )
                )
            except InvalidOperation:
                continue
    why: list = []
    if not bands:
        for words, _inside in said[:1]:
            why.append(
                f"{' '.join(words.split())!r}: no cited fact gives the band (an estimate ± its "
                "uncertainty) to place it in"
            )
        return why
    own = set().union(*(b[2] for b in bands))
    figs = []
    for m in _BAND_FIG.finditer(_other_dates(text)):
        if m.group("pc"):
            continue  # a share ("a 5% rise") is not the energy the band is in
        try:
            v = _dec(m.group("v"))
        except InvalidOperation:
            continue
        if abs(v) in own or (len(m.group("v")) == 4 and 1900 <= v <= 2100):
            continue
        figs.append(-v if (m.group("s") or "") in "-−" and m.group("s") else v)
    if re.search(r"\bzero\b", text, re.I):
        figs.append(Decimal(0))
    for words, inside in said:
        for x, u, _own in bands:
            if figs:
                ok = all((abs(f - x) <= u) == inside for f in figs)
            else:
                ok = (abs(x) <= u) == inside
            if not ok:
                why.append(
                    f"{' '.join(words.split())!r}: the cited band ({x} ± {u}) places it "
                    f"{'outside' if inside else 'inside'}"
                )
                break
    return why


#: (0112-cite15) a finding fact's thresholds: "thresholds: warn gap floor 1 °F
#: (warn_gap_floor_f), warn threshold 40% (warn_pct_threshold)"
_FACT_THRESHOLD = re.compile(
    r"(?P<label>[a-z][a-z ]*?) (?P<v>-?\d+(?:\.\d+)?)\s?(?P<u>%|°f|°c|kw|gpm|psi|cfm|inwc|h|min)?"
    r" \((?P<k>[a-z0-9_]+)\)"
)
#: a sentence's figure said with the words of a threshold ("the 40% warn threshold", "the fault
#: threshold is 40%"): the figure, then the words around it in its clause
_SAID_FIG = re.compile(
    r"(?<![\w.\-@])(?P<v>-?\d+(?:\.\d+)?)\s?(?P<u>%|°\s?[fc]\b|kw\b|gpm\b|psi\b|cfm\b|"
    r"inwc\b|h\b|hours?\b|min\b)?",
    re.I,
)
_THRESHOLD_KIND = frozenset(("threshold", "thresholds", "floor", "limit", "level", "trigger"))
#: the words that tell one threshold of a rule from another
_THRESHOLD_TELL = frozenset(("warn", "warning", "fault", "high", "low", "gap", "run"))


def _threshold_problems(vis: str, facts: list) -> list:
    """(0112-cite15) A figure said as one of a rule's thresholds ("the fault threshold is 40%",
    "the 40% warn threshold") against a finding fact that lists its thresholds ("warn threshold
    40% (warn_pct_threshold), warn gap floor 1 °F"): the threshold with that figure must carry
    the words that tell it (warn or fault, high or low, gap), and a threshold the sentence names
    in full must have that figure."""
    entries = []
    for fc in facts:
        said = fc.said.split("thresholds: ", 1)
        if len(said) < 2:
            continue
        for m in _FACT_THRESHOLD.finditer(said[1].split("; ", 1)[0]):
            unit = (m.group("u") or "").replace("hours", "h")
            words = m.group("label").split()
            entries.append((frozenset(words), Decimal(m.group("v")), unit, " ".join(words)))
    if not entries:
        return []
    text = _CITES.sub(" ", vis)
    why: list = []
    for clause in re.split(r"[;:.!?,()\[\]—–]", text):
        low = clause.lower()
        for m in _SAID_FIG.finditer(low):
            before = re.findall(r"[a-z']+", low[: m.start()])[-5:]
            after = re.findall(r"[a-z']+", low[m.end() :])[:3]
            near = {w.split("'")[0] for w in before + after}
            if not near & _THRESHOLD_KIND:
                continue
            v = Decimal(m.group("v"))
            unit = re.sub(r"[\s°]", "", (m.group("u") or "").lower())
            unit = {"f": "°f", "c": "°c", "hour": "h", "hours": "h"}.get(unit, unit)
            same = [e for e in entries if e[1] == v and (not unit or e[2] == unit)]
            tell = {"warn" if w == "warning" else w for w in near & _THRESHOLD_TELL}
            if same and not any(tell <= e[0] for e in same):
                why.append(
                    f"{m.group(0).strip()!r}: a cited fact gives it as the {same[0][3]}, not a "
                    f"{' '.join(sorted(tell))} one"
                )
                continue
            named = [e for e in entries if e[0] <= near and (e[1] != v or (unit and e[2] != unit))]
            if named and not same:
                continue  # a figure no cited fact gives: the number rules say so
            if named and not any(e[0] <= near for e in same):
                e = named[0]
                why.append(f"{m.group(0).strip()!r}: a cited fact gives the {e[3]} as {e[1]}{e[2]}")
    return why


#: (0112-cite15) a sign said in a word of a figure the facts give: "the saving is negative", "a
#: positive bias"
_SIGN_NOUNS = {
    "saving": "avoided energy",
    "savings": "avoided energy",
    "avoided energy": "avoided energy",
    "bias": "bias",
    "offset": "bias",
    "drift": "drift",
    "slope": "slope",
    "trend": "slope",
}
_SIGN_NOUN = r"(?:savings?|avoided\s+energy|bias|offset|drift|slope|trend)"
_SIGN_AT = re.compile(
    rf"\b(?P<pre>positive|negative)\s+(?:\w+\s+)?(?P<n1>{_SIGN_NOUN})\b|"
    rf"\b(?P<n2>{_SIGN_NOUN})\b(?:\s+\w+){{0,4}}?\s+"
    r"(?:is|was|are|were|comes?\s+out|came\s+out|reads?|stays?|remains?)\s+(?:\w+\s+)?"
    r"(?P<post>positive|negative)\b",
    re.I,
)


def _sign_problems(vis: str, facts: list) -> list:
    """(0112-cite15) "The saving is negative", "a positive bias", "the slope is negative": a
    sign said in a word of a figure a cited fact gives with its sign ("avoided energy 10,399",
    "bias +3.0", "slope +0.00 F/F") must be that figure's sign (a figure of zero has neither);
    under "if" or "when" it is no claim."""
    text = _CITES.sub(" ", vis)
    why: list = []
    for m in _SIGN_AT.finditer(text):
        before = re.findall(r"[a-z']+", text[: m.start()].lower())[-6:]
        if set(before) & {"if", "when", "whenever", "unless", "means", "mean"}:
            continue
        noun = " ".join((m.group("n1") or m.group("n2")).lower().split())
        key = _SIGN_NOUNS.get(noun, noun)
        want = (m.group("pre") or m.group("post")).lower()
        signs = set()
        rx = rf"\b{re.escape(key)}\s+(?:of\s+)?([-+−]?)(\d[\d,]*(?:\.\d+)?)"
        for fc in facts:
            for f in re.finditer(rx, fc.said):
                v = _dec(f.group(2))
                signs.add(("negative" if f.group(1) in ("-", "−") else "positive") if v else "zero")
        if signs and want not in signs:
            why.append(f"{' '.join(m.group(0).split())!r}: the cited facts give it the other sign")
    return why


#: (0112-cite15) where a counted set of findings is said to be: "both faults are on AHU-1",
#: "all the warns are at AHU-2 and AHU-3", "the only fault is on AHU-1"
_SET_AT = re.compile(
    r"\b(?P<q>both|all(?:\s+of)?(?:\s+the)?|every|each(?:\s+of\s+the)?|the\s+only|the|its|"
    r"their)\s+(?:(?P<n>\d+|two|three|four|five|six|seven|eight|nine|ten)\s+)?"
    r"(?P<v>faults?|warns?|warnings?|findings?)\s+(?:\w+\s+){0,2}?(?:are|were|is|was|sits?|lies?|"
    r"falls?|occurs?|occurred)\s+(?:all\s+|both\s+|only\s+)?(?:on|at|in|for|from)\s+"
    r"(?P<names>[^.;:()\[\]]+)",
    re.I,
)
_SET_N = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8}
_SET_N.update({"nine": 9, "ten": 10, "both": 2, "the only": 1})


def _located_problems(vis: str, facts: list) -> list:
    """(0112-cite15) A set of findings said to be on some units ("both faults are on AHU-1",
    "all the warns are on AHU-2 and AHU-3", "the only fault is on AHU-1"): every cited finding
    of that verdict must be on one of the named units, and the cited findings must be as many
    as the set says ("both": two)."""
    text = _CITES.sub(" ", vis)
    why: list = []
    for m in _SET_AT.finditer(text):
        verb = m.group("v").lower()
        verdicts = (
            {"fault"}
            if verb.startswith("fault")
            else ({"warn"} if verb.startswith("warn") else {"fault", "warn"})
        )
        q = " ".join(m.group("q").lower().split())
        many = m.group("n") or q
        n = int(many) if str(many).isdigit() else _SET_N.get(str(many).lower())
        if q in ("the", "its", "their") and n is None and not verb.endswith("s"):
            continue  # "the fault is on AHU-1": one finding, read as any other
        found = [
            fc
            for fc in facts
            if fc.kind == "finding" and fc.own & {_VALUE_VERDICT.get(v, v) for v in verdicts}
        ]
        if not found:
            continue
        names = re.split(r"\s*(?:,|\band\b|\bor\b|&)\s*", m.group("names").strip())
        names = [x.strip().strip('"').lower() for x in names if x.strip()]
        names = [x.split()[0] for x in names if x]
        units = {str(fc.item.get("equip") or "").lower() for fc in found}
        off = sorted(u for u in units if u and not any(u == x or u in x for x in names))
        if off:
            why.append(f"{' '.join(m.group(0).split())!r}: a cited fact gives one on {off[0]!r}")
        elif n is not None and len(found) < n:
            why.append(
                f"{' '.join(m.group(0).split())!r}: the cited facts place {len(found)} of them"
            )
    return why


#: (0112-cite15) what CAMBER itself does, said of one of its parts: "the report view, which
#: judges points in their operating state", "the tool defaulted to the forecast method", "the
#: rule recommends declaring full-load power", "the airflow came from the trended airflow"
_METHOD_SUBJECT = (
    r"(?:camber|(?:the|its|this|that|each|every|camber['’]s)\s+(?:[a-z0-9&_'’-]+\s+){0,2}?"
    r"(?:view|tool|server|rule|rules|check|checker|analysis|model|"
    r"method|capability|detector|config|configuration|run\s+config|kernel|scoring|score|report|"
    r"engine|runner|algorithm|logic|test|screen))"
)
_METHOD_VERB = (
    r"(?:judges|judged|scores|scored|compares|compared|uses|used|looks\s+at|looked\s+at|"
    r"looks\s+for|considers|considered|treats|treated|excludes|excluded|ignores|ignored|"
    r"measures|measured|models|modell?ed|weights|weighted|accounts\s+for|accounted\s+for|"
    r"adjusts|adjusted|filters|filtered|normali[sz]es|normali[sz]ed|evaluates|evaluated|"
    r"assesses|assessed|applies|applied|gates|gated|masks|masked|supplies|supplied|computes|"
    r"computed|calculates|calculated|derives|derived|estimates|estimated|assumes|assumed|"
    r"recommends|recommended|defaults\s+to|defaulted\s+to|relies\s+on|relied\s+on|draws\s+on|"
    r"is\s+based\s+on|was\s+based\s+on|bases\s+(?:it|them)\s+on|takes|took|"
    # the base forms, after "can", "does", "will" ("the config can supply the airflow")
    r"judge|score|compare|use|look\s+at|look\s+for|consider|treat|exclude|ignore|measure|"
    r"model|weight|account\s+for|adjust|filter|normali[sz]e|evaluate|assess|apply|gate|mask|"
    r"supply|compute|calculate|derive|estimate|assume|recommend|default\s+to|rely\s+on|"
    r"draw\s+on|take)"
)
_METHOD_RX = re.compile(
    rf"\b(?P<subj>{_METHOD_SUBJECT})\b(?:\s*,?\s*(?:which|that)\b)?\s*(?:\w+ly\s+)?"
    r"(?:(?:only|also|always|then|first|instead|can|could|will|would|does|did|should|must|is|"
    r"was|are|were|gets|got)\s+)?(?:(?:only|also|always|then|first)\s+)?"
    rf"(?P<verb>{_METHOD_VERB})\b(?P<obj>[^.;:,()\[\]!?—–]*)",
    re.I,
)
#: provenance said of anything: "the airflow came from the trended supply airflow"
_SOURCE_RX = re.compile(
    r"\b(?P<verb>(?:came|comes|come|was\s+taken|is\s+taken|were\s+taken|was\s+derived|is\s+"
    r"derived|were\s+derived|was\s+computed|is\s+computed|was\s+estimated|is\s+estimated)\s+"
    r"from)\b(?P<obj>[^.;:,()\[\]!?—–]*)",
    re.I,
)
_METHOD_END = re.compile(
    r"\b(?:because|since|so|but|although|though|whereas|until|"
    r"and\s+(?:gave|gives|give|found|finds|flagged|flags|returned|returns|reported|reports|"
    r"shows|showed|is|was|are|were))\b",
    re.I,
)
#: words of a method's object that say nothing of what it is
_METHOD_GENERIC = _NEEDS_GENERIC_STEMS | frozenset(
    _stem(w)
    for w in (
        "way ways how what whether like same other just whole entire any every each "
        "own either neither based such than very much more most less least first last "
        "instead rather there here then once again too thing things kind sort part parts "
        "unit units equipment item items result results figure figures number numbers "
        "time times period window run against toward towards across within between through "
        "along among upon onto up down off per via into onto itself themselves missing "
        "observed recorded actual allowance allowances "
        "when whenever "
        "while if unless where whether".split()
    )
)
#: words of a method's object that are its verbs ("checks for", "looks at"): not what it reads
_METHOD_VERBS = frozenset(
    _stem(w)
    for w in (
        "check checks checked look looks looked flag flags flagged judge judges judged read "
        "reads compare compares compared use uses used".split()
    )
)


#: words a fact and a sentence spell two ways
_METHOD_SAME = {
    "outside": "outdoor",
    "configuration": "config",
    "configured": "config",
    "level": "threshold",  # (0112-cite16) "the warn level comes from warn_pct"
    "levels": "thresholds",
}


def _method_words(text: str) -> str:
    """``text`` lower case, with the words of :data:`_METHOD_SAME` written one way."""
    return re.sub(r"[a-z]+", lambda m: _METHOD_SAME.get(m.group(0), m.group(0)), str(text).lower())


def _abbrev_closure(words: set) -> set:
    """``words`` with each abbreviation whose words are all there, and each abbreviation's
    words, until nothing more is added ("supply_air_temp": temp, temperatur, sat)."""
    out = set(words)
    while True:
        more = {a for a, spelled in _NEEDS_ABBREV.items() if set(spelled) <= out}
        more |= {w for a, spelled in _NEEDS_ABBREV.items() if a in out for w in spelled}
        if more <= out:
            return out
        out |= more


#: (0112-cite15) a time zone said of the data: "timestamps are on the site wall clock", "in UTC"
_ZONE_SAID = re.compile(
    r"\b(?:wall[\s-]+clock|local\s+(?:standard\s+)?time|utc|gmt|time[\s-]*zones?|"
    r"daylight[\s-]+saving|dst)\b",
    re.I,
)
_ZONE_FACT = re.compile(r"\b(?:clock|utc|gmt|time[\s-]*zones?|timezone|dst|daylight|local time)\b")


def _zone_problems(vis: str, facts: list) -> list:
    """(0112-cite15) A time zone or clock said of the data ("Timestamps are on the site wall
    clock", "the trends are in UTC") needs a cited fact that names one."""
    m = _ZONE_SAID.search(_CITES.sub(" ", vis))
    if m is None or any(_ZONE_FACT.search(str(getattr(fc, "hay", ""))) for fc in facts):
        return []
    return [f"{m.group(0)!r}: no cited fact gives the data's time zone or clock"]


#: (0112-cite15) a fact's negation said of a counted part: "5 saving(s) rest on a baseline that
#: does not meet G14 acceptance: ..., not a verified saving"
_PART_COUNT = re.compile(r"\b(?P<n>\d+) (?P<noun>[a-z]+)\(s\)")
_NONE_SAID = (
    r"\b(?:no|none\s+of\s+the|not\s+a\s+single|not\s+one|not\s+any|never\s+a)\s+(?:[\w-]+\s+)?"
)


def _part_negation_problems(vis: str, facts: list) -> list:
    """(0112-cite15) "The M&V results give no verified saving for the site" against "5 saving(s)
    ... not a verified saving": a cited fact that denies something of a counted part of its
    things ("5 saving(s)") supports no denial of all of them; the sentence must give the count or
    say which ("these", "those", "the 5")."""
    text = _CITES.sub(" ", vis)
    if re.search(r"\d|\b(?:these|those|such|them|they)\b", text, re.I):
        return []
    why: list = []
    for fc in facts:
        for m in _PART_COUNT.finditer(fc.said):
            noun = m.group("noun")
            denied = re.search(rf"\b(?:not|no)\s+(?:an?\s+)?(?:[\w-]+\s+)?{noun}", fc.said)
            if denied is None:
                continue
            said = re.search(_NONE_SAID + rf"{noun}s?\b", text, re.I)
            if said is not None:
                why.append(
                    f"{' '.join(said.group(0).split())!r}: a cited fact says it of "
                    f"{m.group('n')} {noun}(s), not of every one"
                )
                return why
    return why


def _method_rx(rules) -> re.Pattern | None:
    """(0112-cite16) :data:`_METHOD_RX` with a rule's own id as its subject ("supply_air_control
    gated on trended occupancy"), for the rule ids ``rules``."""
    named = sorted((r for r in rules if "_" in r), key=lambda r: (-len(r), r))
    if not named:
        return None
    return _rule_method_rx("|".join(map(re.escape, named)))


@functools.lru_cache(maxsize=64)
def _rule_method_rx(alt: str) -> re.Pattern:
    return re.compile(
        _METHOD_RX.pattern.replace(
            f"(?P<subj>{_METHOD_SUBJECT})",
            rf"(?P<subj>(?<![\w-])(?:{alt})(?![\w-])(?:\s+(?:on|for|at)\s+[\"“]?[\w-]+[\"”]?)?)",
            1,
        ),
        re.I,
    )


def _method_problems(vis: str, facts: list, vocab=None) -> list:
    """(0112-cite15) What CAMBER itself does, said of one of its parts (a view, a rule, a check,
    the tool, the model, the config: "the report view, which judges points in their operating
    state", "the tool defaulted to the forecast method", "the rule recommends declaring
    full-load power"), or where a figure came from ("the airflow came from the trended supply
    airflow"): every word of what it does or uses must be a word of a cited fact (its text and
    fields; a role id's parts and an abbreviation's words count). A negation of it is read the
    same way."""
    text = _CITES.sub(" ", vis)
    hits = [(m.group("verb"), m.group("obj")) for m in _METHOD_RX.finditer(text)]
    hits += [(m.group("verb"), m.group("obj")) for m in _SOURCE_RX.finditer(text)]
    rx = _method_rx(getattr(vocab, "rules", ()) or ())
    if rx is not None:  # (0112-cite16) "supply_air_control gated on trended occupancy"
        hits += [(m.group("verb"), m.group("obj")) for m in rx.finditer(text)]
    if not hits:
        return []
    have: set = set()
    for fc in facts:
        have |= _input_words(_method_words(fc.hay))
    have = _abbrev_closure(have)
    why: list = []
    for verb, obj in hits:
        end = _METHOD_END.search(obj)
        thing = obj[: end.start()] if end else obj
        thing = _method_words(thing)
        words = [w for w in re.findall(r"[a-z][a-z0-9]*", thing.lower().replace("_", " "))]
        said = _abbrev_closure(_input_words(" ".join(words))) - _METHOD_GENERIC - _METHOD_VERBS
        said -= {x for x in said if x in _NEEDS_ABBREV and set(_NEEDS_ABBREV[x]) <= have}
        said -= {
            w for x, spelled in _NEEDS_ABBREV.items() if x in have and x in said for w in spelled
        }
        missing = sorted(x for x in said if not x.isdigit() and x not in have and len(x) > 1)
        if missing:
            phrase = " ".join(f"{verb} {thing}".split())
            why.append(f"{phrase!r}: no cited fact says so ({missing[0]!r})")
    return why


#: (0112-cite16) a reason joined to what it explains in one sentence. ``fwd``: the cause before
#: it, the effect after ("only 4 days, so drift was not evaluated", ", which is why", ", as a
#: result", ", therefore"); ``back``: the effect before it, the cause after ("not evaluated
#: because the overlap is short", ", since only 4 days overlap", ", as the overlap is short")
_CAUSE_FWD = re.compile(
    r"(?:[,;—–]|\band)\s*(?:so|thus|hence|therefore|consequently)\b(?!\s*(?:far|much|many|long|"
    r"that|on|called|as|to|too|few|little|well|high|low|large|small)\b)|[,;—–]\s*(?:(?:which|"
    r"that|this)\s+is\s+why|as\s+a\s+(?:result|consequence))\b",
    re.I,
)
_CAUSE_BACK = re.compile(
    r"\bbecause\b(?!\s+of\b)|[,;—–]\s*since\b(?!\s*(?:\d|then|before|(?:jan|feb|mar|apr|may|"
    r"jun|jul|aug|sep|oct|nov|dec)[a-z]*\b))|[,;—–]\s*as\b(?=\s+(?:the|its|it|there|only|no|this|"
    r"these|those|they|their)\s+(?!\w+\s+(?:does|do|did|is|was)\b))",
    re.I,
)
#: a reason given only as a possibility, or denied: not read here
_CAUSE_HEDGE = re.compile(
    r"\b(?:may|might|could|possibly|perhaps|likely|probably|maybe|if|whether|unless|not|n't|"
    r"suggests?|appears?|seems?)\s*$",
    re.I,
)
#: a fact's reason markers: its "because", "so", "since", "due to", "caused by", "explained
#: by" and a colon between a statement and what explains it (either way round)
_FACT_CAUSE = re.compile(
    r"\b(?P<back>because|since|due\s+to|caused\s+by|explained\s+by|as\s+(?=the|its|it|there|only|"
    r"no))\b|\b(?P<fwd>so|thus|hence|therefore|which\s+is\s+why|as\s+a\s+result)\b(?!\s*(?:far|"
    r"much|many|long|that|on|called|to)\b)|(?P<colon>:|\s--|\s—|\s–)(?=\s)",
    re.I,
)
#: words of a reason that say nothing of what it is
_CAUSE_GENERIC = _METHOD_GENERIC | frozenset(
    _stem(w)
    for w in (
        "was were is are be been being not no never only just so because since as which why "
        "result consequence therefore thus hence over has have had do does did can will would "
        "there here they them it its this that these those then than".split()
    )
)
#: what a reason may be given for here: a result, a verdict or a decline of CAMBER's ("drift
#: was not evaluated", "is a warn", "was skipped", "is conditional", "uncosted"), not a plain
#: reading of the data ("100% coverage, so the data is gap-free")
_CAUSE_OUTCOME = frozenset(
    _stem(w)
    for w in (
        "evaluated judged assessed measured computed calculated estimated flagged declined "
        "skipped warn warns warning fault faults conditional suspect untrusted explained "
        "excluded passes passed fails failed compared scored masked gated uncosted costed "
        "verified".split()
    )
) | {"#unjudged"}
#: words for a check that was not judged, read as one outcome ("declined" is "not judged")
_NOT_JUDGED_STEMS = frozenset(
    _stem(w) for w in "declined skipped judged evaluated assessed unjudged".split()
)
_UNJUDGED_SAID = frozenset(_stem(w) for w in "declined skipped unjudged".split())
#: advice, whose reason is the writer's: "so check its sensor", "should be confirmed because"
_CAUSE_ADVICE = re.compile(
    r"\b(?:should|must|ought|need\s+to|needs\s+to|worth|recommend\w*|consider|check|confirm|"
    r"verify|investigate|inspect|review|fix|repair|replace|calibrate|treat|start|begin|look)\b",
    re.I,
)
#: (0112-cite16b) a reason's words a sentence and a fact say two ways: "depends on" for "rests
#: on" (a bias is not "disagrees": the fact's "warn (... bias +3.0)" is its comparison's verdict)
_CAUSE_SAME = {
    _stem(a): _stem(b)
    for a, b in (
        ("depends", "rest"),
        ("relies", "rest"),
        ("based", "rest"),
        ("ok", "pass"),  # (0112-cite17) "the ok result" of "a pass measured with that input"
    )
}
_CAUSE_FIG = re.compile(r"(?<![\w.\-])\d+(?:,\d{3})*(?:\.\d+)?")
#: (0112-cite17) a fact's outcome said of a subject whose own words give the cause: "a pass
#: measured with that input is conditional as well", "a finding that rests on it is conditional"
_FACT_SUBJECT_CAUSE = re.compile(
    r"\b(?:a|an|the|each|every|any)\s+(?P<c>\w+\s+(?:\w+ed|(?:that|which)\s+\w+)\s+"
    r"(?:with|on|from|by|in|against)\b[^;:,()]*?)\s+(?:is|are|was|were)\s+(?:also\s+|then\s+)?"
    r"(?P<e>\w+)",
    re.I,
)
#: (0112-cite17) how long or how much a comparison covered: not why its verdict is what it is
#: (a short overlap is why drift went unmeasured, not why the point is suspect)
_CAUSE_EXTENT = frozenset(
    _stem(w) for w in "day days hour hours sample samples overlap span spans window week".split()
)


def _cause_side(text: str, ids: bool = False) -> tuple:
    """(content stems, figures) of one side of a reason; ``ids``: an id's parts are its words
    (a fact's "(missing heat_valve, cool_valve)" names what is missing by id)."""
    figs = {Decimal(m.group(0).replace(",", "")).normalize() for m in _CAUSE_FIG.finditer(text)}
    # a name with a figure in it ("AHU-1"), an id ("supply_air_temp") or a quoted name says
    # whom, not what the reason is
    bare = re.sub(r'"[^"]*"|“[^”]*”', " ", text)
    bare = re.sub(r"[\w\-]*\d[\w\-.]*" if ids else r"[\w\-]*(?:\d|_)[\w\-.]*", " ", bare)
    # the words as written (no abbreviation's words: "rate" is no return-air temperature)
    raw = re.findall(r"[a-z0-9]+", _method_words(bare).replace("_", " "))
    words = {_stem(w) for w in raw} - _CAUSE_GENERIC
    words |= {_CAUSE_SAME[w] for w in words if w in _CAUSE_SAME}  # (0112-cite16b) "depends on"
    if words & _NOT_JUDGED_STEMS and (
        words & _UNJUDGED_SAID or re.search(r"\b(?:not|n['’]t|never|no|could\s+not)\b", text, re.I)
    ):
        words |= {"#unjudged"}  # declined, skipped, not evaluated: one outcome
    return {w for w in words if len(w) > 1}, figs


#: (0112-cite16b) a verdict given with its evidence, in any form a fact uses: "(suspect;
#: clipped, outliers)", "condenser_water_reset (warn): <evidence>", "conditional on <the cause>"
_FACT_VERDICT_WITH = (
    re.compile(
        r"\((?P<v>suspect|untrusted|trusted|warn|fault|ok|info)\s*[;,:]\s*"
        r"(?P<why>[^()]*(?:\([^()]*\)[^()]*)*)\)",
        re.I,
    ),
    re.compile(r"\((?P<v>warn|fault|ok|info|suspect)\):(?P<why>.*)", re.I | re.S),
    re.compile(r"(?P<v>conditional)\s+on\s+(?P<why>[^;]*)", re.I),
)


def _fact_reasons(said: str) -> list:
    """(0112-cite16) The reasons a fact's text states, as ``(effect, cause)`` sides (each
    :func:`_cause_side`), read within one ``;``-part of it: what comes before a "because" and
    after it, before a "so" and after it, and both ways round a colon or a dash (the clause
    before it, the rest of the part after it). (0112-cite16b) And a verdict given with its
    evidence (:data:`_FACT_VERDICT_WITH`): the verdict is the effect, the evidence (the rest of
    the fact, for a result's "(warn): ...") its cause."""
    out: list = []
    parts = re.split(r";\s", said)
    for rx in _FACT_VERDICT_WITH:
        for m in rx.finditer(said):
            out.append((_cause_side(m.group("v")), _cause_side(m.group("why"))))
    if _DECLINE_FACT.search(said):
        # (0112-cite16c) a check not judged and what it lacks, "(missing heat_valve, cool_valve)":
        # the inputs it misses are why it was not judged
        for m in re.finditer(r"\((missing\s[^)]*)\)", said):
            out.append((_cause_side("not judged"), _cause_side(m.group(1), ids=True)))
    for i, part in enumerate(parts):
        for m in _FACT_CAUSE.finditer(part):
            before, after = part[: m.start()], part[m.end() :]
            if m.group("colon"):
                # the clause before a colon or dash (not a list's other items), and what follows
                # it to the next one ("does not meet G14 acceptance: for information only, not a
                # verified saving")
                before = re.split(r"[:,]|\s--|\s—|\s–", before)[-1]
                after = re.split(r":|\s--|\s—|\s–", after)[0]
                a, b = _cause_side(before), _cause_side(after)
                out += [(a, b), (b, a)]
            elif m.group("back"):
                out.append((_cause_side(before), _cause_side(after)))
            else:
                if not before.strip() and i:  # "...; so the finding is explained by ...": the
                    before = "; ".join(parts[:i])  # cause is what the fact says before it
                out.append((_cause_side(after), _cause_side(before)))
        for m in _FACT_SUBJECT_CAUSE.finditer(part):
            effect = _cause_side(m.group("e"))
            if effect[0] & _CAUSE_OUTCOME:
                out.append((effect, _cause_side(m.group("c"))))
    # (0112-cite17) one step through an outcome: "disagrees (warn): the point is suspect" and
    # "(warn): ... bias +3.0 ... reads high" give "reads high, so it is suspect"; the chained
    # cause is words only, without how long or how much the evidence covered
    chained: list = [
        (e1, (c2[0] - _CAUSE_EXTENT, set()))
        for e1, c1 in out
        for e2, c2 in out
        if e2 is not e1 and c1[0] & e2[0] & _CAUSE_OUTCOME and not e1[0] & e2[0] & _CAUSE_OUTCOME
    ]
    return out + chained


def _cause_problems(vis: str, facts: list) -> list:
    """(0112-cite16) A reason the sentence gives for something ("The comparison covers only 4
    days, so drift was not evaluated", "not evaluated because the overlap is short", ", which is
    why ...", ", as a result ...") needs a cited fact that states that link: one of its reasons
    (:func:`_fact_reasons`) whose effect shares an outcome word with the sentence's and whose
    cause shares a word or a figure with the sentence's cause. Two true halves joined by "so"
    are not a reason the output gives. Read where the effect is a result, verdict or decline of
    CAMBER's (:data:`_CAUSE_OUTCOME`), not advice; a hedged ("may be because") or denied reason
    is not read here, nor one opening the sentence ("So, ..."), whose cause is elsewhere."""
    text = " ".join(_CITES.sub(" ", vis).split())
    found = []
    for m in _CAUSE_FWD.finditer(text):
        found.append((text[m.end() :], text[: m.start()], m.group(0)))
    for m in _CAUSE_BACK.finditer(text):
        if m.start() == 0 or _CAUSE_HEDGE.search(text[: m.start()]):
            continue
        found.append((text[: m.start()], text[m.end() :], m.group(0)))
    lead = re.match(r"\W*(?:because|since)\b(?!\s+of\b)(?P<c>[^,]+),(?P<e>.+)", text, re.I)
    if lead:
        found.append((lead.group("e"), lead.group("c"), "because"))
    if not found:
        return []
    reasons = [r for fc in facts for r in _fact_reasons(str(getattr(fc, "said", "") or ""))]
    why: list = []
    for effect, cause, said in found:
        if _CAUSE_ADVICE.search(effect):
            continue
        (ew, _ef), (cw, cf) = _cause_side(effect), _cause_side(cause)
        if not ew & _CAUSE_OUTCOME or not (cw or cf):
            continue

        def given(words, figs, ew=ew):
            return any(
                ew & fe[0] & _CAUSE_OUTCOME and (words & fc_[0] or figs & fc_[1])
                for fe, fc_ in reasons
            )

        if not given(cw, cf):
            why.append(
                f"{' '.join(said.split()).strip(',;—– ')!r}: no cited fact gives this reason for "
                "it (each half may be stated, the link between them is not)"
            )
            break
        # (0112-cite17) two causes joined on one "so" ("5 savings fail G14 acceptance, and 8
        # are in the meter's own units, so these are for information only"): each must be a
        # reason a cited fact gives for that effect, not ride along with the one that is
        joined = [c for c in _CAUSE_JOIN.split(cause) if _cause_side(c)[0]]
        miss = [c for c in joined if not given(*_cause_side(c))] if len(joined) > 1 else []
        if miss:
            why.append(
                f"{' '.join(said.split()).strip(',;—– ')!r}: no cited fact gives "
                f"{' '.join(miss[0].split()).strip(' .,;')!r} as a reason for it (only another of "
                "the causes joined to it is one)"
            )
            break
    return why


#: (0112-cite17) causes joined into one: "A, and B, so C"; "A; B, so C"
_CAUSE_JOIN = re.compile(r",\s*(?:and|plus)\s+|;\s+", re.I)


#: (0112-cite16) a check said not to have been judged: "Tower approach and bypass-leak checks
#: weren't judged", "drift was not evaluated", "X was skipped", "X declined"
_DECLINE_SAID = re.compile(
    r"\b(?:(?:was|were|is|are|has|have|had)(?:n['’]t|\s+not)|not|never)\s+(?:been\s+|yet\s+)?"
    r"(?:judged|evaluated|assessed|run|checked|scored|tested)\b|(?<!\bnot\s)(?<!\bnever\s)"
    r"\b(?:skipped|declined|unjudged|went\s+unjudged|could\s+not\s+(?:be\s+)?(?:judged|"
    r"evaluated))\b",
    re.I,
)
#: a fact that says something was not judged
_DECLINE_FACT = re.compile(
    r"not\s+judged|not\s+evaluated|could\s+not\s+evaluate|declin|skipped|not\s+compared|"
    r"insufficient\s+data|unjudged",
    re.I,
)
#: words of a declined thing's name that say nothing of which check it is
_DECLINE_GENERIC = _CAUSE_GENERIC | frozenset(
    _stem(w)
    for w in (
        "check checks rule rules test tests detector detectors analysis analyses result results "
        "finding findings equipment unit units either neither both any all none some most two "
        "three four five six seven eight nine ten also still here plus well yet several many "
        "few other others such further additional extra remaining".split()
    )
)
#: what limits a not-judged claim to some of the results ("on 4 plants", "for PLANT-2")
_DECLINE_SCOPE = re.compile(
    r"\d|\b(?i:some|most|several|many|few|four|three|two|five|one|except|but|other|others|"
    r"remaining|rest|only|partly|partially|mostly)\b|\b(?i:on|for|at|in)\s+(?i:the\s+|its\s+)?"
    r"(?:[A-Z][\w-]*|\w*_\w*)"
)
_GIVEN_FOR = re.compile(r"given for (\d+) of its (\d+) results")


def _declined_problems(vis: str, facts: list) -> list:
    """(0112-cite16) A check said not to have been judged ("Tower approach and bypass-leak checks
    weren't judged", "drift was not evaluated", "X was skipped"): every word naming what was
    not judged must be a word of a cited fact that says something was not judged (skipped,
    declined, not evaluated; its rule id's parts count), so a run's count of skips names no
    rule; and where that fact declines it on only some of its results ("given for 4 of its 5
    results"), the sentence must say which or how many."""
    text = " ".join(_CITES.sub(" ", vis).split())
    m = _DECLINE_SAID.search(text)
    if (
        m is None
        or re.search(
            r"\b(?:no|none|zero|0|without|nothing)\s+(?:\w+\s+)?$", text[: m.start()], re.I
        )
        or re.match(r"\s*(?:0|no|none|zero|nothing)\b", text[m.end() :], re.I)
        or re.match(r"\s*(?:true|false)\b", text[m.end() :], re.I)
    ):
        # "no declined result", "skipped 0 pairs": a denial or a zero, read by the negations;
        # (0112-cite16b) "declined false": a field and its value, quoted
        return []
    head = re.split(r"[,;:(]|\b(?:but|while|whereas|although|though)\b", text[: m.start()])[-1]
    # (0112-cite16b) what a fact or caveat is said to say is the thing, not the saying: "the
    # rule's caveat says hunting was not evaluated"
    head = re.split(
        r"\b(?:says?|said|states?|stated|notes?|noted|shows?|showed|reports?|reported|explains?|"
        r"confirms?|that)\b",
        head,
    )[-1]
    head = re.sub(r"^\W*(?:\d{1,3}[.)]\s*)?", "", head)
    names = re.sub(r"[\w\-]*\d[\w\-.]*", " ", head)
    said = {
        w
        for w in _input_words(_method_words(names)) - _DECLINE_GENERIC
        if len(w) > 1 and not w.isdigit()
    }
    if not said:
        return []
    cover, have = [], set()
    for fc in facts:
        # what a fact says was not judged: the words of its clauses that say so, and what the
        # fact is about (its unit, point, rule), not every word of it ("bias +3.0, drift not
        # evaluated" says nothing of the bias)
        said_ = str(getattr(fc, "said", "") or "")
        pieces = re.split(r"[,;]\s", said_)
        clauses = []
        for k, c in enumerate(pieces):
            d = _DECLINE_FACT.search(c)
            if d is not None:
                clauses.append(c)
                if ":" in c[d.end() :]:
                    # (0112-cite16b) "so not judged: airflow_tracking (...); unmet_setpoint_hours
                    # (...)": the list after the colon names what was not judged
                    clauses += pieces[k + 1 :]
        if not clauses:
            continue
        # (0112-cite16b) and what the fact is about, said before its first colon ("... against
        # its configured reference ... disagrees (warn)")
        lead = said_.split(": ", 1)[0] if ": " in said_ else ""
        # its subject only, not its verdict ("... reference "x" agrees within the comparison's
        # thresholds (passed)" says nothing not judged of the comparison)
        lead = re.split(r"\s(?:dis)?agrees\b|\s\(|\s(?:was|is|were|are)\s", lead)[0]
        words = _input_words(
            _method_words(" ".join(clauses + [lead] + sorted(getattr(fc, "subjects", ()) or ())))
        )
        words |= _input_words(str(getattr(fc, "rule", "") or ""))
        if said & words:
            cover.append(fc)
            have |= words
    missing = sorted(said - _abbrev_closure(have))
    said_text = " ".join(m.group(0).split())
    if missing:
        return [
            f"{said_text!r}: no cited fact says {missing[0]!r} was not judged (no cited fact "
            "that says something was not judged names it)"
        ]
    if not _DECLINE_SCOPE.search(head + " " + text[m.end() :]):
        for fc in cover:
            g = _GIVEN_FOR.search(str(getattr(fc, "said", "") or ""))
            if g and int(g.group(1)) < int(g.group(2)):
                return [
                    f"{said_text!r}: a cited fact says so of only {g.group(1)} of its "
                    f"{g.group(2)} results: say which or how many"
                ]
    return []


#: (0112-cite16) the verdict levels a rule_params or finding_detail fact lists: "verdict
#: thresholds: warn_pct (warn), fault_pct (fault)"
_FACT_LEVELS = re.compile(r"verdict thresholds: ([^;]*)")
_FACT_LEVEL = re.compile(r"([a-z][a-z0-9]*(?:_[a-z0-9]+)+) \((warn|fault)\)")
_PARAM_ID = r"(?P<p>[a-z][a-z0-9]*(?:_[a-z0-9]+)+)"
#: a parameter said to set a level: "warn_pct is the fault threshold", "the fault threshold is
#: warn_pct", "warn_pct sets the warn level"
_LEVEL_SAID = (
    re.compile(
        _PARAM_ID + r"\s*(?:\([^()]*\)\s*)?,?\s*(?:is|was|sets|gives|as|=|:)\s+(?:the\s+|its\s+|"
        r"a\s+)?(?:rule['’]s\s+)?(?P<lv>warn(?:ing)?|fault)\s+(?:threshold|level|limit|trigger)",
        re.I,
    ),
    re.compile(
        r"(?P<lv>warn(?:ing)?|fault)\s+(?:threshold|level|limit|trigger)\s+(?:is|was|=|:|comes\s+"
        r"from|parameter\s+is)\s+(?:the\s+)?" + _PARAM_ID,
        re.I,
    ),
)


def _level_problems(vis: str, facts: list) -> list:
    """(0112-cite16) A parameter said to set a verdict level ("supply_air_control's fault
    threshold is warn_pct") must be that level's in a cited fact's ``verdict thresholds:`` list
    (rule_params, finding_detail): the warn level said as the fault one is a label swap."""
    levels: dict = {}
    for fc in facts:
        for m in _FACT_LEVELS.finditer(str(getattr(fc, "said", "") or "")):
            for p, lv in _FACT_LEVEL.findall(m.group(1)):
                levels.setdefault(p, set()).add(lv)
    if not levels:
        return []
    text = _CITES.sub(" ", vis)
    for rx in _LEVEL_SAID:
        for m in rx.finditer(text):
            p, lv = m.group("p").lower(), m.group("lv").lower()[:5].replace("warni", "warn")
            if p in levels and lv not in levels[p]:
                return [
                    f"{' '.join(m.group(0).split())!r}: a cited fact gives {p} as the "
                    f"{'/'.join(sorted(levels[p]))} threshold, not the {lv} one"
                ]
    return []


#: (0112-cite17) a trust verdict said of one thing: "The logger itself is rated trusted",
#: "AHU-2's sensor was marked suspect"
_ONE_VERDICT = re.compile(
    r"\b(?:is|was)\s+(?:also\s+|still\s+)?(?:(?:rated|marked|judged|scored|classed|classified|"
    r"flagged|graded|listed)\s+(?:as\s+)?)?(?:a\s+)?(?P<v>trusted|suspect|untrusted)\b(?![\w-])(?!\s+free\b)",
    re.I,
)
_TRUST_VERDICTS = ("trusted", "suspect", "untrusted")
#: what makes a subject a count, not one named thing ("all 4", "both loggers", "none", "a
#: single point")
_MANY = re.compile(
    r"\b(?:all|both|each|every|none|no|neither|nor|most|some|several|many|any|few|not|n't|"
    r"a|an|one|single|only|two|three|four|five|six|seven|eight|nine|ten|\d+)\b",
    re.I,
)


def _one_verdict_problems(vis: str, facts: list) -> list:
    """(0112-cite17) A trust verdict said of one thing ("The logger itself is rated trusted")
    needs a cited fact that gives it of an item, not only as a count of a summary that has
    other verdicts too ("3 trusted, 1 suspect"): such a count names none of them."""
    text = " ".join(_CITES.sub(" ", vis).split())
    for m in _ONE_VERDICT.finditer(text):
        subject = re.split(r"[:;,(]|\b(?:and|but|while|so)\b", text[: m.start()])[-1]
        if not subject.strip() or _MANY.search(subject):
            continue
        v = m.group("v").lower()
        said = [str(getattr(fc, "said", "") or "") for fc in facts]
        given = [x for s in said for x in re.finditer(rf"(\d+\s+)?\b{v}\b", s, re.I)]
        if not given or any(x.group(1) is None for x in given):
            continue  # no cited fact has it (the verdict rules read that), or one gives it of one
        mixed = any(
            int(n) > 0
            for s in said
            if re.search(rf"\d+\s+{v}\b", s, re.I)
            for o in _TRUST_VERDICTS
            if o != v
            for n in re.findall(rf"(\d+)\s+{o}\b", s, re.I)
        )
        if mixed:
            # (0112-cite18) which fact names it: hosts cited the summary where the page's
            # trusted_points fact (T1) or the point's own fact says it
            which = (
                "sensor_trust's trusted_points fact (its T1 fact), which names the trusted points"
                if v == "trusted"
                else f"the fact of the {v} point itself"
            )
            return [
                f"{' '.join(m.group(0).split())!r}: the cited facts give {v!r} only as a count "
                f"among other verdicts, of no named point: cite {which}"
            ]
    return []


#: (0112-cite17) one unit, named by its place in a list: "the third AHU", "the other plant"
_ONE_UNIT = re.compile(
    r"\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|last|other|"
    r"remaining|next|single)\s+(?:AHU|air[\s-]handler|unit|plant|chiller|boiler|zone|VAV|box|"
    r"meter|tower|pump|fan|RTU)\b(?!s)",
    re.I,
)
_RESULT_COUNT = re.compile(r"\b(\d+)\s+(fault|warn|info|ok)s?\b", re.I)
_RUN_FACT = re.compile(r"\bon (\d+) equipment\b.*rule-equipment result\(s\) in all", re.I)


def _unit_counts_problems(vis: str, facts: list) -> list:
    """(0112-cite17) A run's result counts said under one unit ("Check the third AHU: the run
    counted 6 fault, 0 warn, 1 info and 3 ok results", "AHU-3: 6 fault, 3 ok") are over every
    equipment of the run: a cited run fact over more than one equipment does not give them of
    that unit."""
    text = " ".join(_CITES.sub(" ", vis).split())
    lead, colon, rest = text.partition(":")
    if not colon:
        return []
    said = _RESULT_COUNT.findall(rest)
    if len(said) < 2:
        return []
    ids = [w for w in re.findall(r"[\w\-]+", lead) if _UNIT_ID.match(w) or "__" in w]
    one = _ONE_UNIT.search(lead)
    if not one and len(ids) != 1:
        return []
    for fc in facts:
        s = str(getattr(fc, "said", "") or "")
        run = _RUN_FACT.search(s)
        if run and int(run.group(1)) > 1:
            # (0112-cite18) a word of the run's own facility id ("the g36 VAV fleet" of
            # ds-synthetic-g36-vav-fleet) names the run's scope, not one unit of it
            scope = re.search(r"\bequipment of (\S+)", s)
            whole = scope.group(1).lower().rstrip(",;.") if scope else ""
            parts = set(re.split(r"[-_.]+", whole)) | {whole} if whole else set()
            if not one and ids[0].lower() in parts:
                continue
            have = {(n, v.lower()) for n, v in _RESULT_COUNT.findall(s)}
            if {(n, v.lower()) for n, v in said} <= have:
                unit = one.group(0) if one else ids[0]
                return [
                    f"{unit!r}: the counts are the run's, over its {run.group(1)} equipment, "
                    "not that unit's"
                ]
    return []


def _strings(data, out: list, p: _Parsed, key: str = "", depth: int = 0) -> None:
    """The string values of ``data`` into ``out`` (lower case), and the dates of its non-name
    fields into ``p``."""
    if depth > 8:
        return
    if isinstance(data, dict):
        for k, v in data.items():
            if not (depth == 0 and k == "text"):
                _strings(v, out, p, str(k), depth + 1)
    elif isinstance(data, (list, tuple)):
        for v in data:
            _strings(v, out, p, key, depth + 1)
    elif isinstance(data, str):
        out.append(" ".join(data.split()).lower())
        if key not in _NAME_KEYS:
            p.dates.update(_date(m) for m in _DATE.finditer(data))


def _unit_name(unit) -> str:
    """A fact's ``unit`` field as the matcher names units (``°F`` -> ``degF``, ``%``, ``kWh``)."""
    if not isinstance(unit, str) or not unit.strip():
        return ""
    key = unit.strip().lower().replace("°", "").replace(" ", "")
    return _UNITS.get(key) or unit.strip()


def _known_names(context) -> list:
    """The subject names of every fact in ``context``: lower case, longest first."""
    names = set()
    for f in getattr(context, "facts", None) or []:
        data = getattr(f, "data", None)
        vals = [getattr(f, "equip", "")]
        if isinstance(data, dict):
            vals += [data.get(k) for k in _SUBJECT_KEYS]
            subj = data.get("subject")
            if isinstance(subj, dict):  # {"facility_id", "equip", "role", ...}
                vals += [subj.get(k) for k in ("facility_id", "equip", "meter")]
        for v in vals:
            if isinstance(v, str):
                n = " ".join(v.split()).lower()
                if len(n) >= 3 and any(c.isalpha() for c in n) and not n.startswith("<"):
                    names.add(n)
    return sorted(names, key=lambda n: (-len(n), n))


# --------------------------------------------------------------------------- judging


def _bound(q: _Qty, f: _Qty) -> bool:
    """Whether a sentence's figure ``q`` is said of what the fact's figure ``f`` is (#332): the
    words of its clause before it (else after it) must not name only what another figure listed
    with ``f`` is of ("the cooling valve leaked on 86%" against "HW-leak 86% / CHW-leak 0%")."""
    if q.total or not f.sib:
        return True
    if q.sign == "±" and f.sign == "±":
        return True  # (0112-cite15) "avoided energy ± 125": the band of the estimate it follows
    for seg in (q.pre, q.post):
        seg = seg - _GENERIC  # "returned 6 results": a word that says nothing of the thing (#340)
        own, other = seg & f.label, seg & f.sib
        if own or other:
            return bool(own)
    return True


def _same_label(q: _Qty, f: _Qty) -> bool:
    """Whether a sentence's figure ``q`` has the closed-family labels of the fact's figure
    ``f`` (#336): a label of the same family must be the same one ("the hot-water valve leaked
    on 60%" against "HW-leak 0% / CHW-leak 60%"); where the fact tells its figures apart by a
    family, the sentence must say which ("the valve leaked on 60%", "1 point is suspect" against
    "1 untrusted; 1 below the trust floor"). A total ("of the 11") is no label's."""
    if q.total:
        return True
    mine, theirs = dict(q.fam), dict(f.fam)
    for fam in set(mine) | set(theirs):
        a, b = mine.get(fam), theirs.get(fam)
        if a is not None and b is not None and a != b:
            return False
        if (a is None) != (b is None) and fam in f.famon:
            return False
    return True


def _match(q: _Qty, facts: list, claim: bool = False, bound: bool = True, pool=None) -> bool:
    for fc in facts:
        if fc.claimed and not claim:
            continue  # a claim's own figure never supports a measured statement
        for f in fc.claims.qty:
            if f.value != q.value or (f.role != q.role and "setting" not in (f.role, q.role)):
                continue
            if pool is not None and f.quals and q.unit == "%" and q.value == 100:
                if not f.quals <= pool:
                    continue  # (#341) "100% of hours" against "100% of the free-cooling hours"
            if ((q.sign == "-") != (f.sign == "-")) != (q.flip and f.flip):
                continue
            if q.sign == "±" and f.sign != "±":
                continue
            if (q.unit and f.unit != q.unit) or (q.base and not _same_whole(q.base, f.base)):
                continue
            if bound and not (_bound(q, f) and _same_label(q, f)):
                continue
            return True
        # "one ok result" (#338): 1 result, ok; (0112-cite10) not where the fact counts its
        # results by verdict ("2 fault, 4 warn"): "6 warn results" is no "6 ... returned a result"
        if (
            q.unit in _VERDICT_UNITS
            and q.of_noun
            and not any(dict(g.fam).get("verdict") for g in fc.claims.qty)
        ):
            for f in fc.claims.qty:
                if (
                    f.unit == q.of_noun
                    and f.value == q.value
                    and f.role == q.role
                    and dict(f.fam).get("verdict", q.unit) == q.unit
                    and q.unit in fc.claims.verdicts
                ):
                    return True
        if q.year and any(d[0] == int(q.value) for d in fc.claims.dates):
            return True
    return False


#: how a why names a closed family, and its labels (#336)
_FAMILY_NAME = {
    "side": "side (heating or cooling)",
    "trust": "trust class",
    "verdict": "verdict",
    "fc": "fault condition",
}


def _label_name(label: tuple) -> str:
    fam, lab = label
    if fam == "side":
        return {"heat": "heating", "cool": "cooling"}.get(lab, lab)
    if fam == "fc":
        return "FC" + "".join(str("abcdefghij".index(c)) for c in lab[2:-1])
    return lab


def _told_why(q: _Qty, facts: list) -> str:
    """Why a figure a cited fact gives fails on its closed-family label (#336), or ""."""
    cands = [
        f
        for fc in facts
        if not (fc.claimed and not q.claim)
        for f in fc.claims.qty
        if f.value == q.value
        and (q.sign == "-") == (f.sign == "-")
        and not (q.unit and f.unit != q.unit)
        and (f.role == q.role or "setting" in (f.role, q.role))
    ]
    if not cands or any(_same_label(q, f) for f in cands):
        return ""
    mine = dict(q.fam)
    for f in cands:
        theirs = dict(f.fam)
        for fam in sorted(set(mine) | set(theirs)):
            a, b = mine.get(fam), theirs.get(fam)
            if a is not None and (b is None or a != b) and (b is not None or fam in f.famon):
                given = sorted(
                    {_label_name((fam, dict(g.fam)[fam])) for g in cands if fam in dict(g.fam)}
                )
                as_ = f" for {', '.join(map(repr, given))}," if given else ", but"
                said = _label_name((fam, a))
                return f"{q.show()}: a cited fact gives this figure{as_} not as {said!r}"
            if a is None and b is not None and fam in f.famon:
                return (
                    f"{q.show()}: a cited fact gives this figure for {_label_name((fam, b))!r} and "
                    f"others for another {_FAMILY_NAME[fam]}: say which"
                )
    return ""


def _set_counted(noun: str, facts: list) -> bool:
    """Whether a cited fact counts the items a set names ("2 suspect" for "both suspect
    points"): the set is a counted thing then, read as one (#338)."""
    unit = _counted(noun)
    return bool(unit) and any(f.unit == unit for fc in facts for f in fc.claims.qty)


def _number_problems(p: _Parsed, facts: list, every=None) -> list:
    """The figures of ``p`` no fact of ``facts`` states; ``every``: (#342) the facts a count of
    items ("Of the two AHUs, only A ...") is read against, when ``facts`` are one unit's."""
    why = []
    sets = {st.k for st in p.sets if st.k is not None and not _set_counted(st.noun, facts)}
    sets |= {st.total for st in p.sets if st.total is not None}  # "one of the two AHUs" (#340)
    shares = [c for c in p.counts if c.how.startswith("frac")]
    said_by = [(t, fc.claims.words) for fc in facts for t in fc.claims.counts]
    parts = {x[0] for fc in facts for x in fc.parts}
    # (#341) the words a share's qualifiers must be among: "100% of the free-cooling hours"
    pool = frozenset(p.words) | (
        {"%those"} if any(t[1].lower() in ("those", "these") for t in p.toks) else set()
    )
    for q in p.qty:
        if q.of_set and q.value in sets:
            continue  # the set's check reads it
        if q.share:  # "at least half of the 11 points": read with a cited fact's count of them
            if any(c.noun in parts or _same(c, said_by) for c in shares):
                continue
            why.append(
                f"'{'half' if q.value == Decimal('0.5') else 'quarter'}': no cited fact gives a "
                "count of them to read this share by (say it as the fact's count)"
            )
            continue
        noun = _item_noun(p.toks[q.at + 1][1]) if 0 <= q.at < len(p.toks) - 1 else ""
        if noun and not q.unit and not q.of_set and q.role == "result" and not q.year:
            # "One of the two AHUs fails", "the three VAVs": a count of items (#340), as many as
            # the cited facts are about, or a count a cited fact gives of them; not any figure
            # with that number ("three AHUs" is not "+3.0 °F")
            items = len(_items_of(every or facts, _ITEM_NOUNS[noun]))
            units = {_counted(noun), "equipment" if _ITEM_NOUNS[noun] == "equip" else ""} - {""}
            said = re.compile(
                rf"(?<![\d.,]){q.value:f}\s+{re.escape(p.toks[q.at + 1][1].lower())}\b"
            )
            if q.value == items or any(
                any(f.value == q.value and f.unit in units for f in fc.claims.qty)
                or said.search(fc.hay)
                for fc in facts
            ):
                continue
            why.append(f"{q.show()} {noun}: the cited facts are about {items} of them")
            continue
        if _match(q, facts, q.claim, pool=pool):
            continue
        if _match(q, facts, q.claim):
            quals = sorted(
                {w for fc in facts for f in fc.claims.qty if f.value == q.value for w in f.quals}
                - {"%those"}
            )
            what = f" ({', '.join(quals)})" if quals else " (those named before it)"
            why.append(
                f"{q.show()}: a cited fact gives this share of only some of them{what}: say which"
            )
            continue
        if (
            q.unit in ("result", "finding")
            and q.role == "result"
            and p.verdicts & _VERDICT_UNITS
            and any(
                f.value == q.value and f.unit in p.verdicts & _VERDICT_UNITS
                for fc in facts
                for f in fc.claims.qty
            )
        ):
            continue  # (#342) "1 of the 6 rule-equipment results is a fault": its "1 fault"
        if q.unit == "rule" and q.role == "result":
            # "1 rule returned a fault" against "3 rules ... on 1 equipment ...: 1 fault": on
            # one equipment each rule gives one result (#339); on more, a result is not a rule
            counts = [
                fc
                for fc in facts
                if any(
                    f.unit in _VERDICT_UNITS and f.value == q.value and f.unit in p.verdicts
                    for f in fc.claims.qty
                )
            ]
            if any(
                any(f.unit == "equipment" and f.value == 1 for f in fc.claims.qty) for fc in counts
            ):
                continue
            if counts:
                verdict = sorted(
                    f.unit
                    for fc in counts
                    for f in fc.claims.qty
                    if f.unit in _VERDICT_UNITS and f.value == q.value and f.unit in p.verdicts
                )[0]
                why.append(
                    f"{q.show()}: the cited fact counts rule-equipment results, not rules: say "
                    f"it as its count ('{q.value:f} {verdict}')"
                )
                continue
        told = _told_why(q, facts)
        if not q.claim and _match(q, facts, True):
            why.append(
                f"{q.show()}: a cited fact gives this figure only as a claim's own figure: say it "
                f"is the claim's ('the claim states {q.show()}')"
            )
        elif told:
            why.append(told)
        elif _match(q, facts, q.claim, bound=False):
            other = sorted(
                {w for fc in facts for f in fc.claims.qty for w in f.sib & (q.pre | q.post)}
            )
            why.append(
                f"{q.show()}: a cited fact gives this figure for another of the things it lists "
                f"(not {', '.join(map(repr, other))})"
            )
        elif signed := [
            f
            for fc in facts
            for f in fc.claims.qty
            if f.value == q.value
            and f.unit == q.unit
            and ((f.sign == "-") != (q.sign == "-")) != (q.flip and f.flip)
        ]:
            mine = "-" if q.sign == "-" else "+"
            size = q.show().lstrip("-")
            f = signed[0]
            given = f"{'-' if f.sign == '-' else '+'}{size}"
            if f.flip and q.flip:
                why.append(
                    f"{mine}{size}: a cited fact gives {given} as the correction; a bias taken "
                    f"off is that correction with its sign changed"
                )
            elif f.flip:
                why.append(
                    f"{mine}{size}: a cited fact gives this figure with the other sign ({given}), "
                    "as a correction: a correction is the bias with its sign changed; say which "
                    "it is"
                )
            else:
                why.append(
                    f"{mine}{size}: a cited fact gives this figure with the other sign ({given})"
                )
        elif same := [f for fc in facts for f in fc.claims.qty if f.value == q.value]:
            # what differs, said as it is (#340): not a threshold aside where no role differs
            shown = ", ".join(
                sorted({f.show() + (f" of {f.base}" if f.base else "") for f in same})
            )
            if all(f.role != q.role for f in same) and q.role == "result":
                why.append(
                    f"{q.show()}: a cited fact gives this number only as a threshold, target or "
                    f"setpoint ({shown}), not as a result"
                )
            elif all(f.role != q.role for f in same):
                why.append(
                    f"{q.show()}: a cited fact gives this number as a result ({shown}); the "
                    "sentence gives it as a bound (more or less than), threshold, target or "
                    "setpoint"
                )
            elif q.base and all(f.base != q.base for f in same if f.unit == q.unit):
                # (0112-cite16) the difference is what the share is of, which the figure alone
                # does not show ("54.4 %: a cited fact has this number only as 54.4 %")
                wholes = sorted({_base_name(f.base) for f in same if f.unit == q.unit and f.base})
                of = f"as a share of {', '.join(wholes)}" if wholes else "with no whole next to it"
                mine = _base_name(q.base)
                why.append(
                    f"{q.show()} of {mine}: a cited fact gives this figure {of}, not as a share "
                    f"of {mine}"
                )
            else:
                why.append(f"{q.show()}: a cited fact has this number only as {shown}")
        else:
            why.append(f"{q.show()}: no cited fact states this figure")
    for d in sorted(p.dates, key=str):
        if not any(
            _same_day(fd, d) and (d[3] is None or fd[3] == d[3])
            for fc in facts
            for fd in fc.claims.dates
        ):
            why.append(f"{_day_text(d)}: no cited fact carries this date")
    for t in sorted(p.times):
        if not any(t in fc.claims.times or t in {fd[3] for fd in fc.claims.dates} for fc in facts):
            why.append(f"{t[0]:02d}:{t[1]:02d}: no cited fact carries this time")
    return why


def _base_name(base: str) -> str:
    """What a share is of, as a why says it: "h" -> "hours", "sample" -> "samples"; one reached
    through "of those" (0112-cite17): "those hours"."""
    if base.startswith(_THOSE):
        return "those " + _base_name(base.removeprefix(_THOSE))
    return {"h": "hours", "min": "minutes", "s": "seconds"}.get(
        base, base if base.endswith("s") else f"{base}s"
    )


_ZEROS = frozenset({"zero", "share"})
#: words that put a counted thing on the other side of what a fact's zero is about (#336)
_ELSEWHERE = frozenset({"outsid", "beyond"})


def _says_too(n: _Neg, f: _Neg, names=frozenset()) -> bool:
    """Whether a fact's negation (or zero) ``f`` says the sentence's negation ``n``: about the
    same words (the fact's are all in the sentence's clause), negating the same thing."""
    if n.kind == "frame":
        return False
    if "share" in (n.kind, f.kind):
        # the counted thing a fact's zero inherited ("0 untrusted" of "11 points") may be left
        # implicit ("of those, 0 are untrusted"), and what a share is of ("CHW-leak 0%")
        need = f.words - {f.head} - ({f.subject} if f.subject and not n.subject else set())
        if not need <= n.clause:
            return False
        return n.head in f.words
    if n.kind in _ZEROS or f.kind in _ZEROS:
        # a zero is read with its own clause (#332): what the fact's zero is of and its first
        # verb ("0 rule(s) skipped ...") must be in the sentence's, the sentence's first verb in
        # the fact's list item ("0 rules returned a fault" is not "0 rules skipped"), and the
        # sentence must not deny what the fact's counted things are ("None of the 8 hours was
        # flagged" against "none of the 8 flagged hours falls ...")
        req = set(f.mods) | ({f.lead} if f.lead else set())
        if n.there and f.lead:
            # "there were no flagged hours in the window": what the fact's zero says, in the
            # sentence's words after it, stands for its verb (#338)
            place = n.pred - _GENERIC - _NOUN_STEMS
            if place and place <= f.pred | (f.ctx or f.clause):
                req.discard(f.lead)
        if not req and not f.ctx:
            req = set(f.words) - {f.head}
        if not req <= n.clause:
            return False
        if not (n.head == f.head or n.head in f.words or f.head in n.clause):
            return False
        ctx = f.ctx or f.clause or f.words
        if n.lead and n.lead not in _GENERIC | _NOUN_STEMS | f.words | ctx:
            return False
        if n.pred & _ELSEWHERE - (f.words | ctx):
            return False  # "0 of the 8 hours fall outside the window": not "none ... in" (#336)
        return not (n.pred & f.mods)
    own = f.words - ({f.subject} if f.subject and not f.named else set())
    if not own <= n.clause:
        # "not a measured or computed result": either of the words joined by "or" (#341)
        alts = {
            _stem(w)
            for a, b, c in zip(*(f.raw.lower().split()[i:] for i in range(3)))
            if b == "or"
            for w in (a, c)
        }
        alt = bool(alts and alts & n.clause)
        missing = (own - alts if alt else own) - n.clause
        # (0112-cite13) "not one tuned for this site" of "not a config tuned for ...": the
        # pro-form "one" stands for one word of the fact's, and the rest are the sentence's
        pro = n.pro and len(missing) == 1 and bool(own - missing) and n.head in f.words
        if missing and not pro:
            return False
    if names is not None and f.named and f.subject and f.subject.lower() not in names:
        # "measured_fan_heat_f not set" is about that setting, not what the fact is about: the
        # sentence must name it, or say all of its words ("no fan heat was set" is not it, #336)
        parts = {_stem(w) for w in re.split(r"[^a-z]+", f.subject.lower()) if len(w) > 1}
        if not parts or not parts <= n.clause:
            return False
    return n.head in f.words or f.head in n.after


def _items_of(facts: list, kind: str) -> dict:
    """The items of ``kind`` the cited facts are about, each with its facts (#338)."""
    items: dict = {}
    for fc in facts:
        key = fc.item.get(kind, "")
        if key:
            items.setdefault(key, []).append(fc)
    return items


def _about(fc) -> set:
    """What a cited fact is about, by name (#339): its equipment, point, role, meter, facility."""
    return {str(v).lower() for v in fc.item.values() if v}


#: what ends the part of a clause a figure is said in (#339): "at 0.66 on AHU-1 | and 0.68 on
#: AHU-2"
_PART_END = frozenset("and or but while whereas".split())


def _attributed(p: _Parsed, q: _Qty, st) -> set:
    """The names a sentence gives a figure in its own part of the clause, not the set's (#339):
    "at 0.66 on AHU-1 and 0.68 on AHU-2" gives 0.66 to AHU-1, "0.83 vs 0.35 in. w.c. on
    AHU-1" both figures to AHU-1."""
    toks = p.toks
    if not toks or not 0 <= q.at < len(toks):
        return set()

    def edge(x):
        return toks[x][1] in (",", ";", ":", "|", ".", "(", ")") or toks[x][1].lower() in _PART_END

    a = q.at
    while a > 0 and not edge(a - 1) and not _verbish(toks[a - 1][1].lower()):
        a -= 1  # not back past its verb: "A and B are suspect at 0.66" names no figure's
    b = q.at + 1
    while b < len(toks) and not edge(b):
        b += 1
    return {
        p.marks[t[1]].lower()
        for x, t in enumerate(toks[a:b], a)
        if t[1].startswith(_NAME) and t[1] in p.marks and not (st.start <= x <= st.end)
    }


_ATTACH = frozenset("on for at in of".split())
#: verbs that say a saving was made (#340): "shows a saving", "both show savings" (a decrease
#: claimed, so a saving below zero contradicts it); "the saving is for information only" names it
_SHOWS = frozenset(
    "show shows showed shown achieve achieves achieved deliver delivers delivered produce "
    "produces produced yield yields yielded realize realizes realized see sees saw make makes "
    "made has have had gain gains gained".split()
)
#: words that lower energy use (#340), read as a decrease with an energy word after them
_DOWN_WORDS = frozenset("cut cuts cutting lowered lowers lowering trimmed slashed".split())
_ENERGY = frozenset(
    "energy electricity power gas fuel consumption use usage demand load kwh mwh therms steam "
    "water".split()
)
#: (#341) what names a saving's result rather than saying it saved: "has a savings result"
_RESULT_NOUNS = frozenset(
    "result results figure figures fact facts estimate estimates line row entry calculation "
    "calculations number numbers claim claims check value values record records".split()
)
_USE_VERBS = frozenset("used uses use consumed consumes consume needed needs drew draws".split())
_FALL_WORDS = frozenset(
    "declined declines dropped drops fell falls decreased decreases shrank eased lessened".split()
)


def _saving_words(words: list, k: int, n: int):
    """A saving's direction said in other words (#341): "came in under its baseline", "ran below
    its baseline", "beat its baseline" (a decrease), "above its baseline" (an increase), "its
    energy use went down" / "declined", "a savings success", "consumed less"; else None."""
    w = words[k]
    ahead = words[k + 1 : k + 4]
    back = words[max(0, k - 4) : k]
    if w in ("under", "below", "beneath", "above", "over") and any(
        x.startswith("baseline") for x in ahead
    ):
        return "down" if w in ("under", "below", "beneath") else "up"
    if w in ("beat", "beats", "bettered", "outperformed", "undercut") and any(
        x.startswith("baseline") or x in ("prediction", "forecast") for x in ahead
    ):
        return "down"
    if (
        w in ("down", "up")
        and k
        and words[k - 1] in ("went", "go", "goes", "going", "gone", "came", "come", "comes")
    ):
        if any(x in _ENERGY for x in back):
            return "down" if w == "down" else "up"
    if w in _FALL_WORDS and any(x in _ENERGY for x in back):
        return "down"
    if w in ("success", "successful", "win") and any(x.startswith("saving") for x in back):
        return "down"
    if w in ("less", "more") and k and words[k - 1] in _USE_VERBS:
        return "down" if w == "less" else "up"
    return None


#: the verbs a reading's direction follows (#340): "reads high", "is reading low", "biased high"
_READS = frozenset("read reads reading runs ran running biased drifts drifted drifting".split())
#: the parts of an equipment a negation may name (#340): "no valve leak" is AHU-2's, so "AHU-2
#: leaks" states its opposite; "AHU-2's damper leaks" names another part
_COMPONENTS = frozenset(
    _stem(w)
    for w in "valve damper coil fan pump sensor actuator duct pipe seal filter belt".split()
)


def _owners(p: _Parsed, q: _Qty) -> set:
    """The names a sentence attaches a figure to (#340): the name just before it ("VAV-2 81%",
    "A (100%)", "A: 81%", "A at 0.66") or after it ("2.5% on A", "100% for A and B", "0.66 for A
    and B": every name joined there), lower case."""
    toks = p.toks
    a = q.at
    if not toks or not 0 <= a < len(toks):
        return set()
    out: set = set()
    x = a - 1
    if x >= 0 and toks[x][1] in ("+", "-", "±") and toks[x][3] == toks[a][2]:
        x -= 1  # its sign
    if x >= 0 and toks[x][1] in ("(", ":", "=", "|") or (x >= 0 and toks[x][1].lower() == "at"):
        x -= 1
    if x >= 0 and toks[x][1] in p.marks and toks[x][1].startswith(_NAME):
        out.add(p.marks[toks[x][1]].lower())
    if x >= 2 and _word_at(toks, x) == "s" and toks[x - 1][1] in ("'", "’"):
        x -= 2  # "AHU-2's 0.66" (#341)
        if toks[x][1] in p.marks and toks[x][1].startswith(_NAME):
            out.add(p.marks[toks[x][1]].lower())
    if not out:
        # "AHU-1's oa_damper trust is 0.68 (and AHU-2's 0.66)": the possessive name its part of
        # the clause opens with owns its figure (#341)
        z = a - 1
        while (
            z >= 0
            and toks[z][1] not in (",", ";", ":", "|", ".")
            and _word_at(toks, z) not in _PART_END
        ):
            if (
                toks[z][1] in p.marks
                and toks[z][1].startswith(_NAME)
                and z + 2 < len(toks)
                and toks[z + 1][1] in ("'", "’")
                and _word_at(toks, z + 2) == "s"
            ):
                out.add(p.marks[toks[z][1]].lower())
                break
            z -= 1
    y = a + 1
    while y < len(toks) and y <= a + 7:
        t = toks[y]
        w = t[1].lower()
        if t[1] in (",", ";", ")", "|", ".", ":") or w in _PART_END or t[0] == "num":
            break
        if w in _ATTACH and y + 1 < len(toks):
            z = y + 1 + (toks[y + 1][1].lower() == "the")
            if z < len(toks) and toks[z][1] in p.marks and toks[z][1].startswith(_NAME):
                name = p.marks[toks[z][1]].lower()
                out.add(name)
                for st in p.sets:  # "on A, B and C": all of them
                    if st.names and name in st.names and st.start <= z <= st.end:
                        out |= set(st.names)
                break
        y += 1
    return out


def _word_at(toks, x: int) -> str:
    """Token ``x`` in lower case, or "" past either end."""
    return toks[x][1].lower() if 0 <= x < len(toks) else ""


def _attribution_problems(p: _Parsed, facts: list) -> list:
    """A figure the sentence attaches to a name (#340: "2.5% on A and -15.6% on B", "A (1.00) and B
    (0.66)", "VAV-1 100% and VAV-2 81%", "100% of the hours on A, B and C") must be one a cited
    fact about that name gives, not only one another cited fact gives."""
    why: list = []
    if not p.ids:
        return why
    for q in p.qty:
        if q.of_set or q.at < 0 or not _match(q, facts, q.claim):
            continue
        for name in sorted(_owners(p, q)):
            about = [fc for fc in facts if name in _about(fc)]
            if about and not _match(q, about, q.claim):
                why.append(f"{q.show()}: no cited fact about {name!r} gives this figure")
    return why


def _clause_start(p: _Parsed, start: int) -> int:
    """The first token of the clause a set at ``start`` opens, when another clause stands
    before it in its sentence ("Both AHUs warn ...; both also fail ...", "..., and both fail
    ..."), else 0 (#339)."""
    toks = p.toks
    x = start - 1
    while x >= 0:
        tok, w = toks[x][1], toks[x][1].lower()
        if tok == ";":
            return x + 1
        if w in _SET_END or (
            w in ("and", "but", "so", "while") and x >= 1 and toks[x - 1][1] == ","
        ):
            return x + 1
        if toks[x][0] == "word" and not tok.startswith("QQ") and w not in _FUNCTION:
            return 0  # a word of its own clause before it: the set is not what opens it
        x -= 1
    return 0


def _listed(p: _Parsed, st) -> set:
    """The tokens of a set's figures given as a list, one for each item ("suspect at 0.66 and
    0.68", "(0.68 to 0.70)", "15.8% and 33.6% respectively", #339)."""
    toks = p.toks
    ats = sorted({q.at for q in p.qty if st.start <= q.at < st.scope and not q.of_set})
    out: set = set()
    run: list = ats[:1]
    for a, b in zip(ats, ats[1:]):
        between = [t[1].lower() for t in toks[a + 1 : b] if t[0] != "num"]
        between = [w for w in between if w not in ("%", "°", "f", "c")]
        if between and set(between) <= {"and", "or", "to", ",", "-", "–", "/"}:
            run.append(b)
            continue
        if len(run) > 1:
            out.update(run)
        run = [b]
    if len(run) > 1:
        out.update(run)
    return out


def _runs(p: _Parsed, st) -> list:
    """The lists of figures in a set's clause, one figure for each item (#340): runs of two or
    more figures joined by "and", "or" or commas ("15.8% and 33.6%", "100%, 81% and 82%"), each
    as its tokens in order; a range ("0.60 to 0.66", "0.68-0.70") is not one."""
    toks = p.toks
    ats = sorted({q.at for q in p.qty if st.start <= q.at < st.scope and not q.of_set})
    runs: list = []
    run: list = ats[:1]
    for a, b in zip(ats, ats[1:]):
        between = []
        for x in range(a + 1, b):
            t = toks[x]
            if t[0] == "num" or t[1] in ("%", "°") or t[1].lower() in _UNITS:
                continue
            if t[1] in ("+", "-", "±") and x + 1 < len(toks) and toks[x + 1][0] == "num":
                if toks[x + 1][2] == t[3] and (x == a + 1 or toks[x - 1][3] < t[2]):
                    continue  # a sign, not a range's dash
            between.append(t[1].lower())
        if between and set(between) <= {"and", ",", "or", "/", "vs", "versus", "vs."}:
            run.append(b)  # "0.68/0.66", "100% vs 81%" too (#341)
            continue
        if len(run) > 1:
            runs.append(run)
        run = [b]
    if len(run) > 1:
        runs.append(run)
    return runs


def _set_order(p: _Parsed, st, facts: list, kind: str, cites=(), resp=False):
    """The items of a set in the order the sentence names them (#340), as lists of the cited
    facts about each: its names ("A and B"), its parts by their point role ("the heating valve
    and the supply-air setpoint"), or the names joined inside its clause ("The oa_damper points
    on A and B"); with "respectively" and none of these, the order its citations give them
    (``cites``: the ids it cites, in order); None when the sentence gives no order."""
    toks = p.toks
    if st.names and not st.slots:
        return [[fc for fc in facts if name in _about(fc)] for name in st.names]
    if st.parts:
        out = []
        for a, b in st.parts:
            tok = toks[a][1] if a < len(toks) else ""
            if tok in p.marks:
                name = p.marks[tok].lower()
                out.append([fc for fc in facts if name in _about(fc)])
                continue
            text = _span_text(p, a, b + 1)
            fams = {nm for nm, srx, _f in _ROLE_RX if srx.search(text)}
            match = [
                fcs
                for _key, fcs in _items_of(facts, kind or "point").items()
                if fams and all(fams <= fc.roles for fc in fcs)
            ]
            if len(match) != 1:
                return None
            out.append(match[0])
        return out
    inner = [
        x for x in p.sets if x is not st and x.names and st.start <= x.start and x.end < st.scope
    ]
    if not kind:
        return None
    items = _items_of(facts, kind)
    if not inner:
        if not resp or not cites:
            return None
        at = {fid: i for i, fid in reversed(list(enumerate(cites)))}
        first = {key: min(at.get(fc.id, len(cites)) for fc in fcs) for key, fcs in items.items()}
        if len(set(first.values())) != len(first):
            return None  # two items first cited together: no order
        return [items[key] for key in sorted(items, key=lambda key: first[key])]
    out = []
    for name in inner[0].names:
        keys = [key for key, fcs in items.items() if any(name in _about(fc) for fc in fcs)]
        if len(keys) != 1:
            return None
        out.append(items[keys[0]])
    return out


_UNMASK = re.compile(r"QQ(NAME|TERM|DATE|TIME)[a-z]+")


def _unmask(s: str, marks: dict) -> str:
    """Masked text with its names (quoted), terms, dates and times written back (#339)."""

    def sub(m):
        v = marks.get(m.group(0))
        if v is None:
            return m.group(0)
        return f'"{v}"' if m.group(1) == "NAME" else str(v)

    return _UNMASK.sub(sub, s)


def _span_text(p: _Parsed, a: int, b: int) -> str:
    """Tokens ``a`` to ``b`` (exclusive) of a sentence as text, names written back (#339)."""
    if a >= b or a >= len(p.toks):
        return ""
    b = min(b, len(p.toks))
    return _unmask(p.masked[p.toks[a][2] : p.toks[b - 1][3]], p.marks)


def _negated_item(p: _Parsed, st, vocab) -> _Parsed:
    """What a negated set says of each of its items, as a sentence of its own (#339): "Neither
    A nor B has a valve leak" says of each "It has not a valve leak"; "No AHU's sensor
    disagrees" says "Its sensor does not disagree"."""
    pred = _span_text(p, st.pred, st.scope)
    head = "It"
    if st.poss and st.pred > st.end + 1:
        head = "Its " + _span_text(p, st.end + 1, st.pred).lstrip("'’s ").strip()
    first, _sp, rest = pred.partition(" ")
    if first.lower() in _AUX:
        text = f"{head} {first} not {rest}"
    else:
        text = f"{head} does not {pred}"
    out = _parse(text, vocab)
    out.ids -= {n for n in st.names}
    return out


def _set_problems(p: _Parsed, facts: list, vocab: _Vocab, text: str, only=None) -> list:
    """What a sentence says of every one of a set of items, against the cited facts (#338,
    #339). The set is read against the items it names, or the items the cited facts are about
    (an equipment, a point, a meter, a facility): each of them must have a cited fact that
    states the claim of it on its own -- its figures (but a figure the sentence gives another
    of its items: "at 0.66 on AHU-1 and 0.68 on AHU-2"), verdicts, directions, negations and
    point roles -- so a fact about one that says otherwise fails the sentence; a negated set
    ("neither A nor B", "no AHU", "none of the AHUs") needs the negation stated of each; "both"
    or a number needs that many items so stated, and a set with no number at least two. With no
    cited fact about one item, a cited fact's verdict counts must give every result the
    sentence's verdict. A set a cited fact counts ("both suspect points" against "2 suspect") is
    a counted thing instead, and one a cited fact says itself is its words. A set the checker
    finds but cannot read (a negated one that does not open its clause, or with no verb after
    it) fails closed."""
    why = []
    for st in p.sets if only is None else only:
        said = st.said
        if st.noun and _set_counted(st.noun, facts):
            continue
        low = said.lower()
        if (st.noun or st.names) and any(
            low in fc.hay or low.replace("each ", "every ") in fc.hay for fc in facts
        ):
            continue
        if st.neg and st.pred < 0:
            why.append(
                f"{said!r}: a negated set is read only where it opens its clause with a verb "
                "after it: say it of each item"
            )
            continue
        item_p = _negated_item(p, st, vocab) if st.neg else None
        whole, sst = p, st
        off = _clause_start(p, st.start)
        if not st.neg and (
            off > 0
            or (st.scope < len(p.toks) and any(t[0] in ("word", "num") for t in p.toks[st.scope :]))
        ):
            # what its own clause says of it, not the clause before or after ("Both AHUs
            # warn ..., but only AHU-1 fails"): its per-item reading is that clause (#339)
            cut = _parse(_span_text(p, off, st.scope), vocab)
            same = [x for x in cut.sets if (x.start, x.end) == (st.start - off, st.end - off)]
            if same:
                whole, sst = cut, same[0]
        trust = (item_p or whole).verdicts & {
            *_TRUST_CLASSES,
            *(f"not {c}" for c in _TRUST_CLASSES),
        }

        def stated(
            fcs, kind="", st=st, item_p=item_p, whole=whole, sst=sst, trust=trust, at=None, txt=None
        ):
            if kind == "equip" and trust and st.opens and not st.poss:
                fcs = [fc for fc in fcs if not fc.point]  # a point's trust is not its unit's
            # a cited fact about it, or the cited facts about it together, state it
            tries = [[fc] for fc in fcs] + ([fcs] if len(fcs) > 1 else [])
            if item_p is not None:
                return any(
                    not _number_problems(item_p, these)
                    and not _claim_problems(item_p, these, vocab, "")
                    for these in tries
                )
            txt = text if txt is None else txt
            return any(_states_alone(whole, these, facts, vocab, txt, sst, at) for these in tries)

        # a list of one figure for each item ("A and B have 15.8% and 33.6% respectively",
        # "A, B and C ran 100%, 100% and 42%") gives the items their figures in order (#340)
        wtoks = [t[1].lower() for t in whole.toks]
        group = (  # "The AHUs and the loggers have 100% and 19.1% respectively": of each group
            sst.end + 3 < len(wtoks)
            and wtoks[sst.end + 1] == "and"
            and wtoks[sst.end + 2] in _DEFINITE
            and any(_item_noun(w) for w in wtoks[sst.end + 3 : sst.end + 5])
        )
        if not st.neg and not st.pron and not group:
            kind0 = st.kind or ("equip" if st.names else "")
            resp = "respectively" in wtoks[sst.start : sst.scope]
            figs = sorted(
                {q.at for q in whole.qty if sst.start <= q.at < sst.scope and not q.of_set}
            )
            resp = resp and bool(figs)  # "respectively" of no figure: not a list of them
            order = _set_order(whole, sst, facts, kind0, extract_cites(text), resp)
            # "With CV(RMSE) of 33.6% and 15.8%, A and B miss ...": a list before the set (#341)
            front = []
            if (
                sst.start > 1
                and whole.toks[sst.start - 1][1] == ","
                and not any(
                    t[1].startswith(_NAME)
                    and str(whole.marks.get(t[1], "")).lower()
                    in {u for fc in facts for u in _units(fc)}
                    for t in whole.toks[: sst.start]
                )
            ):
                front = _runs(whole, replace(sst, start=0, scope=sst.start))
            runs = [r for r in _runs(whole, sst) + front if order and len(r) == len(order)]
            if resp and not runs and order and len(figs) == len(order):
                runs = [figs]  # "... a fault with 86% and ok with 0% respectively": in order
            if resp and not runs:
                why.append(
                    f"{said!r}: a list said 'respectively' needs one figure for each item, in the "
                    "order the sentence names the items (name each one)"
                    if order is None
                    else f"{said!r}: a list said 'respectively' needs one figure for each of its "
                    f"{len(order)} items"
                )
                continue
            if order and all(order) and (runs or (st.slots and len(sst.parts) == len(order))):
                keys = {id(fcs[0]): key for key, fcs in _items_of(facts, kind0 or "equip").items()}
                for i, fcs in enumerate(order):
                    txt = text
                    if st.slots:  # "the heating valve and the supply-air setpoint": each its own
                        for z, (a, b) in enumerate(sst.parts):
                            if z != i:
                                txt = txt.replace(_span_text(whole, a, b + 1), " ", 1)
                    if not stated(fcs, kind0, at=(i, len(order), runs) if runs else None, txt=txt):
                        name = st.names[i] if st.names and not st.slots else ""
                        name = name or keys.get(id(fcs[0])) or _span_text(whole, *sst.parts[i])
                        why.append(f"{said!r}: no cited fact states it of {name!r}")
                continue

        if st.names:
            seen = 0
            for name in st.names:
                about = [fc for fc in facts if name in _about(fc)]
                if not about:
                    continue  # no cited fact names it: the names check says so
                seen += 1
                if not stated(about):
                    why.append(f"{said!r}: no cited fact states it of {name!r}")
            if not st.slots:
                continue
            kind = st.kind or "equip"
            rest = {
                key: fcs
                for key, fcs in _items_of(facts, kind).items()
                if not any(_about(fc) & set(st.names) for fc in fcs)
            }
            bad = [key for key, fcs in rest.items() if not stated(fcs)]
            if bad:
                why.append(f"{said!r}: no cited fact states it of {', '.join(map(repr, bad))}")
            elif len(rest) < st.slots:
                why.append(
                    f"{said!r}: the cited facts state it of {len(rest) + seen} of them; cite a "
                    "fact that states it of each"
                )
            continue
        kind = st.kind
        if not kind:  # "both" or "each" with no noun: the kind the cited facts tell apart
            kind = next(
                (
                    c
                    for c in ("point", "equip", "meter", "facility")
                    if len(_items_of(facts, c)) >= 2
                ),
                "",
            )
            if not kind:
                if st.pron and len(facts) > 1:
                    why.append(
                        f"{said!r}: the cited facts are not about 2 or more items to read it by; "
                        "say it of each item, naming it"
                    )
                continue
        items = _items_of(facts, kind)
        if st.noun and kind == "equip" and st.noun not in ("unit", "equipment"):
            # "Both loggers ..., while both AHUs ..." citing all four: the items named by the
            # set's own noun, where the cited facts' names tell them apart (#341)
            mine = {key: fcs for key, fcs in items.items() if st.noun in key.lower()}
            if mine and len(mine) < len(items):
                items = mine
        if not items:
            labels = p.verdicts & _VERDICT_UNITS
            counts = [x for fc in facts for x in fc.parts if x[1] == "verdict"]
            others = sorted({(x[2], x[3]) for x in counts if x[2] not in labels and x[3] > 0})
            if labels and counts and others:
                given = ", ".join(f"{v:f} {lab}" for lab, v in others)
                why.append(
                    f"{said!r}: a cited fact counts {given}: not every result is "
                    f"{', '.join(sorted(labels))}"
                )
            elif st.neg or (
                not (labels and counts)
                and any(st.start <= q.at < st.scope and not q.of_set for q in p.qty)
            ):
                # no cited fact is about one of them: what it says of each is not read (#339)
                why.append(
                    f"{said!r}: no cited fact is about one of these items: say it of each, "
                    "citing a fact about each"
                )
            continue
        ok = [key for key, fcs in items.items() if stated(fcs, kind)]
        bad = [key for key in items if key not in ok]
        if st.how == "part":
            if st.total is not None and st.total != len(items):
                why.append(f"{said!r}: the cited facts are about {len(items)} of them")
            elif len(ok) != st.k:
                why.append(
                    f"{said!r}: the cited facts state it of {len(ok)} of the {len(items)}, not "
                    f"{st.k:f}"
                )
            continue
        if st.how == "most":
            if len(items) < 2 or 2 * len(ok) <= len(items):
                why.append(
                    f"{said!r}: the cited facts state it of {len(ok)} of the {len(items)}: not "
                    "most of them"
                )
            continue
        k = st.k
        need = k if k is not None else 2
        if bad:
            why.append(f"{said!r}: no cited fact states it of {', '.join(map(repr, bad))}")
        elif len(ok) < need:
            of = f" ({', '.join(map(repr, ok))})" if ok else ""
            more = "both of them" if need == 2 and k is not None else f"{need:f} of them"
            why.append(
                f"{said!r}: the cited facts state it of {len(ok)} of them{of}; cite a fact that "
                f"states it of each ({more})"
                if k is not None
                else f"{said!r}: the cited facts state it of {len(ok)} of them{of}; a claim about "
                "each of a set needs a cited fact stating it of each one"
            )
    return why


def _states_alone(
    p: _Parsed, fcs: list, facts: list, vocab: _Vocab, text: str, st=None, at=None
) -> bool:
    """Whether the cited facts ``fcs`` (about one item) state what the sentence says of each
    item on their own (#338, #339): its verdicts, directions, negations and point roles, and its
    figures: a figure in what the set's clause says of it must be theirs (#339: "Both meters
    save 2.5%" against -15.6% on one), but a figure the sentence gives another named item ("at
    0.68 on AHU-2") is that item's, and figures given as a list or "respectively" are each one
    item's; a figure outside the set's clause is the item's only where another cited fact does
    not give it. Its names are the items'. ``at``: ``(i, n)``, the item is the i-th of n the
    sentence names in order, so the i-th figure of each list of n is its own, the others not, and
    a direction a figure's sign gives is read with its own (#340)."""
    others = [f for f in facts if all(f is not fc for fc in fcs)]
    assign: dict = {}
    if at is not None and st is not None:
        for run in at[2] if len(at) > 2 else _runs(p, st):
            if len(run) == at[1]:
                assign.update((x, run[at[0]]) for x in run)
    mine = set().union(*(_about(fc) for fc in fcs))
    fc = fcs
    items = set().union(*(_about(f) for f in facts))  # a facility named is no item's
    words = [t[1].lower() for t in p.toks] if p.toks else []
    resp = st is not None and "respectively" in words[st.start : st.scope]
    lists = _listed(p, st) if st is not None else set()
    keep, hits, listed = [], 0, 0
    for q in p.qty:
        if q.of_set:
            continue
        if q.at in assign:
            if assign[q.at] == q.at:
                keep.append(q)  # its own figure: its facts must give it
            continue  # another item's
        if st is not None and q.at >= 0:
            named = _attributed(p, q, st) & items
            if named:
                if named & mine:
                    keep.append(q)
                continue
            if st.start <= q.at < st.scope:
                if resp or q.at in lists:
                    listed += 1
                    hits += _match(q, fc, q.claim)
                    continue
                keep.append(q)
                continue
        if _match(q, fc, q.claim) or not _match(q, others, q.claim):
            keep.append(q)
    if listed and not hits:
        return False
    dirs = p.dirs
    if assign and p.signed_dirs:  # "avoided energy -15.8% and 2.4%": each its own sign's (#340)
        signs = {q.at: q.sign for q in p.qty}
        given = {"up" if signs.get(x) == "-" else "down" for x, _k in p.signed_dirs}
        dirs = (set(p.dirs) - given) | {
            "up" if signs.get(assign.get(x, x)) == "-" else "down" for x, _k in p.signed_dirs
        }
    alone = replace(
        p,
        qty=keep,
        dirs=dirs,
        ids=set(),
        quant=set(),
        quant_of=[],
        wholes=set(),
        counts=[],
        sets=[],
        named=[],
        sups=[],
        all_labels=set(),
    )
    return not _number_problems(alone, fc) and not _claim_problems(alone, fc, vocab, text)


def _name_problems(p: _Parsed, facts: list, vocab: _Vocab, text: str) -> list:
    """The names, rules and point roles a sentence names that no cited fact does."""

    def named(n):
        if any(fc.names(n) for fc in facts):
            return True
        fid = vocab.aliases.get(n)  # a facility's registry name: a fact naming its id names it
        return fid is not None and any(fc.names(fid) for fc in facts)

    why = [f"{n!r}: no cited fact names it" for n in sorted(p.ids) if not named(n)]
    # 0112-cite10: a run's summary or its skipped rules too ("condenser_bypass_leak was skipped"
    # cites the fact that names it, not the run's count)
    if p.rules and any(fc.has_rule or fc.kind in _RUN_KINDS for fc in facts):
        why += [
            f"rule {r!r}: no cited fact is about it"
            for r in sorted(p.rules)
            if not any(fc.names(r) for fc in facts)
        ]
    # a point the sentence names, when the cited facts are about a point; a setpoint also when
    # they name another point ("the setpoint is 55°F" for a measured supply air median)
    about_point = any(fc.point for fc in facts)
    about_any = about_point or any(fc.roles for fc in facts)
    if text and about_any:
        vis = _visible(text)
        for name, srx, _frx in _ROLE_RX:
            if not (about_point or name == "setpoint"):
                continue
            if srx.search(vis) and not any(name in fc.roles for fc in facts):
                why.append(f"the {name} point: no cited fact is about it")
    return why


def _outside(p: _Parsed, sets: list, vocab: _Vocab) -> _Parsed:
    """The parse of what a sentence says outside the clauses of ``sets`` (#339), names not
    read (the whole sentence's names are)."""
    gone = {x for st in sets for x in range(st.start, st.scope)}
    keep = [x for x in range(len(p.toks)) if x not in gone]
    pieces: list = []
    run: list = []
    for x in keep:
        if run and x != run[-1] + 1:
            pieces.append(_span_text(p, run[0], run[-1] + 1))
            run = []
        run.append(x)
    if run:
        pieces.append(_span_text(p, run[0], run[-1] + 1))
    rest = " ".join(pieces)
    if not re.search(r"[A-Za-z]{2}", _UNMASK.sub(" ", rest)):
        return _Parsed()
    out = _parse(rest, vocab)
    out.ids, out.rules = set(), set()
    return out


def _claim_problems(
    p: _Parsed, facts: list, vocab: _Vocab = _NO_VOCAB, text: str = "", bound=None
) -> list:
    negsets = [
        st
        for st in p.sets
        if st.neg and st.pred >= 0 and not (st.noun and _set_counted(st.noun, facts))
    ]
    if negsets:
        # a negated set ("Neither A nor B has a valve leak") is read item by item (#339): its
        # clause's negation, zero and verdicts are each item's, not the cited facts' together
        return (
            _name_problems(p, facts, vocab, text)
            + _claim_problems(_outside(p, negsets, vocab), facts, vocab, "")
            + _set_problems(p, facts, vocab, text, negsets)
            + _set_problems(p, facts, vocab, text, [st for st in p.sets if st.neg and st.pred < 0])
        )
    why = _name_problems(p, facts, vocab, text) + _rule_verdict_problems(p, facts)
    why += (
        (
            _off_hours_problems(p, facts)
            + _negated_said_problems(p, facts)
            + _rejudged_as_own_problems(p, facts, text)
        )
        if text
        else []
    )
    # (#342) a verdict only a finding's "conditional on ... warn" gives is the comparison's: it
    # supports no verdict of the finding ("AHU-1 warns on leaking_valve" against its fault)
    talk = bool(_COND_TALK.search(text or _UNMASK.sub(" ", p.masked)))
    verdicts = set().union(*(fc.claims.verdicts - (set() if talk else fc.cond) for fc in facts))
    final = set().union(
        *(fc.claims.verdicts - fc.superseded - (set() if talk else fc.cond) for fc in facts)
    )
    stated = set(p.verdicts)
    for cls in _TRUST_CLASSES:  # "not trusted": a cited fact's "suspect" or "untrusted" (#339)
        if f"not {cls}" in stated and final & (_TRUST_CLASSES - {cls}):
            stated.discard(f"not {cls}")
    if "explained" in stated and not p.explains and p.causes:
        # a cause the sentence names after its effect, stated by a cited fact in its words (a
        # counted thing may stand for it: "that sensor") and of the same effect, is the fact's
        # ("declined because of the untrusted input" against "declined because an input scored
        # below the trust floor ... untrusted", #336)
        fcauses = [c for fc in facts for c in fc.claims.causes]
        if all(
            any(
                cause - _GENERIC - _NOUN_STEMS <= fcause and effect - _GENERIC & feffect
                for _s, feffect, fcause in fcauses
            )
            for _said, effect, cause in p.causes
        ):
            stated.discard("explained")
    for v in sorted(stated - final):
        if v in verdicts and v not in p.stated:
            continue  # "the leaking_valve fault": the finding's name, not a verdict on it now
        said = p.vraw.get(v, v)
        if v in verdicts:
            why.append(f"verdict {said!r}: the cited fact re-judged it, and says otherwise now")
            continue
        word = "word" if v in _ASSURANCE or v.startswith("not ") else "verdict"
        if said.lower().split()[-2:] and tuple(said.lower().split()[-2:]) in _CAUSAL_PAIRS:
            word = "cause or effect"
        why.append(f"{word} {said!r}: no cited fact states it")
    dirs = set().union(*(fc.claims.dirs for fc in facts))
    words = {"up": "an increase", "down": "a decrease or saving", "waste": "waste"}
    for d in sorted(p.dirs - dirs):
        if d == "down?":  # "the savings result", "this saving is ...": a saving named (#339)
            if "down" not in dirs and not any(
                x.startswith(("sav", "avoid")) for fc in facts for x in fc.claims.words
            ):
                why.append(f"{words['down']}: no cited fact states it")
            continue
        if d.startswith("not "):  # "did not save": a cited fact's increase says it (#339)
            if {"up": "down", "down": "up"}[d[4:]] not in dirs:
                why.append(f"no {words[d[4:]]}: no cited fact states the opposite")
            continue
        opp = {"up": "down", "down": "up"}.get(d, "")
        if opp and opp in dirs:  # (round 11) the opposite stated: a denial of it is confirmed (C)
            why.append(f"{words[d]}: the cited facts say {words[opp]}")
            continue
        why.append(f"{words[d]}: no cited fact states it")
    polar = set().union(*(fc.claims.polar for fc in facts))
    why += [
        f"{c!r}: the cited facts say {_OPPOSITE[c]!r}"
        for c in sorted(p.polar)
        if c not in polar and _OPPOSITE[c] in polar
    ]
    # (#342) "agrees" / "disagrees" with a reference: one a cited fact states, not only one no
    # cited fact contradicts ("oa_damper disagrees with its reference" citing another point's)
    said_ref = {
        "disagrees": lambda h: re.search(r"disagree|reference_warn|conditional on", h),
        "agrees": lambda h: re.search(r"(?<!dis)agree|tracks reference", h),
    }
    why += [
        f"{c!r}: no cited fact states it"
        for c in sorted(p.polar_aff & {"agrees", "disagrees"})
        if c not in polar
        and _OPPOSITE.get(c) not in polar
        and not any(said_ref[c](str(getattr(fc, "hay", ""))) for fc in facts)
    ]
    # "reads high": a reading's direction is one a cited fact states, not only one no cited fact
    # contradicts (#340)
    aff = set().union(*(fc.claims.polar_aff for fc in facts))
    why += [
        f"'reads {c}': no cited fact states this direction"
        for c in sorted(p.read_dirs)
        if c not in aff and not (c not in polar and _OPPOSITE[c] in polar)
    ]
    # a quantifier is supported only by what a cited fact says all, every or most of (#340):
    # the same noun ("every issue" for "every issue", "100% of the hours" for "all hours"), not a
    # word of the fact's own that quantifies something else ("6 results in all" supports no
    # "every sensor"); a set of items is read against its items instead (#338)
    quant = set().union(*(fc.claims.quant for fc in facts))

    def said_so(qc, key, pool) -> bool:
        # (#341) a cited fact's quantifier of the same noun, its qualifiers said in the sentence;
        # (#342) and not their opposite too ("in all occupied and unoccupied hours")
        return any(
            quals <= pool and not any(f"un{q}" in pool or f"non{q}" in pool for q in quals)
            for fc in facts
            for quals in fc.quant_nouns.get(qc, {}).get(key, ())
        )

    by_set = {
        key
        for st in p.sets
        if st.how in ("all", "every", "each", "most")
        and not _set_counted(st.noun, facts)
        and any(fc.item.get(st.kind) for fc in facts)
        for key in (st.noun, _qkey(st.noun))
    }
    read = _read_quant(p, facts)
    several = " (a claim about all of several facts is not read: say it of each)" * (len(facts) > 1)
    done = set()
    # (round 11) "Most of A, B and C P": a set of named units, read unit by unit (C)
    most_set = len(p.ids & {u for fc in facts for u in _units(fc)}) >= 2 and bool(
        re.search(
            r"\bmost\s+of\s+(?!the\s+(?:time|hours?|samples?|days?|window)\b)", text or "", re.I
        )
    )
    for qc, key, said, pool in p.quant_of:
        if qc == "most" and most_set:
            continue
        if key and (said_so(qc, key, pool) or key in by_set or (qc, key) in read):
            continue
        if key and qc == "all" and key in _SPAN_KEYS:
            continue  # (#342) "all of June 2018": a stretch of time, read against the windows
        if not key and qc in quant:
            continue
        if (qc, key) in done:
            continue
        done.add((qc, key))
        what = "all or every" if qc == "all" else "most"
        why.append(f"{said!r}: no cited fact says {what} of it{several}")
    parts = [x for fc in facts for x in fc.parts]
    for fam, label in sorted(p.all_labels):  # "they are all trusted", "all ok" (#338)
        of = [x for x in parts if x[1] == fam]
        if fam == "verdict":
            ok = bool(of) and not any(x[3] > 0 for x in of if x[2] != label)
            ok = ok and any(x[3] > 0 for x in of if x[2] == label)
        else:
            ok = any(x[2] == label and x[4] is not None and x[3] == x[4] for x in of)
        if not ok:
            why.append(f"'all {label}': no cited fact counts all of them as {label}")
    wholes = set().union(*(fc.claims.wholes for fc in facts))
    # "5 of 5 rules passed": a verdict said of a whole set, read against the verdict counts
    # (#339), and its number a cited figure
    vparts = [x for x in parts if x[1] == "verdict"]
    wholes |= {
        c.k
        for c in p.counts
        if c.how in ("all", "def")
        and c.k is not None
        and vparts
        and {lab for fam, lab in c.predfam if fam == "verdict"}
        and not _verdict_set(c, parts, facts)
        and any(f.unit == c.noun and f.value == c.k for fc in facts for f in fc.claims.qty)
    }
    # "all 3 AHUs", "each of the 2 AHUs": the set's check reads it (#338)
    wholes |= {st.k for st in p.sets if st.k is not None and not _set_counted(st.noun, facts)}
    for w in sorted(p.wholes - wholes):
        said = p.whole_words.get(w, frozenset())
        if any(w in fc.claims.whole_words and said <= fc.claims.whole_words[w] for fc in facts):
            continue  # "all 14 are below 90%" against "14 points ...; 14 are below 90%"
        if said and any(
            f.value == w
            and f.role == "result"
            and not f.total  # not "None of the 8 ...", "20 of the 106 ..."
            and not ({"none", "no", "not", "zero", "never"} & f.pre)
            and said <= f.pre | f.post
            for fc in facts
            for f in fc.claims.qty
        ):
            continue  # (#341) "All 24 points were judged" against "24 points judged"
        why.append(f"'all {w:f}': no cited fact says all {w:f} of them (a part or none is not all)")
    ranks = set().union(*(fc.claims.ranks for fc in facts))
    if p.ranks and ranks:
        why += [
            f"issue {r}: the cited facts rank {', '.join(str(x) for x in sorted(ranks))}"
            for r in sorted(p.ranks - ranks)
        ]
    elif p.said_ranks:  # a rank said as one comes from a cited fact (#332)
        why += [f"rank {r}: no cited fact gives a rank" for r in sorted(p.said_ranks)]
    fsups = [s for fc in facts for s in fc.claims.sups]
    for word, obj, said in p.sups:
        own = obj - _NOUN_STEMS  # "the worst point": of a point, as the fact's name says
        if (1 in ranks and word not in _BEST) or any(
            w == word and own <= o and (own or not o) for w, o, _s in fsups
        ):
            continue
        why.append(f"{said!r}: no cited fact ranks it so")
    why += _count_problems(p, facts)
    why += _attribution_problems(p, facts)
    if p.sets:
        why += _set_problems(p, facts, vocab, text)
    names = frozenset(
        str(v).lower() for t, v in p.marks.items() if not t.startswith(("QQDATE", "QQTIME"))
    )
    fnegs = [f for fc in facts for f in fc.claims.negs]
    own = set().union(*(fc.own for fc in facts))
    # "None of the 59 judged samples were flagged" against "0 of 59 judged both-valves-shut
    # samples": the count of the same total says the zero (#339)
    said_by = [(t, fc.claims.words) for fc in facts for t in fc.claims.counts]
    counted_zero = {
        _stem(c.noun)
        for c in p.counts
        if c.total is not None
        and (c.how == "none" or (c.how == "part" and c.k == 0))
        and any(t.total == c.total and _says(c, t.how, t.k, t.total) for t in _same(c, said_by))
    }
    for n in p.negs:  # a negation the sentence states needs a fact that states it
        if n.verdict:
            continue  # "does not meet": the verdict's polarity is checked above
        if n.kind == "zero" and n.head in counted_zero:
            continue
        if n.kind == "zero" and n.head in ("fault", "warn") and own & {"ok", "info"}:
            continue  # "no fault" of a finding the cited fact judges ok
        if n.head == _stem("leak") and any(
            re.search(rf'"{re.escape(u)}"\s+leaking_valve\s*\((?:ok|passed)\)', fc.said)
            for fc in facts
            for u in p.ids
        ):
            continue  # (round 11) "AHU-1's coil does not leak": its leaking_valve result is ok
        if (n.head == "gap" or (n.kind in ("zero", "np") and "gap" in set(n.words))) and any(
            fc.full and not fc.own_span for fc in facts
        ):
            continue  # (#342) "gap-free" of a unit a cited fact gives 100.0% of the window
        if n.kind == "zero":
            # a zero needs a fact's zero; "none of the baselines meets" a "does not meet" in
            # each cited fact (#332)
            said = any(_says_too(n, f) for f in fnegs if f.kind not in ("verbal", "np")) or all(
                any(_says_too(n, f) for f in fc.claims.negs) for fc in facts
            )
        else:
            said = any(
                _says_too(n, f, None if f.subject in fc.subjects else names)
                for fc in facts
                for f in fc.claims.negs
            ) or any(
                # "AHU-2 does not leak" against AHU-2's "no valve leak": the part left out of
                # the equipment the sentence names (#341), as "AHU-2 leaks" states its opposite
                f.kind in ("np", "verbal")
                and not f.verdict
                and n.head == f.head
                and (set(f.words) - {f.head} - set(n.clause)) <= _COMPONENTS
                and str(fc.item.get("equip") or "").lower() in p.ids
                for fc in facts
                for f in fc.claims.negs
            )
        if not said:
            if n.kind == "frame":
                why.append(f"{n.raw!r}: it denies the rest of the sentence; no cited fact does")
            elif n.kind in _ZEROS:
                why.append(
                    f"{n.raw!r}: no cited fact gives this zero, of this, in its own words{several}"
                )
            else:
                why.append(f"{n.raw!r}: no cited fact says so")
    affirmed = set().union(*(fc.claims.affirmed for fc in facts))
    # (#340) with equipment named, a cited fact's negation of another unit is not this one's, and
    # only the facts about the same unit say otherwise ("AHU-2 leaks" against AHU-2's "no valve
    # leak" fails though AHU-1's fault says "leak")
    equips = {str(fc.item.get("equip") or "").lower() for fc in facts} - {""}
    named_eq = p.ids & equips
    one_unit = len(named_eq) == 1  # a sentence about several reads each clause apart: not here
    flagged = set()
    for i, fc in enumerate(facts):  # what a cited fact negates, the sentence must not state
        # (a sentence citing one fact for its first clause and another for its second: only
        # the words of the clauses that cite this fact, #338)
        stated = bound[i] if bound is not None and bound[i] is not None else p.affirmed
        eq = str(fc.item.get("equip") or "").lower()
        if eq and one_unit and eq not in named_eq:
            continue  # another unit's
        aff = affirmed
        if eq and one_unit:
            aff = set().union(
                *(g.claims.affirmed for g in facts if str(g.item.get("equip") or "").lower() == eq)
            )
        for f in fc.claims.negs:
            if f.verdict or f.kind == "zero" or f.head in aff or f.head in flagged:
                continue
            need = set(f.words)
            if f.kind == "share":  # "CHW-leak 0% of the samples": the leak, not the samples
                need.discard(f.subject)
            elif f.named and f.subject not in fc.subjects and f.subject not in p.ids:
                continue  # "measured_fan_heat_f not set" is about that setting only
            if f.kind == "share" and any(q.unit == "%" and q.value == 0 for q in p.qty):
                continue  # (#342) "with 0% of occupied hours off setpoint": the same zero share
            if f.head in stated and need <= stated:
                if _absence_agrees(f.head, text or _UNMASK.sub(" ", p.masked)):
                    continue  # (0112-cite18b) "its totals are null" against "not costed"
                flagged.add(f.head)
                why.append(f"{f.raw!r}: a cited fact says so, and the sentence states the opposite")
            elif (
                f.head in stated
                and f.kind in ("np", "verbal")
                and need - {f.head} <= _COMPONENTS
                and not (stated & _COMPONENTS) - need - _LEAK_PARTS.get(f.head, frozenset())
                and fc.item.get("equip")
                and (not named_eq or (one_unit and fc.item["equip"].lower() in named_eq))
                and f.head not in aff
            ):
                # "AHU-2 leaks", "Both AHUs are leaking" against "no valve leak": said of the
                # equipment the fact is about, with no other part of it named (#340)
                flagged.add(f.head)
                why.append(
                    f"{f.raw!r}: a cited fact says so of {fc.item['equip']!r}, and the sentence "
                    "states the opposite"
                )
    return why


#: (0112-cite18b) a fact's decline of a figure ("not costed in kBtu", "not calculated") and the
#: words a sentence says the same with ("the totals are null", "declined", "uncosted")
_ABSENT_HEADS = frozenset(
    _stem(w) for w in "costed calculated computed estimated priced totalled evaluated".split()
)
_ABSENT_SAID = re.compile(
    r"\b(?:null|nulls|declined|uncosted|n/a|unavailable|missing|none|no|not|never)\b", re.I
)
_CLAUSE_CUT = re.compile(r"[,;:()—–]|\b(?:and|but|so|while|whereas|because)\b", re.I)


def _absence_agrees(head: str, text: str) -> bool:
    """(0112-cite18b) Whether a sentence says of a declined figure what the fact's negation says:
    every clause of it that uses the fact's word ("cost", "calculated") also says it is null,
    declined, uncosted or not there ("its OA-cost airflow is null, so its energy totals are
    null" against "not costed in kBtu"). A clause that states the figure ("the cost is
    calculated") is still the opposite."""
    if head not in _ABSENT_HEADS:
        return False
    used = [
        c
        for c in _CLAUSE_CUT.split(_CITES.sub(" ", text or ""))
        if c and any(_stem(w) == head for w in re.findall(r"[a-z]+", c.lower()))
    ]
    return bool(used) and all(_ABSENT_SAID.search(c) for c in used)


#: (round 11) the parts a leak is said of: the leaking_valve rule's "no valve leak" denies a
#: coil leak too ("AHU-2's coil leaks"), since the valve leaks through its coil
_LEAK_PARTS = {_stem("leak"): frozenset(_stem(w) for w in ("valve", "coil"))}


def _count_problems(p: _Parsed, facts: list) -> list:
    """What a sentence says of a counted thing as a whole, none or a part, against what its
    cited facts say of the same thing (#336): the count it gives (all of them, none, k) must be
    the facts' count of the things with that label ("The 11 points are trusted" against "9
    trusted, 2 suspect"; "No rule passed" against "19 ok") or with that statement ("The 8
    flagged hours fall in the window" against "None of the 8 flagged hours falls in the
    window"); and one thing is not two labels of one closed family ("Both suspect points are
    trusted")."""
    why: list = []
    parts = [x for fc in facts for x in fc.parts]
    said_by = [(t, fc.claims.words) for fc in facts for t in fc.claims.counts]
    for c in p.counts:
        if c.how in ("def", "count") and not c.subject:
            # "the rule flagged 8 hours": the figure is checked as one; and against a cited
            # fact's count with that verb ("the rule flagged the 37 samples", #338)
            if (
                c.back
                and (same := _same(c, said_by))
                and not any(_says(c, t.how, t.k, t.total) for t in same)
            ):
                why.append(f"{c.raw!r}: a cited fact gives another count of them: {same[0].raw!r}")
            continue
        said = c.raw
        labels: dict = {}
        for fam, label in c.modfam | c.predfam:
            labels.setdefault(fam, set()).add(label)
        for fam in ("trust", "verdict", "side"):
            a = {lab for f, lab in c.modfam if f == fam}
            b = {lab for f, lab in c.predfam if f == fam}
            if a and b and not a & b and c.how != "none":
                why.append(
                    f"{said!r}: they are {', '.join(sorted(a))}; they are not "
                    f"{', '.join(sorted(b))} as well (one {_FAMILY_NAME[fam]} each)"
                )
        for fam in ("trust", "verdict"):
            if c.how == "rest" and len(labels.get(fam, ())) > 1:
                # "89 are trusted and the rest are suspect or untrusted": the rest is all of
                # those labels together (#340)
                rel = [
                    x
                    for x in parts
                    if x[1] == fam and x[2] in labels[fam] and x[0] == c.noun and x[4] is not None
                ]
                totals = {x[4] for x in rel}
                if not rel:
                    why.append(f"{said!r}: no cited fact gives the total to read it by")
                elif not any(sum(x[3] for x in rel if x[4] == t) == t - c.k for t in totals):
                    got, names = sum(x[3] for x in rel), " or ".join(sorted(labels[fam]))
                    why.append(f"{said!r}: a cited fact counts {got:f} as {names}")
                continue
            for label in sorted(labels.get(fam, ())):
                rel = [
                    x
                    for x in parts
                    if x[1] == fam and x[2] == label and (x[0] == c.noun or fam == "verdict")
                ]
                if c.how == "rest":  # "21 are trusted and the rest are untrusted" (#339)
                    rel = [x for x in rel if x[0] == c.noun and x[4] is not None]
                    if not rel:
                        why.append(f"{said!r}: no cited fact gives the total to read it by")
                    elif not any(x[3] == x[4] - c.k for x in rel):
                        x = rel[0]
                        why.append(
                            f"{said!r}: a cited fact counts {x[3]:f} of {x[4]:f} as {label}, "
                            f"not the {x[4] - c.k:f} after {c.k:f}"
                        )
                elif c.how == "none" and not (
                    label in {lab for f, lab in c.modfam if f == fam}
                    and label not in {lab for f, lab in c.predfam if f == fam}
                    and any(
                        w[:1] != "#" and w not in _FAMILY_STEMS
                        for w in c.pred - _GENERIC - _NOUN_STEMS
                    )
                ):
                    # (not "No suspect point is below the floor": what it says of them is
                    # more than their label, and its zero is read as one, #339)
                    bad = [x for x in rel if x[3] > 0]
                    if bad:
                        what = "" if bad[0][0] == label else f" {bad[0][0]}"
                        why.append(f"{said!r}: a cited fact counts {bad[0][3]:f} {label}{what}")
                elif (c.how.startswith("frac") or c.how == "pct") and len(labels[fam]) == 1:
                    rel = [x for x in rel if x[0] == c.noun]  # "at least half of the 11 points"
                    if rel and not any(_says(c, "part", x[3], x[4] or c.total) for x in rel):
                        x = rel[0]
                        of = f" of {x[4]:f}" if x[4] is not None else ""
                        why.append(f"{said!r}: a cited fact counts {x[3]:f}{of} as {label}")
                elif c.how == "most" and len(labels[fam]) == 1:
                    # "Most points are suspect" against "21 trusted, 3 suspect" (#340)
                    rel = [x for x in rel if x[0] == c.noun and x[4]]
                    if rel and not any(2 * x[3] > x[4] for x in rel):
                        x = rel[0]
                        why.append(
                            f"{said!r}: a cited fact counts {x[3]:f} of {x[4]:f} as {label}: not "
                            "most of them"
                        )
                elif c.how in ("all", "def") and len(labels[fam]) == 1:
                    rel = [x for x in rel if x[0] == c.noun]
                    if rel and not any(
                        x[3] == c.k if c.k is not None else x[3] == x[4] for x in rel
                    ):
                        x = rel[0]
                        of = f" of {x[4]:f}" if x[4] is not None else ""
                        why.append(f"{said!r}: a cited fact counts {x[3]:f}{of} as {label}")
        if c.how == "rest":
            continue
        why += _verdict_set(c, parts, facts)
        same = _same(c, said_by)
        if not same:
            continue
        if not any(_says(c, t.how, t.k, t.total) for t in same):
            why.append(f"{said!r}: a cited fact gives another count of them: {same[0].raw!r}")
    return why


def _read_quant(p: _Parsed, facts: list) -> set:
    """The quantifiers ``(class, noun key)`` a sentence's counts read against a cited fact's count
    of the same things with the same label (#340): "Most points are trusted" against "24 points
    ...: 21 trusted" is read there, so it needs no fact that says "most"."""
    parts = [x for fc in facts for x in fc.parts]
    out = set()
    for c in p.counts:
        if c.how not in ("most", "all"):
            continue
        labels = {(f, lab) for f, lab in c.modfam | c.predfam if f in ("trust", "verdict")}
        if len(labels) != 1:
            continue
        fam, label = next(iter(labels))
        rel = [x for x in parts if x[1] == fam and x[2] == label and x[0] == c.noun and x[4]]
        if (
            fam == "verdict"
            and c.total is not None
            and any(
                f.value == c.total and "result" in f.unit for fc in facts for f in fc.claims.qty
            )
        ):
            # "Most of the 167 results are ok" against "167 rule-equipment results: ... 120 ok"
            # (#341): the verdict's count of the results the sentence counts
            rel += [
                (c.noun, fam, label, x[3], c.total) for x in parts if x[1] == fam and x[2] == label
            ]
        if c.how == "most" and any(2 * x[3] > x[4] for x in rel):
            out.add(("most", _qkey(c.noun)))
        if c.how == "all" and any(x[3] == x[4] for x in rel):
            out.add(("all", _qkey(c.noun)))
    return out


def _same(c: _Count, said_by: list) -> list:
    """The cited facts' counts (``said_by``: ``(count, its fact's words)``) of the things
    ``c`` counts with the same statement: its words are the fact's, its first verb too or
    another one ("lie in the reference window" against "falls in the window the reference ...
    covers"); "fall outside the window" against "fall in the window" counts the rest of them
    (#336); or its own verb, of the same things, the rest in the fact's words ("flagged as a
    heating leak" against "heating leak: the rule flagged ...", #338)."""
    if not c.lead:
        return []
    words = c.pred - _GENERIC - _NOUN_STEMS
    other = bool(words & _ELSEWHERE)
    words -= _ELSEWHERE
    same = [
        t
        for t, fwords in said_by
        if t.noun == c.noun
        and (
            (
                words <= t.pred | t.mods | {c.lead}
                and (c.lead in t.pred | {t.lead} or len(words - {c.lead}) >= 2)
            )
            or (c.lead == t.lead and c.mods <= t.mods | t.pred and words <= fwords)
        )
        and not (other and (t.pred & _ELSEWHERE or t.total is None))
    ]
    if other:
        same = [
            replace(t, k=(100 if t.how == "pct" else t.total) - t.k)
            for t in same
            if t.k is not None
        ]
    return same


def _says(c: _Count, how: str, k, total) -> bool:
    """Whether a sentence's count ``c`` agrees with a cited fact's (``how``, ``k`` of
    ``total``; "pct": ``k`` percent of ``total``) of the same things (#336, #338): "some" is
    more than none, "most" more than half, "half" a share of the total ("at least half of the
    11", "fewer than half of the 106"), a percentage the fact's share, and a count the fact's."""
    if k is None:
        return False
    ck: Any = c.k
    want: Any
    if how == "pct":  # the fact's share as a count, when it has a total
        share = k
        k = k * total / 100 if total else None
    else:
        share = 100 * k / total if total else None
    if c.how == "pct":
        if share is None or ck is None:
            return False
        places = max(0, -ck.as_tuple().exponent)
        return round(share, places) == ck or (how == "pct" and share == ck)
    if c.how.startswith("frac"):
        if share is None:
            return False
        f, op = share / 100, c.how[4:]
        return {
            ">=": f >= ck,
            ">": f > ck,
            "<": f < ck,
            "<=": f <= ck,
        }.get(op, f == ck)
    if k is None:  # a share of a total not given: only "none" and "all" are read
        return (c.how == "none" and share == 0) or (c.how in ("all", "def") and share == 100)
    if c.how == "some":  # "some of the 8", "several"
        return k > 0
    if c.how == "most":
        return total is not None and 2 * k > total
    if c.how == "none":
        want = Decimal(0)
    elif c.how in ("all", "def"):
        want = ck if ck is not None else total
    else:
        want = ck
    if want is None:
        return False
    if how == "pct":  # a rounded share: within its rounding
        return abs(want - k) <= (total or 0) / 200
    return want == k


def _verdict_set(c: _Count, parts: list, facts: list) -> list:
    """A verdict said of a whole set ("The 5 rules passed", "The 7 equipment are healthy", "the
    rules all returned a fault", "5 rules passed" where a cited fact runs 5 rules) against the
    cited facts' verdict counts (#338): every result must have that verdict, so a count of
    another verdict above 0 (or none of this one) fails it. A figure in what it says ("returned
    14 faults") is checked as a figure instead."""
    labels = {lab for fam, lab in c.predfam if fam == "verdict"} | c.listed
    if not labels or c.noun in _VERDICT_UNITS or any(w.startswith("#") for w in c.pred):
        return []
    if c.k == 0 or c.how == "none":
        return []  # "0 rules returned a warn": a zero, read as one
    whole = c.how in ("all", "def") or (
        c.how == "count"
        and c.k is not None
        and any(
            f.unit == c.noun and f.value == c.k and f.role == "result"
            for fc in facts
            for f in fc.claims.qty
        )
    )
    counts = [x for x in parts if x[1] == "verdict"]
    if not whole or not counts:
        return []
    others = sorted({(x[2], x[3]) for x in counts if x[2] not in labels and x[3] > 0})
    said = ", ".join(sorted(labels))
    if others:
        given = ", ".join(f"{v:f} {lab}" for lab, v in others)
        return [f"{c.raw!r}: a cited fact counts {given}: not every result is {said}"]
    if all(x[3] == 0 for x in counts if x[2] in labels):
        return [f"{c.raw!r}: a cited fact counts no {said}"]
    return []


def _bound_words(sentence: str, own: list, vocab) -> list | None:
    """For a sentence that cites one fact for a clause and another for the next ("A [F1], and
    B [F2]."), the words each cited fact's clauses state, in ``own``'s order (None: the whole
    sentence's, as for a sentence with one citation at its end) (#338). A clause with no
    citation of its own goes with the citation after it."""
    pieces, cut = [], 0
    for m in _CITES.finditer(sentence):
        if re.search(r"[A-Za-z]", _CITES.sub(" ", sentence[m.end() :])):
            pieces.append((sentence[cut : m.end()], extract_cites(m.group(0))))
            cut = m.end()
    if not pieces:
        return None
    pieces.append((sentence[cut:], extract_cites(sentence[cut:])))
    out = []
    for fid in own:
        words = [_parse(t, vocab).affirmed for t, ids in pieces if fid in ids]
        out.append(set().union(*words) if words else None)
    return out


def _units(fc) -> set:
    """The units (an equipment, a meter) a cited fact is about, lower case (#341)."""
    # (#342) "<fleet>": a finding about the whole site, not a unit
    return {
        str(v).lower()
        for v in (fc.item.get("equip"), fc.item.get("meter"))
        if v and not str(v).startswith("<")
    }


#: (#341) a whole site said as the subject of a sentence: "The site is healthy", "Overall, the
#: plant is ok", "All told, the building ..."
_SITE_WORDS = frozenset("site plant building facility campus portfolio".split())
_SITE_LEAD = frozenset(
    "overall all told in short sum on the whole altogether so thus therefore summary this our "
    "entire , :".split()
)
_COPULA = frozenset(
    "is are was were looks look seems seem appears appear remains remain stays stay runs run "
    "ran been has have".split()
)
_SITE_FILL = frozenset("all overall entirely fully largely mostly generally now still very".split())
#: (#344) a site's results given as one kind: "site-north has only warnings", "ds-x returned
#: only ok results", "the site shows only faults"
_SITE_REPORT = frozenset(
    "returned returns shows showed show reported reports produced produces gave gives got".split()
)


def _site_verdict(p: _Parsed, facts: list) -> tuple:
    """``(what, verdict)`` when a sentence opens with a whole site as its subject and gives it a
    verdict (#341): "The site is healthy", "All told, ds-x is ok", "Overall, the plant passes";
    else ``("", "")``."""
    toks, n = p.toks, len(p.toks)
    facs = {fc.facility for fc in facts} - {""}
    x = 0
    while x < n and toks[x][1].lower() in _SITE_LEAD:
        x += 1
    if x >= n:
        return "", ""
    t = toks[x][1]
    if not (t.lower() in _SITE_WORDS or (t in p.marks and str(p.marks[t]).lower() in facs)):
        return "", ""
    what = str(p.marks.get(t, t))
    y = x + 1
    if y < n and toks[y][1].lower() in _COPULA | _SITE_REPORT:
        y += 1
        if y < n and toks[y][1].lower() == "been":
            y += 1
    while y < n and toks[y][1].lower() in _SITE_FILL:
        y += 1
    if y < n and toks[y][1].lower() == "only":  # (#344) "has only warnings": every result is one
        y += 1
    if y < n:
        w = toks[y][1].lower()
        v = _VERDICT_WORD.get(w) or (_VERDICT.get(w) if _VERDICT.get(w) in _VERDICT_UNITS else None)
        if v is not None:
            return what, v
    return "", ""


def _site_said(p: _Parsed, facts: list, vis: str) -> bool:
    """Whether a sentence says something of a whole site (#341): it names a facility a cited fact
    is about, or opens with "the site", "the plant", "the building", ..."""
    facs = {fc.facility for fc in facts} - {""}
    words = {t[1].lower() for t in p.toks[:4]}
    return bool(p.ids & facs) or bool(words & _SITE_WORDS)


#: (#342) a span, gap or issue said by its place: "the third span", "the 2nd gap", "span 3"
_ORDINAL_N = {
    w: i + 1
    for i, w in enumerate(
        "first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth".split()
    )
}
_ORDINAL_SPAN = re.compile(
    r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
    r"\d{1,2}(?:st|nd|rd|th))\s+(?:flagged\s+|contiguous\s+|evidence\s+|listed\s+)?(span|gap)s?\b",
    re.I,
)


#: (#344) a span said by its place in time ("the last span", "the earliest gap", "the middle
#: span") or by its number after the noun ("span 3", not "span 3 hours")
_PLACE_SPAN = re.compile(
    r"\b(last|final|latest|earliest|middle)\s+(?:flagged\s+|contiguous\s+|evidence\s+|listed\s+)?"
    r"(span|gap)\b",
    re.I,
)
_NUMBER_SPAN = re.compile(
    r"\b(span|gap)\s+(\d{1,2})(?![\d.,])(?!\s*(?:hours?|hrs?|h\b|minutes?|mins?|days?|%|-))",
    re.I,
)


def _span_place(vis: str, facts: list) -> tuple:
    """``(noun, k)``: the span or gap a sentence names by its place, as the cited facts number
    them ("span 3 of 3, in time order"), or ``("", 0)``."""
    m = _ORDINAL_SPAN.search(vis)
    if m is not None:
        w = m.group(1).lower()
        return m.group(2).lower(), _ORDINAL_N.get(w) or int(re.sub(r"\D", "", w) or 0)
    m = _NUMBER_SPAN.search(_CITES.sub(" ", vis))
    if m is not None:
        return m.group(1).lower(), int(m.group(2))
    m = _PLACE_SPAN.search(vis)
    if m is None:
        return "", 0
    noun, w = m.group(2).lower(), m.group(1).lower()
    totals = {
        int(n)
        for fc in facts
        for n in re.findall(
            rf"\b{noun}\s+\d+\s+of\s+(\d+)\s+in\s+time\s+order", str(getattr(fc, "hay", "")), re.I
        )
    }
    if len(totals) != 1:
        return "", 0  # spans not numbered in time order, or numbered in more than one list
    total = totals.pop()
    if w == "earliest":
        return noun, 1
    if w == "middle":
        return (noun, (total + 1) // 2) if total % 2 else ("", 0)
    return noun, total


def _date_problems(p: _Parsed, facts: list) -> list:
    """(#342) Figures said of two or more dates in one sentence ("On D1 the span lasted 2.25
    hours, and on D2 3 hours"), when the cited facts carry those dates apart: each figure is
    the one a fact carrying its date states -- the date before it, or with every date before
    every figure, the date in the same place of its list."""
    if len(p.dates) < 2 or any(t[1].lower() == "respectively" for t in p.toks):
        return []
    marks = {
        t: _date(m)
        for t, v in p.marks.items()
        if t.startswith("QQDATE")
        for m in [_DATE.match(str(v))]
        if m
    }
    at = [(i, marks[t[1]]) for i, t in enumerate(p.toks) if t[1] in marks]

    def carriers(d):
        day = _day(f"{d[0]:04d}-{d[1]:02d}-{d[2]:02d}")
        return [
            fc
            for fc in facts
            if any(_same_day(x, d) for x in fc.claims.dates)
            or any(day and a <= day <= b and (b - a).days < 2 for a, b in fc.windows)
        ]

    ids = [frozenset(id(fc) for fc in carriers(d)) for _i, d in at]
    if len(set(ids)) < 2 or not all(ids):
        return []
    figs = [q for q in p.qty if q.at >= 0 and not q.year and q.at not in {i for i, _d in at}]
    dated = {id(fc) for i in ids for fc in facts if id(fc) in i}
    undated = [fc for fc in facts if id(fc) not in dated]
    figs = [q for q in figs if not (undated and _match(q, undated, q.claim))]
    if not figs:
        return []
    seg, k = [], 0  # each token's clause: split at ",", ";" and "and"
    for t in p.toks:
        if t[1] in (",", ";") or t[1].lower() == "and":
            k += 1
        seg.append(k)
    why = []
    before_all = all(q.at > at[-1][0] for q in figs)
    for n, q in enumerate(figs):
        if before_all and len(figs) == len(at):
            d = at[n][1]
        else:
            near = [(abs(i - q.at), d) for i, d in at if seg[i] == seg[q.at]]
            if not near:
                continue
            d = min(near, key=lambda x: x[0])[1]
        if not _match(q, carriers(d), q.claim):
            why.append(
                f"{q.show()}: said of {_day_text(d)}, no cited fact about that date states it"
            )
    return why


def _bind_units(p: _Parsed, facts: list, vis: str) -> tuple:
    """The cited facts a sentence is judged against, for its figures and for its claims (#341): a
    sentence that names a unit (an equipment or a meter a cited fact is about) is read only
    against the cited facts about the units it names, so another unit's fact supports none of
    its figures, verdicts or negations ("AHU-2 is at 19.1% coverage" citing LOGGER-1's 19.1%
    and AHU-2's 100.0%; "AHU-1 has no valve leak" citing AHU-2's "no valve leak"), and a whole
    site's fact gives its claims nothing unless it says something of the site ("AHU-2 fails
    leaking_valve" citing the rule run's "1 fault" and AHU-2's ok). A fact about no unit (a
    notice, a rule's parameters) stays."""
    noun, k = _span_place(vis, facts)
    if noun:
        # (#342) "The third span lasted 3 hours" citing three spans: the figures are the span's
        # that the fact numbers so ("span 3 of 3"); (#344) "the last span", "span 3"
        nth = [
            fc
            for fc in facts
            if re.search(rf"\b{noun}\s+{k}\s+of\s+\d+", str(getattr(fc, "hay", "")), re.I)
        ]
        if nth:
            facts = [
                fc
                for fc in facts
                if fc in nth
                or not re.search(rf"\b{noun}\s+\d+\s+of\s+\d+", str(getattr(fc, "hay", "")), re.I)
            ]
    if len(p.dates) == 1 and not p.sets:
        # (#341) "The span on 2025-05-14 lasted 2.25 hours" citing the spans of three days: the
        # figure is the dated fact's that carries that day
        d = next(iter(p.dates))
        day = _day(f"{d[0]:04d}-{d[1]:02d}-{d[2]:02d}")
        dated = [fc for fc in facts if fc.windows or fc.claims.dates]

        def carries(fc):
            return any(_same_day(x, d) for x in fc.claims.dates) or any(
                day and a <= day <= b for a, b in fc.windows
            )

        if dated and any(carries(fc) for fc in dated) and not all(carries(fc) for fc in dated):
            facts = [fc for fc in facts if not (fc.windows or fc.claims.dates) or carries(fc)]
    if len(p.rules) == 1:
        # (#341) "AHU-1 passes leaking_valve" citing AHU-1's leak fault and its supply-air
        # control ok: a verdict said of one rule is read against the facts about that rule;
        # (#342) a fact about no one rule that lists other rules' results ("1 result(s) not
        # listed here ...: "AHU-1" supply_air_control (ok)") is about those rules only
        rule = next(iter(p.rules))
        if any(fc.rule == rule or rule in fc.claims.rules for fc in facts):
            facts = [
                fc
                for fc in facts
                if fc.rule == rule
                or (not fc.rule and (not fc.claims.rules or rule in fc.claims.rules))
            ]
    every = facts
    named = {n for n in p.ids if any(n in _units(fc) for fc in facts)}
    # a set of units no name makes ("Both AHUs ...", "no AHU") reads its cited facts' units; a
    # set of a named unit's parts ("AHU-1: no valve leak") is that unit's (#342)
    unit_set = any(not st.names and st.kind in ("equip", "meter", "facility") for st in p.sets)
    if named and not unit_set:
        # (#342) a fact about no unit that names units ("... "AHU-1" supply_air_control (ok)")
        # is about the units it names
        listed = {u for fc in every for u in _units(fc)}
        facts = [
            fc
            for fc in facts
            if _units(fc) or not (fc.claims.ids & listed) or fc.claims.ids & named
        ]
    # (#342) a sentence about one point of a unit ("oa_damper never moves") is read against the
    # cited facts about that point: another point's fact gives it no verdict, negation,
    # direction or figure
    roles = {str(fc.item.get("role") or "").lower() for fc in facts} - {""}
    said_roles = {n for n in p.ids if n in roles} | {
        r
        for r in roles
        if re.search(rf"(?<![A-Za-z0-9_]){re.escape(r)}(?![A-Za-z0-9_])", vis, re.I)
    }
    if said_roles and len(roles) > 1 and not any(not st.names for st in p.sets):
        facts = [
            fc
            for fc in facts
            if not fc.item.get("role")
            or str(fc.item["role"]).lower() in said_roles
            # its point said in words ("flat heat valves, and their supply_air_temp ...")
            or any(n in fc.roles and srx.search(vis) for n, srx, _f in _ROLE_RX)
        ]
    if not named or unit_set:
        site = "" if unit_set else _site_subject(p, every, vis)
        if site and (p.negs or p.verdicts or p.quant_of):
            # (#342) a verdict or negation said of a whole site ("site-north has no valve
            # leak") is read against the facts about the site as a whole: one unit's "no valve
            # leak" or "meets" says nothing of the others
            whole = [fc for fc in facts if not _units(fc) and not fc.item.get("role")]
            if p.qty:  # (0112-cite10) and its figures too ("site-a: flagged on 43%")
                return (whole or _SiteOnly(site)), (whole or _SiteOnly(site))
            return facts, whole if whole else _SiteOnly(site)
        if site and (p.qty or p.rules or _RULE_SAID.search(vis)):
            # (0112-cite10) a figure or a rule said of a whole site ("site-a has
            # economizer_high_limit on 43% of those samples" citing one unit's finding): the
            # facts about the site as a whole
            whole = [fc for fc in facts if not _units(fc) and not fc.item.get("role")]
            if p.qty:  # its figures from the site's facts ("72,507" no cited fact gives it)
                return (whole or _SiteOnly(site)), (whole or facts)
            return facts, (whole or _SiteOnly(site))
        return facts, facts  # a set its cited facts' items make ("Both AHUs ...") reads them all
    keep = [
        fc
        for fc in facts
        if not _units(fc) or _units(fc) & named or any(fc.names(n) for n in named)
    ]
    units = [fc for fc in keep if _units(fc)]
    if not units or _site_said(p, facts, vis):
        return keep, keep
    claim = [fc for fc in keep if _units(fc) or not fc.facility]
    return keep, claim


#: (0112-cite10) a rule's name in a sentence (an identifier with an underscore)
_RULE_SAID = re.compile(r"(?<![\w-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?![\w-])")


class _SiteOnly(list):
    """(#342) No cited fact about a whole site, for a sentence that says something of it."""

    def __init__(self, site: str):
        super().__init__()
        self.site = site


#: (0112-cite10) a parameter and its value as a fact lists it: "warn_pct = 10.0"
_PARAM_VALUE = re.compile(r"(?<![\w-])([a-z][a-z0-9]*(?:_[a-z0-9]+)+)\s*=\s*([-+]?\d+(?:\.\d+)?)")
_NUMBER = re.compile(r"(?<![\w.\-@])[-+]?\d+(?:\.\d+)?(?![\w.]\d)")


#: (0112-cite16) the words of a parameter's name that give its unit, not what it is
_PARAM_UNIT_WORDS = frozenset("f c k pct kw gpm psi cfm hours h min thr".split())


def _param_problems(vis: str, mine: list) -> tuple:
    """(0112-cite10) ``(reason, why)``: a sentence that names one parameter of a cited fact's
    list ("warn_pct = 10.0, ..., assumed_min_oa_pct = 20.0") and gives a figure that is another
    listed parameter's value, not its own ("The default warn_pct ... is 20%"), fails."""
    values: dict = {}
    for fc in mine:
        for name, v in _PARAM_VALUE.findall(fc.said):
            values.setdefault(name, set()).add(Decimal(v).normalize())
    if len(values) < 2:
        return "", []
    body = _CITES.sub(" ", vis).lower()
    named = [n for n in values if re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", body)]
    if len(named) != 1:
        return "", []
    own = values[named[0]]
    others = set().union(*(v for n, v in values.items() if n != named[0]))
    plain = re.sub(r"(?<![\w-])[a-z][a-z0-9]*(?:_[a-z0-9]+)+", " ", body)
    for m in _NUMBER.finditer(plain):
        d = Decimal(m.group(0)).copy_abs().normalize()
        if d in others and d not in own:
            # (0112-cite16) "+3.4F beyond the 2F fan heat, which is above the delta_thr_f of 3.0":
            # a figure said with another parameter's own words is that parameter's
            near = set(re.findall(r"[a-z]+", plain[max(0, m.start() - 30) : m.end() + 30]))
            if any(
                d in v
                and (w := [x for x in n.split("_") if len(x) > 1 and x not in _PARAM_UNIT_WORDS])
                and set(w) <= near
                for n, v in values.items()
                if n != named[0]
            ):
                continue
            return "uncited-number", [
                f"{m.group(0)}: a cited fact gives it for another parameter, not {named[0]!r}"
            ]
    return "", []


#: (0112-cite10) words that open a condition before a sentence's subject
_CONDITION_LEAD = frozenset("if when assuming provided unless once given".split())


#: the words before a site a sentence says something of ("no leak at site-north"); (#344)
#: "within", "throughout", "inside"
_SITE_PREP = frozenset("on at for across of in within throughout inside".split())


def _site_subject(p: _Parsed, facts: list, vis: str) -> str:
    """(#342) The site a sentence that names no unit says something of: one it opens with ("The
    site has no leak", "ds-x meets daily acceptance", "Overall, site-north is ..."), or one it
    names after "on", "at", "for" or "across" ("No valve leak was found at site-north",
    "There is no fault on ds-x"); or ""."""
    facs = {fc.facility for fc in facts} - {""}
    toks, n = p.toks, len(p.toks)
    x = 0
    # (0112-cite10) a heading's or a list's marks, and a leading condition ("If the trends are
    # right, site-a fails X"), come before the subject
    while x < n and toks[x][0] == "sym":
        x += 1
    if x < n and toks[x][1].lower() in _CONDITION_LEAD:
        comma = next((i for i in range(x, n) if toks[i][1] == ","), None)
        if comma is not None:
            x = comma + 1
    while x < n and (
        toks[x][1].lower() in _SITE_LEAD or toks[x][1].lower() in ("the", "whole", "this")
    ):
        x += 1
    if x < n:
        t = toks[x][1]
        if t.lower() in _SITE_WORDS or (t in p.marks and str(p.marks[t]).lower() in facs):
            return str(p.marks.get(t, t))
    for i in range(1, n):
        t = toks[i][1]
        if toks[i - 1][1].lower() in _SITE_PREP and (
            t in p.marks and str(p.marks[t]).lower() in facs
        ):
            return str(p.marks[t])
        # (#344) "at the site level", "across the whole plant", "site-wide"
        if (
            t.lower() in _SITE_WORDS
            and i >= 2
            and toks[i - 1][1].lower() in ("the", "whole", "entire")
            and (
                toks[i - 2][1].lower() in _SITE_PREP - {"of", "in", "on"}
                or (i >= 3 and toks[i - 3][1].lower() in _SITE_PREP - {"of", "in", "on"})
            )
        ):
            return t
    if any(t[1].lower() in ("site-wide", "sitewide", "plant-wide", "plantwide") for t in toks):
        return "the site"
    return ""


def _plain_problems(vis: str, mine: list, own: list, vocab, num=None) -> tuple:
    """``(reason, why)`` for one sentence (or a part of one) against the facts it cites
    (``mine``, with their ids ``own``), bound to the units it names (#341); ``num``: the facts
    its figures are read against instead (without per_sentence: every fact the text cites)."""
    p = _parse(vis, vocab)
    nf, cl = _bind_units(p, mine, vis)
    if isinstance(cl, _SiteOnly) and own:
        return "unsupported-claim", _claim_problems(p, [], vocab, vis) + [
            f"{cl.site!r}: what it says of the whole site needs a cited fact about the whole "
            "site (one unit's facts say nothing of the others)"
        ]
    why = _number_problems(p, nf if num is None else num, mine if num is None else num)
    why = why or _date_problems(p, mine)
    if why:
        return "uncited-number", why
    if not own:  # without per_sentence, a sentence that cites nothing makes no claim
        return "", []
    kept = [fid for fid, fc in zip(own, mine) if any(fc is g for g in cl)]
    # (0112-cite15) a comparison of two of its own figures that holds settles its "above" or
    # "below": it is not the opposite of a cited fact's "below the trust floor"
    rel, held = _relation_problems(p)
    if held:
        said = {p.toks[k][1].lower() for k in held}
        p.negs = [
            n
            for n in p.negs
            if not (n.kind == "verbal" and set(re.findall(r"[a-z]+", n.raw.lower())) & said)
        ]
        for c in {_POLAR[p.toks[k][1].lower()] for k in held if p.toks[k][1].lower() in _POLAR}:
            at = [k for k, t in enumerate(p.toks) if _POLAR.get(t[1].lower()) == c]
            if set(at) <= held:
                p.polar.discard(c)
                p.polar_aff.discard(c)
    why = _claim_problems(p, cl, vocab, vis, _bound_words(vis, kept, vocab))
    why += _respectively_problems(p, mine) + _label_compare_problems(vis, cl)
    why += _site_problems(p, cl)
    why += _span_problems(vis, cl) + _saving_period_problems(vis, cl)
    why += _coverage_problems(vis, cl, p)
    why += _input_problems(vis, cl)
    why += _order_problems(vis, cl)
    why += rel + _band_problems(vis, cl) + _sign_problems(vis, cl) + _located_problems(vis, cl)
    why += _threshold_problems(vis, cl) + _zone_problems(vis, cl) + _part_negation_problems(vis, cl)
    why += _method_problems(vis, cl, vocab) + _cause_problems(vis, cl)
    why += _declined_problems(vis, cl) + _level_problems(vis, cl)
    why += _one_verdict_problems(vis, cl) + _unit_counts_problems(vis, cl)
    return ("unsupported-claim" if why else ""), why


def _respectively_problems(p: _Parsed, facts: list) -> list:
    """A list of figures said "respectively" that no set reads ("The spans on D1, D2 and D3
    lasted 2.25, 2.75 and 3 hours respectively", #341), with one cited fact for each figure, is
    read in the order of its citations: the i-th figure must be the i-th cited fact's."""
    if p.sets or not any(t[1].lower() == "respectively" for t in p.toks) or len(facts) < 2:
        return []
    fake = _Set("", None, "", "", "", 0, 0, len(p.toks))
    runs = [r for r in _runs(p, fake) if len(r) == len(facts)]
    if not runs:
        return []
    at = {q.at: q for q in p.qty}
    why: list = []
    for run in runs:  # "Spans 1, 2 and 3 lasted 2.25, 2.75 and 3 hours": each list in turn
        for x, fc in zip(run, facts):
            q = at.get(x)
            if q is not None and not _match(q, [fc], q.claim):
                why.append(
                    f"{q.show()}: listed 'respectively', it is not the figure of {fc.id!r}, "
                    "cited in its place"
                )
    return why


def _sentence_problems(vis: str, mine: list, own: list, vocab, num, claims) -> tuple:
    """``(reason, why)`` for one judged sentence: the whole of it, and (#341) each of its parts
    that says something of another unit than the rest -- a contrast ("A passes X while B fails
    it", "Whereas A passes, B fails"), an exclusion ("B, not A, fails", "Unlike A, B fails",
    "Only B fails", "B rather than A"); each part is read against the cited facts about the
    units it names, and an excluded unit's cited facts must not state what it is excluded from.
    A sentence whose parts each cite their own facts is read part by part."""
    parts = _contrast_parts(vis, {u for fc in mine for u in _units(fc)})
    if parts and (getattr(parts, "elided", False) or getattr(parts, "weak", False)):
        # (#342) "A fails X, but B does not": each clause, "B does not fail X" included, with
        # the sentence's facts, read against its own unit's
        why_all: list = []
        reason = ""
        for t in parts:
            r, w = _plain_problems(t, mine, own, vocab, num)
            if r and not reason:
                reason = r
            why_all += w
        return reason, why_all
    if parts and all(extract_cites(t) for t in parts):
        # each part with the facts it cites itself: "Both loggers are at 19.1% [F2][F3], while
        # both AHUs are at 100.0% [F4][F5]" is two claims, not one set of four
        why_all = []
        reason = ""
        for t in parts:
            ids = [c for c in extract_cites(t) if c in own]
            r, w = _plain_problems(t, claims(ids), ids, vocab, num)
            if r and not reason:
                reason = r
            why_all += w
        return reason, why_all
    reason, why = _plain_problems(vis, mine, own, vocab, num)
    if reason or not own:
        return reason, why
    for t in parts:
        r, w = _plain_problems(t, mine, own, vocab, num)
        if r:
            return r, w
    for main, excluded, only in _exclusions(vis, vocab, mine):
        r, w = _plain_problems(main, mine, own, vocab, num)
        if r:
            return r, w
        for name, text in excluded:
            about = [fc for fc in mine if name in _units(fc) or fc.names(name)]
            if not about:
                if not only:
                    return "unsupported-claim", [
                        f"'not {name}': no cited fact is about {name!r} to say it is not so of it"
                    ]
                continue
            # (round 11) what the excluded unit's own cited facts state, not another unit's
            # ("B does not pass X, unlike A": A's "not pass" is not B's fault)
            ids = [fc.id for fc in about]
            r, w = _plain_problems(text, about, ids, vocab, num)
            if not r:
                what = (
                    f"'only': a cited fact states it of {name!r} too"
                    if only
                    else (f"'not {name}': a cited fact states it of {name!r}")
                )
                return "unsupported-claim", [what]
    return "", []


#: (#341) what joins two clauses said of different units: "A passes while B fails", "A fails;
#: B passes", "A fails X, but B passes it"
_CONTRAST_AT = re.compile(
    r"\s*(?:,\s*(?:while|whereas|but|although|though|yet|and|whilst)\s+|\s+(?:while|whereas|"
    r"whilst)\s+|\s*;\s*)",
    re.I,
)
_ELLIPTIC = re.compile(
    r"^\W*(?:and\s+|but\s+)?(?:so|nor|neither)\s+(?:does|do|did|is|are|was|were|has|have|had|can)\b|"
    r"\b(?:does|do|did|is|are|was|were|has|have)\s+(?:too|as\s+well|either|likewise)\b|"
    r"^\W*(?:the\s+)?same\s+(?:goes|is\s+true)\b|"
    r"\bas\s+(?:does|do|did|is|are|was|were|has|have)\b|"
    r"^\W*(?:and\s+|but\s+)?(?:as|like)\s+\S+(?:\s+\S+)?\s+(?:does|do|did|is|are|was|were|has|have)\W*$|"
    r"\b(?:also|too|likewise)\s+(?:does|do|did|is|are|was|were|has|have)\W*$|"
    r"^\W*(?:and\s+|but\s+)?\S+(?:['’]s)?\s+(?:does|do|did|is|are|was|were|has|have)"
    r"(?:\s+(?:too|also|as\s+well|likewise|so))?\W*$",
    re.I,
)
_CONTRAST_LEAD = re.compile(r"^(\W*)(?:whereas|while|whilst|although|though)\s+", re.I)


#: (#342) a clause that denies the one before it of another unit: "..., but B does not"
_ELLIPTIC_NOT = re.compile(
    r"^(?P<lead>(?:and|but|while|whereas|yet)\s+)?(?P<name>[A-Za-z][A-Za-z0-9]*(?:[_\-]+[A-Za-z0-9]+)+|"
    r"\"[^\"]+\")\s+(?P<aux>does|do|did|is|are|was|were|has|have)(?:\s+not|n['’]t)\b"
    r"(?P<tail>\W*(?:\[[^\]]*\]\W*)*)$",
    re.I,
)


class _Parts(list):
    """(#342) A sentence's clauses, ``elided`` when one was a bare "but B does not", ``weak``
    when joined by "and", a comma or a dash (each clause naming its own unit)."""

    elided = False
    weak = False


def _unelide(pieces: list) -> _Parts:
    """(#342) "A fails leaking_valve, but B does not": the second clause as "B does not fail
    leaking_valve", read against B's facts."""
    out = _Parts(pieces)
    for i in range(1, len(out)):
        m = _ELLIPTIC_NOT.match(out[i].strip())
        if m is None:
            continue
        prev = _CITES.sub(" ", out[i - 1]).strip()
        h = re.match(
            r"^\W*(?:[A-Za-z][A-Za-z0-9]*(?:[_\-]+[A-Za-z0-9]+)+|\"[^\"]+\")(?:['’]s)?\s+"
            r"(?P<verb>[A-Za-z]+)\s*(?P<rest>.*?)\W*$",
            prev,
        )
        if h is None:
            continue
        verb, rest, aux = h.group("verb").lower(), h.group("rest"), m.group("aux").lower()
        if verb in ("is", "are", "was", "were"):
            pred = f"{aux} not {rest}"
        elif verb in ("has", "have", "had"):
            pred = f"{aux} not have {rest}"
        else:
            base = re.sub(r"(?:(?<=ss)|(?<=sh)|(?<=ch)|(?<=x))es$|s$|ed$", "", verb)
            pred = f"{aux} not {base} {rest}"
        out[i] = f"{m.group('name')} {pred.strip()}{m.group('tail')}"
        out.elided = True
    return out


def _contrast_parts(vis: str, units=None) -> list:
    """The parts of a sentence that say something of different units, or that each cite their
    own facts (#341): "A passes X while B fails it" is "A passes X" and "B fails it"; "Whereas A
    passes, B fails X" is "A passes" and "B fails X"; [] when it is one claim. Each part must
    have a verb; two parts that name no unit are kept apart only where each cites a fact."""
    body = vis
    if "|" in body:
        return []  # a table row's cells are read with its header
    lead = _CONTRAST_LEAD.match(body)
    pieces: list = []
    if lead:
        rest = body[lead.end() :]
        depth, cut = 0, -1
        for i, ch in enumerate(rest):
            depth += ch in "([" and 1 or (-1 if ch in ")]" else 0)
            if ch == "," and depth == 0:
                cut = i
                break
        if cut < 0:
            return []
        pieces = [rest[:cut], rest[cut + 1 :]]
    else:
        at, depth = 0, 0
        spans = []
        for m in _CONTRAST_AT.finditer(body):
            seg = body[at : m.start()]
            if seg.count("(") != seg.count(")") or seg.count('"') % 2:
                continue
            spans.append((at, m.start()))
            at = m.end()
        if not spans:
            return _weak_parts(body, units or set())
        spans.append((at, len(body)))
        pieces = [body[a:b] for a, b in spans]
    pieces = _unelide([x.strip() for x in pieces if x.strip()])
    if len(pieces) < 2 or any(_ELLIPTIC.search(_CITES.sub(" ", x)) for x in pieces):
        return []  # "..., and so does AHU-2's": one claim said of both
    names = []
    for x in pieces:
        words = re.findall(r"[A-Za-z][A-Za-z'’-]*", _CITES.sub(" ", x))
        if not any(_clause_verb(w.lower()) for w in words[1:] + words[:1]):
            return []  # "AHU-1, AHU-2 and AHU-3 fail": no verb in a part, one set
        found = set(re.findall(r"\b[A-Za-z][A-Za-z0-9]*(?:[_\-]+[A-Za-z0-9]+)+\b|\"[^\"]+\"", x))
        if units:  # (#342) the units' names only: a point named in both ("oa_damper") is no unit
            found = {n for n in found if n.strip('"').lower() in units} or found
        names.append(found)
    cited = all(extract_cites(x) for x in pieces)
    if cited or getattr(pieces, "elided", False):
        return pieces
    if all(names) and all(not (a & b) for i, a in enumerate(names) for b in names[i + 1 :]):
        out = _Parts(pieces)
        out.elided = getattr(pieces, "elided", False)
        # (#342) each clause naming a unit of its own is read on its own
        out.weak = bool(units) and all(
            {n.strip('"').lower() for n in ns} & set(units) for ns in names
        )
        return out
    return []


#: (#342) the weaker joiners of two clauses about different units: "A fails and B passes", "A
#: fails, B passes", "A fails -- B passes"
_WEAK_AT = re.compile(r"\s+and\s+|\s*,\s*(?:and\s+)?|\s+-{1,2}\s+|\s*[—–]\s*")
_NP_JOIN = frozenset("and or the a an both also plus".split())
_UNIT_NAME = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:[_\-]+[A-Za-z0-9]+)+\b|\"[^\"]+\"")


def _weak_parts(body: str, units=frozenset()) -> list:
    """(#342) The clauses of a sentence joined by "and", a comma or a dash that each name a
    different unit and have a verb ("A fails leaking_valve and B passes"); a piece with no verb
    or no name of its own goes with the clause before it ("A fails and has a trust of 0.66", "A
    and B fail"); [] when fewer than two such clauses remain."""
    cut, at = [], 0
    for m in _WEAK_AT.finditer(body):
        seg = body[at : m.start()]
        if (
            seg.count("(") != seg.count(")")
            or seg.count('"') % 2
            or seg.count("[") != seg.count("]")
        ):
            continue
        cut.append((at, m.start()))
        at = m.end()
    if not cut:
        return []
    cut.append((at, len(body)))
    groups: list = []  # [start, end, names] of each clause with a verb and a name of its own
    pending: list = []  # pieces before the next such clause: names, or a lead-in
    for a, b in cut:
        x = body[a:b].strip()
        if not x:
            continue
        bare = _CITES.sub(" ", x)
        names = {
            n for n in _UNIT_NAME.findall(bare) if '"' in n or "_" in n or re.search(r"\d", n)
        }  # an id or a quoted name; not "fan-on"
        unit_names = {n for n in names if n.strip('"').lower() in units}

        def unname(m, ns=names) -> str:
            return " " if m.group(0) in ns else m.group(0)

        words = re.findall(r"[A-Za-z][A-Za-z'’-]*", _UNIT_NAME.sub(unname, bare))
        verb = any(_clause_verb(w.lower()) for w in words)
        if verb and unit_names:
            if pending:
                a = pending[0][0]
                unit_names |= set().union(*(n for _a, n in pending))
                pending = []
            groups.append([a, b, unit_names])
        elif groups and not (unit_names and not {w.lower() for w in words} - _NP_JOIN):
            groups[-1][1] = b  # "..., with a 86% leak", "and has a trust of 0.66"
            groups[-1][2] |= unit_names
        else:
            pending.append((a, unit_names))  # "A, B and C fail", "Of the two AHUs, A fails"
    if pending and groups:
        groups[-1][1] = len(body)
    groups = [(body[a:b].strip(), n) for a, b, n in groups]
    pieces = groups
    if len(pieces) < 2:
        return []
    texts = _unelide([x for x, _n in pieces])
    pieces = list(zip(texts, [n for _x, n in pieces]))
    if any(not n for _x, n in pieces):
        return []
    if any(a & b for i, (_x, a) in enumerate(pieces) for _y, b in pieces[i + 1 :]):
        return []
    if any(_ELLIPTIC.search(_CITES.sub(" ", x)) for x, _n in pieces):
        return []
    out = _Parts(x for x, _n in pieces)
    out.elided = texts.elided
    out.weak = True
    return out


#: (#341) the words that set a unit apart from what the rest of a sentence says
_ONLY_LEAD = re.compile(r"^(\W*)(?:only|just|solely|it\s+is\s+only)\s+(?=QQNAME)", re.I)
_EXCLUDE = (
    # "B, not A, fails", "B -- not A -- fails", "B (not A) fails", "It is B, not A, that fails"
    re.compile(
        r"(?P<x>QQNAME[a-z]+)\s*(?:,|--|—|–|\()\s*(?:and\s+|but\s+)?not\s+(?P<y>QQNAME[a-z]+(?:\s*(?:,|and|or|nor)\s*QQNAME[a-z]+)*)\s*(?:,|--|—|–|\))\s*(?:that\s+|which\s+|who\s+)?",
        re.I,
    ),
    # (#342) "A's oa_damper, not B's, is suspect", "The A heat valve, and not the B one, is flat"
    re.compile(
        r"(?P<x>QQNAME[a-z]+)(?P<keep>(?:\s*['’]s)?\s+[A-Za-z_][\w\s-]{0,50}?)\s*(?:,|--|—|–|\()\s*"
        r"(?:and\s+|but\s+)?not\s+(?:the\s+|that\s+of\s+)?(?P<y>QQNAME[a-z]+)(?:\s*['’]s|\s+one)?\s*"
        r"(?:,|--|—|–|\))\s*",
        re.I,
    ),
    # "B but not A fails", "B and not A fails", "B rather than A", "B instead of A", "B unlike A"
    re.compile(
        r"(?P<x>QQNAME[a-z]+)\s*,?\s+(?:but\s+not|and\s+not|rather\s+than|instead\s+of|unlike|"
        r"as\s+opposed\s+to|in\s+contrast\s+to)\s+(?P<y>QQNAME[a-z]+(?:\s*(?:,|and|or|nor)\s*QQNAME[a-z]+)*)\s*,?\s*",
        re.I,
    ),
)
#: (#342) a unit set apart at the end ("B fails, unlike A", "B fails (not A)", "B fails, but not
#: A", "B fails, as opposed to A") or at the start ("Not A but B fails")
_EXCLUDE_TAIL = re.compile(
    r"\s*(?:,|--|—|–|\()\s*(?:but\s+not|and\s+not|not|unlike|as\s+opposed\s+to|in\s+contrast\s+to|"
    r"rather\s+than|instead\s+of|contrary\s+to|unlike\s+on)\s+(?P<y>QQNAME[a-z]+(?:['’]s)?(?:\s*(?:,|and|or|nor)\s*"
    r"QQNAME[a-z]+(?:['’]s)?)*)\s*\)?\s*[.!?]?\s*$",
    re.I,
)
_EXCLUDE_NOT_BUT = re.compile(
    r"^(?P<pre>\W*)not\s+(?P<y>QQNAME[a-z]+(?:\s*(?:,|and|or|nor)\s*QQNAME[a-z]+)*)\s*,?\s+but\s+(?=QQNAME)",
    re.I,
)
_EXCLUDE_LEAD = re.compile(
    r"^(?P<pre>\W*)(?:unlike|in\s+contrast\s+to|contrary\s+to|as\s+opposed\s+to|except\s+for|"
    r"apart\s+from)\s+(?P<y>QQNAME[a-z]+(?:\s*(?:,|and|or|nor)\s*QQNAME[a-z]+)*)\s*,\s*",
    re.I,
)


def _exclusions(vis: str, vocab, facts: list) -> list:
    """The units a sentence sets apart from what it says (#341), as ``(main, [(name, text)],
    only)``: ``main`` the sentence said of the others alone, and for each unit set apart the
    sentence said of it (its cited facts must not state that); ``only`` for "Only B fails" and
    "B alone fails", where every other unit a cited fact is about is set apart."""
    p = _parse(vis, vocab)
    s = p.masked
    if "QQNAME" not in s:
        return []
    out = []

    def said_of(main_masked: str, x_tok: str, name: str) -> str:
        t = _unmask(main_masked.replace(x_tok, "\x00", 1), p.marks)
        return t.replace("\x00", f'"{name}"')

    for rx in _EXCLUDE:
        m = rx.search(s)
        if m is None:
            continue
        x_tok = m.group("x")
        ys = re.findall(r"QQNAME[a-z]+", m.group("y"))
        main = s[: m.start()] + x_tok + (m.groupdict().get("keep") or "") + " " + s[m.end() :]
        main = re.sub(r"^\W*it\s+is\s+", "", main, flags=re.I)
        ex = [(str(p.marks[y]).lower(), said_of(main, x_tok, str(p.marks[y]))) for y in ys]
        out.append((_unmask(main, p.marks), ex, False))
        return out
    m = _EXCLUDE_TAIL.search(s)
    if m is not None:
        main = s[: m.start()]
        x = re.search(r"QQNAME[a-z]+", main)
        if x is not None:
            ys = re.findall(r"QQNAME[a-z]+", m.group("y"))
            ex = [(str(p.marks[y]).lower(), said_of(main, x.group(0), str(p.marks[y]))) for y in ys]
            return [(_unmask(main, p.marks), ex, False)]
    m = _EXCLUDE_NOT_BUT.match(s)
    if m is not None:
        main = m.group("pre") + s[m.end() :]
        x = re.search(r"QQNAME[a-z]+", main)
        if x is not None:
            ys = re.findall(r"QQNAME[a-z]+", m.group("y"))
            ex = [(str(p.marks[y]).lower(), said_of(main, x.group(0), str(p.marks[y]))) for y in ys]
            return [(_unmask(main, p.marks), ex, False)]
    m = _EXCLUDE_LEAD.match(s)
    if m is not None:
        main = m.group("pre") + s[m.end() :]
        x = re.search(r"QQNAME[a-z]+", main)
        if x is not None:
            ys = re.findall(r"QQNAME[a-z]+", m.group("y"))
            if s[m.start() :].lower().lstrip(" (\"'*_").startswith(("except", "apart")):
                return []  # "Except for B, all AHUs fail": the set's check reads it
            ex = [(str(p.marks[y]).lower(), said_of(main, x.group(0), str(p.marks[y]))) for y in ys]
            return [(_unmask(main, p.marks), ex, False)]
    only = _ONLY_LEAD.match(s)
    alone = re.search(r"(QQNAME[a-z]+)\s+(?:alone|only|by\s+itself|on\s+its\s+own)\b", s)
    first = re.match(r"QQNAME[a-z]+", s[only.end() :]) if only else None
    if first is not None or alone is not None:
        if only is not None and first is not None:
            main = only.group(1) + s[only.end() :]
            x_tok = first.group(0)
        else:
            assert alone is not None
            x_tok = alone.group(1)
            main = s[: alone.start()] + x_tok + s[alone.end() :]
        named = {str(v).lower() for v in p.marks.values()}
        others = sorted({u for fc in facts for u in _units(fc)} - named)
        ex = [(u, said_of(main, x_tok, u)) for u in others]
        out.append((_unmask(main, p.marks), ex, True))
    return out


#: (#344) two counted labels compared: "more points are suspect than trusted", "fewer points
#: are trusted than suspect", "more results were faults than ok"
_LABEL_COMPARE = re.compile(
    r"\b(more|fewer|less)\b[^.;:]{0,60}?\b(?:are|were|is|was|came\s+back|returned)\s+(?:as\s+)?"
    r"([A-Za-z]+)\s+than\s+(?:are\s+|were\s+|is\s+|was\s+)?([A-Za-z]+)\b",
    re.I,
)


def _label_compare_problems(vis: str, facts: list) -> list:
    """(#344) Two labels a cited fact counts, compared ("more points are suspect than trusted"
    against "9 trusted, 2 suspect"): the comparison holds by its counts."""
    out: list = []
    for m in _LABEL_COMPARE.finditer(_CITES.sub(" ", vis)):
        la, lb = (_FAMILY.get(w.lower()) for w in (m.group(2), m.group(3)))
        if not la or not lb or la == lb or la[0] != lb[0]:
            continue
        for fc in facts:
            got = {x[2]: x[3] for x in fc.parts if x[1] == la[0]}
            if la[1] in got and lb[1] in got:
                more = m.group(1).lower() == "more"
                a_, b_ = got[la[1]], got[lb[1]]
                if not (a_ > b_ if more else a_ < b_):
                    out.append(
                        f"{' '.join(m.group(0).split())!r}: the cited fact counts "
                        f"{a_:f} {la[1]} and {b_:f} {lb[1]}"
                    )
                break
    return out


def _site_problems(p: _Parsed, facts: list) -> list:
    """A verdict said of a whole site ("The site is healthy", "ds-x is ok", "Overall, the plant
    passes") needs every verdict a cited fact counts to be it (#341): "1 fault, 2 warn ... 3 ok"
    makes "the site is healthy" fail."""
    what, said = _site_verdict(p, facts)
    counts = [x for fc in facts for x in fc.parts if x[1] == "verdict"]
    if not said:
        return []
    if not counts:
        # "The site is healthy" citing one unit's ok and another's fault: a whole site's verdict
        # is a count of its results, which no cited fact gives (#341)
        return [f"{what!r} is {said}: no cited fact counts the site's results to say so"]
    others = sorted({(x[2], x[3]) for x in counts if x[2] != said and x[3] > 0})
    if not others:
        return []
    given = ", ".join(f"{v:f} {lab}" for lab, v in others)
    return [f"{what!r} is {said}: a cited fact counts {given}: not every result is {said}"]


#: (#342) a unit's id as an engineer may write it: "AHU 1", "AHU–1", "AHU - 1", "AHU #1", "AHU
#: No. 1", "AHU-01", "Air handler 1", "air handling unit 1" for "AHU-1"
_UNIT_ID = re.compile(r"^([A-Za-z]+)[\s_\-–—]?0*(\d{1,4})$")
_UNIT_WORDS = {
    "ahu": r"air[\s-]?handl(?:er|ing[\s-]+unit)s?",
    "rtu": r"roof[\s-]?top[\s-]+units?",
    "fcu": r"fan[\s-]?coil(?:[\s-]+units?)?",
    "vav": r"vav[\s-]+box(?:es)?",
    "ch": r"chillers?",
    "blr": r"boilers?",
    "b": r"boilers?",
    "ct": r"cooling[\s-]+towers?",
}


def _spell_rules(vis: str, facts: list) -> str:
    """(#344) ``vis`` with each rule a cited fact names, written with spaces or hyphens for its
    underscores ("leaking valve", "Supply-air control"), written as the rule's id, so it is read
    as that rule ("AHU-1 passes leaking valve" against its leaking_valve fault)."""
    rules = {
        r
        for fc in facts
        for r in ({str(getattr(fc, "rule", "") or "")} | set(fc.claims.rules))
        if r and "_" in r and re.fullmatch(r"[a-z]+(?:_[a-z0-9]+)+", r)
    }
    for r in sorted(rules, key=len, reverse=True):
        words = r"[\s-]+".join(re.escape(x) for x in r.split("_"))
        # only as a rule's name: after a verdict ("passes leaking valve", "warns on supply air
        # control") or before "rule", "check", "result" ("the leaking valve rule"); "has a
        # leaking valve" says a leak, not the rule
        vis = re.sub(
            rf"(\b(?:{_RV_WORD})\s+(?:on\s+|for\s+|in\s+)?(?:the\s+)?){words}(?![\w-])",
            rf"\1{r}",
            vis,
            flags=re.I,
        )
        vis = re.sub(
            rf"(?<![\w-]){words}(?=\s+(?:rule|check|result|finding|test)s?\b)", r, vis, flags=re.I
        )
    return vis


def _unit_spellings(names) -> list:
    """(#342) For each family of unit ids among ``names`` ("AHU-1", "AHU-2"), a pattern of its
    spellings and the ids each number names: ``[(pattern, prefix, {number: {id, ...}})]``."""
    fam: dict = {}
    for n in names:
        m = _UNIT_ID.match(str(n))
        if m is not None:
            fam.setdefault(m.group(1).lower(), {}).setdefault(int(m.group(2)), set()).add(str(n))
    out = []
    for prefix, ids in fam.items():
        alts = [re.escape(prefix)] + ([_UNIT_WORDS[prefix]] if prefix in _UNIT_WORDS else [])
        rx = re.compile(
            rf"(?<![A-Za-z0-9_\-])(?:{'|'.join(alts)})(?:\s*(?:[-–—_]|#|no\.?)\s*|\s*)0*(\d{{1,4}})"
            r"(?![\d.,]\d|[A-Za-z0-9_]|-[A-Za-z0-9])",
            re.I,
        )
        out.append((rx, prefix, ids))
    return out


def _spell_units(vis: str, spellings: list) -> tuple:
    """(#342) ``vis`` with each unit id written another way ("AHU 1", "AHU–1", "Air handler 1")
    written as the cited facts write it, when only one of their ids has that number; ``(text,
    ambiguous)``: a spelling more than one id could be stays and is listed (it fails closed),
    and one no cited fact's id has is written as an id ("AHU-3"), which no cited fact names."""
    amb: list = []
    if not spellings:
        return vis, amb
    masked = _CITES.sub(lambda m: "\x00" * len(m.group(0)), vis)
    out, at = [], 0
    hits = []
    for rx, prefix, ids in spellings:
        hits += [(m, prefix, ids) for m in rx.finditer(masked)]
    hits.sort(key=lambda h: h[0].start())
    for m, prefix, ids in hits:
        if m.start() < at:
            continue
        said = m.group(0)
        if re.fullmatch(r"(?:19|20)\d\d", m.group(1)):
            continue  # (round 11) "Meter 2016 baseline": a year, never a unit's number
        got = ids.get(int(m.group(1)), set())
        if said.lower() in {g.lower() for g in got}:
            continue
        if len(got) == 1:
            new = next(iter(got))
        elif got:
            amb.append((said, sorted(got)))
            continue
        else:
            new = f"{prefix.upper()}-{int(m.group(1))}"
        out.append(vis[at : m.start()] + new)
        at = m.end()
    out.append(vis[at:])
    return "".join(out), amb


# --------------------------------------------------------------------------- session names
# 0112-cite10: a name a sentence gives that no fact of the session gave -- a dataset, site or
# unit written as a slug ("irish-ahu"), a rule -- fails closed, whatever the sentence cites; and
# a sentence that says a rule's caveat, a masked sample or a skipped rule cites a fact that says
# so (the session issues them as facts: caveat, finding_labels, skipped_rules).

#: the facts that sum up a rule run without naming its rules: a rule named with them must be
#: named by a cited fact
_RUN_KINDS = frozenset({"rule_run", "skipped_rules"})
#: a slug-shaped token: words joined by hyphens ("irish-ahu", "site-north", "AHU-3")
_SLUG = re.compile(r"(?<![\w@.\-])[A-Za-z][A-Za-z0-9]*(?:-[A-Za-z0-9]+)+(?![\w\-])")
#: a token of a name in a fact: a slug or an identifier ("AHU__sat_bias", "condenser_bypass_leak")
_NAME_TOKEN = re.compile(r"[A-Za-z0-9]+(?:[_\-]+[A-Za-z0-9]+)+")
#: the words of a slug that make it a unit's, site's or dataset's name ("irish-ahu",
#: "site-south", "ds-bldg") when another of its words is none of these nor a generic word
_CLASS_WORDS = frozenset(
    "ahu ahus rtu rtus vav vavs fcu fcus doas mau chiller chillers boiler boilers plant meter "
    "meters logger loggers bldg site sites ds".split()
)
_GENERIC_PARTS = frozenset(
    "wide level side based only specific like type style mounted served fed wise related scale "
    "multi single per non all cross by in on off up out over under the a an of to and or no box "
    "boxes unit units fan fans coil coils valve valves damper dampers loop loops supply return "
    "air water hot chilled cold heating cooling data trend trends sensor sensors point points "
    "zone zones room rooms floor roof wall side level hw chw hhw oa sa ra ma dx co2 g36 vfd "
    "pump pumps tower towers condenser evaporator primary secondary main sub lead lag standby "
    "backup new old first second third one two three four duct handheld "
    "portable reference test spare".split()
)


def _issued_names(facts) -> set:
    """The names the ``facts`` (dicts or :class:`~camber.agent.context.Fact`) give, lower case:
    every slug and identifier in their texts and string fields, and each name field whole (an
    equipment, a facility, a rule, a role) -- what a session's facts have named."""
    out: set = set()
    for f in facts or ():
        if isinstance(f, dict):
            text, data = f.get("text", ""), f
        elif f is not None:
            text, data = getattr(f, "text", ""), getattr(f, "data", None) or {}
            out.add(str(getattr(f, "equip", "") or "").lower())
        else:
            continue
        strings = [str(text or "")]
        _all_strings(data, strings)
        for st in strings:
            low = _fold(st).lower()
            out.update(m.group(0) for m in _NAME_TOKEN.finditer(low))
        for key in ("equip", "facility_id", "rule", "role", "finding_id", "meter"):
            v = data.get(key) if isinstance(data, dict) else None
            if isinstance(v, str):
                out.add(" ".join(v.split()).lower())
    out.discard("")
    return out


def _all_strings(data, out: list, depth: int = 0) -> None:
    if depth > 8:
        return
    if isinstance(data, dict):
        for k, v in data.items():
            if k != "text":
                _all_strings(v, out, depth + 1)
    elif isinstance(data, (list, tuple)):
        for v in data:
            _all_strings(v, out, depth + 1)
    elif isinstance(data, str):
        out.append(data)


def _slug_named(tok: str) -> bool:
    """Whether a slug reads as the name of a unit, site or dataset ("irish-ahu"): one of its
    words is a class word and another is neither that nor a generic word ("site-wide", "AHU-level"
    and "chw-plant" are no names)."""
    parts = tok.lower().split("-")
    return any(p in _CLASS_WORDS for p in parts) and any(
        p not in _CLASS_WORDS and p not in _GENERIC_PARTS and not p.isdigit() for p in parts
    )


#: the words of a note and what a cited fact must say for them (0112-cite10)
_NOTE_WORDS = (
    (re.compile(r"\bcaveats?\b", re.I), "caveat", "a rule's caveat"),
    (re.compile(r"\bmasked\b", re.I), "mask", "masked samples"),
    (re.compile(r"\bskipped\b", re.I), "skip", "a skipped rule"),
)
#: what hedges a clause: a caveat that hedges ("can read as a heating leak", "could not be
#: ruled out") supports only a sentence that hedges too, or says it is the caveat
_HEDGE = (
    r"may|might|could|can|cannot|can['’]t|possibly|possible|perhaps|unless|if|whether|"
    r"ruled\s+out|rule\s+out|uncertain|assum\w*"
)
_FACT_HEDGED = re.compile(rf"\b(?:{_HEDGE})\b", re.I)
_HEDGED = re.compile(rf"\b(?:caveats?|cautions?|warns?|notes?|{_HEDGE})\b", re.I)


#: what scopes a sentence to some units without naming them: a pronoun or determiner that
#: points back ("its caveat", "these boxes"), or a part ("some", "a few", "3 VAV boxes")
_SCOPED = re.compile(r"\b(?:its|their|these|those|them|each|some|several|few|certain)\b", re.I)
#: "3 VAV boxes", "three of the boxes": a count of the units, read against the caveat's
_SCOPED_N = re.compile(
    r"\b(\d+|two|three|four|five|six|seven|eight|nine|ten)\s+(?:of\s+(?:the\s+)?)?[a-z]", re.I
)
_N_WORDS = {w: i for i, w in enumerate("two three four five six seven eight nine ten".split(), 2)}


def _caveat_scope(body: str, mine: list) -> list:
    """(0112-cite13) A caveat a rule gave for some of its results (``part_of``: the rule's
    results, the units it names) is about those units, not the rule as a whole: a sentence
    citing only such caveats that states it (not one that reports the caveat, "the caveat
    says", or hedges) must name one of their units, or scope itself to some ("its", "these",
    "3 VAV boxes"); "Reheat penalty: not evaluated" citing a caveat of 3 of 145 results says
    it of the whole rule."""
    parts = [fc for fc in mine if getattr(fc, "part_of", None)]
    if not parts or len(parts) != len(mine) or _HEDGED.search(body):
        return []  # "the rule's caveat says ...", "can read as a leak": the caveat, reported
    low = body.lower()
    for fc in parts:
        of, units = fc.part_of
        if any(u.lower() in low or u.lower().replace("_", " ") in low for u in units):
            return []
    if _SCOPED.search(body):
        return []
    said = {
        int(n) if n.isdigit() else _N_WORDS[n.lower()]
        for n in _SCOPED_N.findall(body)
        if n.isdigit() or n.lower() in _N_WORDS
    }
    if any(len(fc.part_of[1]) > 1 and len(fc.part_of[1]) in said for fc in parts):
        return []
    fc = parts[0]
    of, units = fc.part_of
    listed = ", ".join(units[:3]) + (f" and {len(units) - 3} more" if len(units) > 3 else "")
    return [
        f"the cited caveat is given for {len(units)} of its rule's {of} results ({listed}), "
        "not the whole rule: name the units it is for"
    ]


def _session_problems(vis: str, mine: list, vocab, issued) -> tuple:
    """(0112-cite10) ``(reason, why)``: a name the sentence gives that no fact of the session
    gave (a slug naming a unit, site or dataset, or a rule); a caveat, masked samples or a
    skipped rule said with no cited fact that says so; a sentence citing only caveats that
    states as a finding what a caveat hedges."""
    body = _CITES.sub(" ", vis)
    known = set(vocab.names) | set(vocab.terms) | set(vocab.aliases.values())
    why = []
    for m in _SLUG.finditer(body):
        tok = m.group(0).lower()
        if tok in issued or tok in known or not (_slug_named(tok) or _UNIT_ID.fullmatch(tok)):
            continue
        spaced = tok.replace("-", " ")
        if any(spaced in fc.hay for fc in mine):  # "duct-logger" of a fact's "duct logger"
            continue
        why.append(f"{m.group(0)!r}: no fact of this session names it")
    for r in sorted(_parse(vis, vocab).rules):
        if r not in issued:
            why.append(f"rule {r!r}: no fact of this session names it")
    if why:
        return "unsupported-claim", list(dict.fromkeys(why))
    if not mine:
        return "", []
    for rx, stem, what in _NOTE_WORDS:
        hit = rx.search(body)
        if hit and not any(stem in fc.said or fc.kind == stem for fc in mine):
            return "unsupported-claim", [
                f"{hit.group(0)!r}: no cited fact states {what}; cite the fact of "
                "the result that does"
            ]
    scoped = _caveat_scope(body, mine)
    if scoped:
        return "unsupported-claim", scoped
    if (
        all(fc.kind == "caveat" for fc in mine)
        and any(_FACT_HEDGED.search(fc.said) for fc in mine)
        and not _HEDGED.search(body)
    ):
        return "unsupported-claim", [
            "the cited caveat hedges what it says: say it is the rule's caveat, or hedge it as "
            "the caveat does, rather than state it as a finding"
        ]
    return "", []


@dataclass
class _Judged:
    """One judged sentence: its span of the text, the ids it cites and the first check it fails
    (``reason`` empty: supported) with what did not match (``why``)."""

    start: int
    end: int
    text: str
    cited: list  # known ids it cites (visible citations only)
    unknown: list  # ids it cites that are not in the context
    #: "" | "uncited-sentence" | "uncited-number" | "unsupported-claim" | "not-judged"
    reason: str
    why: list
    #: (a not-judged heading's) what verified_text shows in its place (:data:`_NOT_CHECKED`)
    mark: str = ""


def _judge(
    text: str,
    context,
    *,
    per_sentence: bool = False,
    notices=(),
    aliases=None,
    terms=(),
    rules=(),
    issued=None,
    unread=False,
    peers=(),
) -> list:
    """Every judged sentence of ``text`` against ``context``'s facts, as :class:`_Judged`, in
    order (headings and known notices are not judged; see the module doc). ``aliases`` maps a
    facility's registry name (or id) to its id, ``terms`` are rule, tool and field names (never
    an equipment), ``rules`` the rule names among them (#328). ``issued``: the names every fact
    of the session gave (:func:`_issued_names`; by default those of ``context``'s facts), so a
    name no fact gave fails closed (0112-cite10). ``unread`` (check_citations): each heading or
    label that could state something and is not read is listed too, with the reason
    ``not-judged`` (a not-judged unit is never a pass); without it they are skipped.
    ``peers`` (0112-cite17): the session's other facts of the cited facts' sets (a rule's other
    findings on that facility), which a sentence ranking a cited fact among them is read
    against."""
    text = text or ""
    all_ids = set(context.ids())
    vocab = _Vocab(_known_names(context), aliases, terms, rules)
    fact_vocab = _Vocab(_known_names(context), None, terms, rules)
    cache: dict = {}

    def claims(ids):
        for fid in ids:
            if fid not in cache:
                cache[fid] = _FactClaims(context.by_id(fid), fact_vocab)
        return [cache[fid] for fid in ids]

    text_cited = [c for c in extract_cites(_visible(text)) if c in all_ids]
    # a fact's own text, cited with its id, is the server's words (#328 follow-up)
    quotes = {}
    for fid in set(extract_cites(text)) & all_ids:  # only the facts the text cites
        rx = _quoted_rx(getattr(context.by_id(fid), "text", ""))
        if rx is not None:
            quotes[fid] = rx
    out = []
    if issued is None:
        issued = _issued_names(context.by_id(i) for i in context.ids())
    # (0112-cite10) the unit ids of the whole session too: "AHU 3" is AHU-3 when a fact named
    # AHU-1, even one that names it only in its text
    spellings = _unit_spellings(
        set(_known_names(context)) | {n for n in issued if _UNIT_ID.match(n)}
    )
    for seg in _segments(text, notices, quotes):
        if seg.kind == "unread" and unread:
            out.append(_unread(text, seg))
            continue
        if seg.kind not in ("sentence", "quote"):
            continue
        sent = text[seg.start : seg.end]
        vis = _visible(sent)
        if seg.header:
            vis = _table_text(vis, seg.header)
        if seg.table_cites:  # a header row's claim, with its rows' citations
            cells = [c.strip() for c in vis.strip().strip("|").split("|")]
            # (round 11) a column that asks states nothing: its rows' answers say it
            cells = [c for c in cells if c and not c.endswith("?")]
            vis = " ".join(cells) + " " + "".join(f"[{c}]" for c in seg.table_cites)
        amb: list = []
        if seg.kind == "sentence":
            vis, amb = _spell_units(vis, spellings)  # (#342) "AHU 1", "Air handler 1": AHU-1
        cites = extract_cites(vis)
        own = [c for c in cites if c in all_ids]
        unknown = [c for c in cites if c not in all_ids]
        if seg.kind == "sentence" and own:
            vis = _spell_rules(vis, claims(own))  # (#344) "leaking valve": leaking_valve
        reason, why = "", []
        # (a fact's own text quoted is the server's words: check_citations' own result included)
        # (#342) every sentence, cited or not: a claim of checking is never supported
        checked = "" if seg.kind == "quote" else _checking_claim(vis, claims(own))
        if checked:
            # (#341) a sentence that says the text, or a part of it, was checked: whatever it
            # cites, only check_citations' own result says what it checked
            reason = "unsupported-claim"
            why = [
                f"{checked!r}: it says the text, or a part of it, was checked; only "
                "check_citations' own result says what it checked (and only of the text passed "
                "to it), so this is never supported (#342: nor is a check, verification or "
                "support claimed for what it states that no cited fact states)"
            ]
        elif seg.kind == "quote":
            pass  # supported: it says what the fact it cites says, word for word
        elif per_sentence and not own:
            reason, why = "uncited-sentence", ["it cites no known fact"]
        elif amb:
            reason = "unsupported-claim"
            why = [
                f"{said!r}: it could name {' or '.join(ids)}; write the id as a cited fact does"
                for said, ids in amb
            ]
        else:
            mine = claims(own)
            num = None if per_sentence else claims(text_cited)
            reason, why = _sentence_problems(vis, mine, own, vocab, num, claims)
            if not reason:  # 0112-cite16: a count bound to the table or list next to it
                why = _deictic_problems(text, seg.start, seg.end, vis)
                reason = "unsupported-claim" if why else ""
            if not reason and own:  # 0112-cite17: a dependence said of a set of results
                why = _set_depends_problems(text, seg.start, seg.end, vis, mine)
                reason = "unsupported-claim" if why else ""
            if not reason and own and peers:  # 0112-cite17: a cited fact ranked in its set
                why = _ranked_problems(vis, [context.by_id(i) for i in own], peers)
                reason = "unsupported-claim" if why else ""
            if not reason and own:  # 0112-cite10: a name no fact of the session gave; a note
                reason, why = _session_problems(vis, mine, vocab, issued)
            if not reason and own:  # 0112-cite10: a parameter's figure is that parameter's
                reason, why = _param_problems(vis, mine)
            if not reason and own:  # round 11: a leak said of a unit is a leaking_valve one
                reason, why = _leak_problems(vis, mine)
            if not reason:  # round 11: one clause per unit (C=split) is the default
                reason, why = _proto_c(vis, mine, own, vocab, num, context, claims)
            if not reason and _proto("A"):
                echo = mine if own else claims(text_cited)
                reason, why = _proto_a(vis, vocab, echo)
        out.append(_Judged(seg.start, seg.end, sent, own, unknown, reason, why))
    return out


#: (0112-cite16) a count bound to the list or table next to it: "These are the 8 faults",
#: "those 3 points", "the 7 findings above", "the following 4 rules", "the table below lists 5"
_NUM_WORD = (
    r"(?:\d+|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|twenty)"
)
_DEICTIC = re.compile(
    rf"\b(?P<dem>these|those)\s+(?:are|were)\s+(?:all\s+)?(?:the\s+)?(?P<n1>{_NUM_WORD})\b"
    rf"|\b(?P<dem2>these|those|the\s+following|the\s+above)\s+(?P<n2>{_NUM_WORD})\b"
    rf"|\bthe\s+(?P<n3>{_NUM_WORD})\s+(?:[a-z][\w-]*\s+){{0,2}}?(?P<where>above|below|listed\s+"
    r"(?:above|below)|shown\s+(?:above|below))\b"
    r"|\b(?:the\s+)?(?:table|list)\s+(?P<where2>above|below)\s+(?:lists|shows|has|gives|holds|"
    rf"contains|covers)\s+(?:all\s+)?(?:the\s+)?(?P<n4>{_NUM_WORD})\b",
    re.I,
)
_LIST_LINE = re.compile(r"\s*(?:[-*•+]|\d{1,3}[.)])\s+\S")
#: the items a list or table can hold (not a measure: "those 106 hours")
_DEICTIC_NOUN = re.compile(
    r"\b(?:faults?|warns?|warnings?|findings?|results?|rules?|checks?|issues?|items?|rows?|"
    r"points?|units?|equipment|zones?|boxes|vavs?|ahus?|plants?|chillers?|boilers?|meters?|"
    r"sensors?|actions?|steps?|recommendations?|measures?|problems?|datasets?|facilities|"
    r"buildings?|spans?|gaps?|savings?|caveats?|oks?|passes)\b",
    re.I,
)


def _block_items(lines: list) -> int:
    """The items of a block of lines: a markdown table's body rows (its header and rule row
    left out) or a list's items; 0 when the lines are neither."""
    if lines and all(ln.lstrip().startswith("|") for ln in lines):
        rule = [i for i, ln in enumerate(lines) if _TABLE_RULE.fullmatch(ln.strip())]
        return len(lines) - (rule[0] + 1) if rule else len(lines)
    if lines and all(_LIST_LINE.match(ln) or ln.startswith((" ", "\t")) for ln in lines):
        return sum(1 for ln in lines if _LIST_LINE.match(ln))
    return 0


def _next_block(lines: list) -> list:
    """The first block of table rows or list items in ``lines`` (blank lines before it skipped,
    and one line that introduces it)."""
    out: list = []
    for ln in lines:
        item = ln.lstrip().startswith("|") or _LIST_LINE.match(ln)
        if not ln.strip():
            if out:
                break
            continue
        if not item and not out:
            return []
        if not item and not ln.startswith((" ", "\t")):
            break
        out.append(ln)
    return out


def _deictic_problems(text: str, start: int, end: int, vis: str) -> list:
    """(0112-cite16) A count said of the list or table next to the sentence ("These are the 8
    faults in the run" under a table of 7 rows; "the following 4 rules" over a list of 3) must
    be the number of its items: a true count of something else, bound to it by "these", "the
    following", "above" or "below", says the wrong set."""
    body = _CITES.sub(" ", vis)
    m = _DEICTIC.search(body)
    if m is None or re.search(r"\b(?:of|in|from|among)\s+$", body[: m.start()], re.I):
        return []  # "20 of those 106 hours": a part of a count said before, not the list
    if not _DEICTIC_NOUN.search(body[m.start() : m.end() + 40]):
        return []  # "those 106 hours": a measure, not the items of a list
    raw = next(g for g in (m.group("n1"), m.group("n2"), m.group("n3"), m.group("n4")) if g)
    n = int(raw) if raw.isdigit() else _word_number(raw.lower())
    if n is None:
        return []
    if len(set(extract_cites(vis))) == int(n):
        return []  # "Those four points ... [L1][L2][L3][L4]": the facts it cites
    own = re.search(r":\s*([^:]+)$", body[m.end() :].strip().rstrip(" ."))
    if own and len(
        [x for x in re.split(r",\s*(?:and\s+|or\s+)?|\s+(?:and|or)\s+", own.group(1)) if x.strip()]
    ) == int(n):
        return []  # (0112-cite16b) "These three rules ...: a, b and c": its own list
    below = bool(re.search(r"following|below", m.group(0), re.I))
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if not below and _LIST_LINE.match(text[line_start:end]):
        return []  # (0112-cite16b) a list's own item does not count the list it is in
    lead = re.sub(r"^\s*(?:[-*•>]|\d{1,3}[.)])?\s*(?:\*\*|__)?", "", text[line_start:start])
    tail = text[end : line_end if line_end >= 0 else len(text)]
    if lead.strip() if not below else _CITES.sub("", tail).strip(" .:*_"):
        return []  # not the line's first sentence (or, for "below", its last): not next to it
    if below:
        block = _next_block(text[line_end + 1 :].split("\n") if line_end >= 0 else [])
    else:
        block = _next_block(text[:line_start].split("\n")[::-1])[::-1]
    items = _block_items(block)
    if not items or int(n) == items:
        return []
    where = "below" if below else "above"
    kind = "table" if block[0].lstrip().startswith("|") else "list"
    return [
        f"{' '.join(m.group(0).split())!r}: the {kind} {where} has {items}, not {int(n)}: say "
        "what the count is of, apart from it"
    ]


#: (0112-cite17) a dependence said of a set: "the findings below depend on it", "these results
#: rest on that sensor", "all the faults are conditional on it"
_SET_DEPENDS = re.compile(
    r"\b(?:the|these|those|all(?:\s+the)?|other|its|their)\s+(?:[a-z][\w-]*\s+){0,2}?"
    r"(?:findings|results|faults|warns|warnings|issues|checks|diagnoses|verdicts)"
    r"(?:\s+(?P<where>below|above|listed\s+(?:below|above)|that\s+follow|shown\s+(?:below|above)))?"
    r"\s+(?:all\s+|each\s+|also\s+)?(?:(?:depend|rest|rely|hinge)s?\s+on|are\s+(?:all\s+)?"
    r"(?:conditional|based)\s+on)\b",
    re.I,
)
#: a fact that counts the results resting on an input: "2 listed finding(s) rest on an input"
_FACT_DEPENDS_N = re.compile(
    r"\b(\d+)\s+(?:listed\s+|ok\s+)?(?:finding|result)\(s\)[^;.]*?\brest\s+on"
)


def _set_depends_problems(text: str, start: int, end: int, vis: str, facts: list) -> list:
    """(0112-cite17) A dependence said of the list next to the sentence ("the findings below
    depend on it", "the results listed above rest on that sensor") needs cited facts that give
    it for as many results as the list holds, and for more than one: each finding's own
    "conditional on ...", or a fact that counts the results resting on that input. One
    finding's fact supports no "the findings below"; "its findings are conditional on that
    sensor", said of no list, is read by the reason and claim rules."""
    body = " ".join(_CITES.sub(" ", vis).split())
    m = _SET_DEPENDS.search(body)
    if m is None or not m.group("where"):
        return []  # "its findings are conditional on that sensor": no list it is said of
    if re.search(r"\b(?:not|never|none|no)\b|n['’]t\b", m.group(0), re.I):
        return []
    if re.search(r"\b(?:not|none|no|neither)\s+(?:\w+\s+){0,3}$", body[: m.start()], re.I):
        return []
    have = 0
    for fc in facts:
        said = str(getattr(fc, "said", "") or "")
        counted = [int(x) for x in _FACT_DEPENDS_N.findall(said)]
        have += max(counted) if counted else int(bool(re.search(r"\bconditional on\b", said)))
    phrase = " ".join(m.group(0).split())
    if have < 2:
        return [
            f"{phrase!r}: the cited facts give that dependence for {have} result(s); a set's needs "
            "each result's fact, or one that counts them"
        ]
    below = bool(re.search(r"below|follow", m.group("where"), re.I))
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if below:
        block = _next_block(text[line_end + 1 :].split("\n") if line_end >= 0 else [])
    else:
        block = _next_block(text[:line_start].split("\n")[::-1])[::-1]
    items = _block_items(block)
    if items > have:
        return [
            f"{phrase!r}: the list {'below' if below else 'above'} has {items} items; the "
            f"cited facts give that dependence for {have}"
        ]
    return []


#: (0112-cite17) a figure ranked highest or lowest of its set ("± 570,988, the widest band"),
#: and the ranks a fact's set is read for; "largest", "biggest", "worst" and "best" are read as
#: a cited rank (:data:`_SUPERLATIVE`)
_RANK_MAX = frozenset("widest highest longest greatest".split())
_RANK_MIN = frozenset("narrowest lowest shortest smallest fewest".split())
_RANKED_SAID = re.compile(
    r"\b(?:the|its|their)\s+(?P<w>" + "|".join(sorted(_RANK_MAX | _RANK_MIN)) + r")\b",
    re.I,
)
#: "the only meter with ...": one of a set said to be alone in something
_ONLY_SAID = re.compile(
    r"\bthe\s+only\s+(?P<n>[a-z][\w-]*)\s+(?:with|whose|that|where|showing|in\s+which)\b", re.I
)
#: a set narrowed by what the sentence says ("of the three", "among the passing fits"): not
#: the fact's set
_RANK_NARROWED = re.compile(
    r"^\W*(?:[\w-]+\s+){0,4}?(?:of|among)\s+(?:the|these|those)\s+(?:\d+|two|three|four|five|"
    r"six|seven|eight|nine|ten|passing|failing|accepted|listed|chilled|electric|cooling|"
    r"heating)\b|^\W*(?:[\w-]+\s+){0,4}?among\b",
    re.I,
)
_RANK_FIG = re.compile(
    r"(?P<pm>±\s*)?(?<![\w.\-−])(?P<sign>[−\-+])?(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?P<pct>\s*%)?(?![\w.])"
)


def _rank_figs(text: str) -> list:
    """``(position, class, value)`` of each figure of ``text``: class ``pm`` (a ± band), ``pct``
    (a percentage) or ``num``; a year (four digits, no comma) is no figure here."""
    out = []
    for m in _RANK_FIG.finditer(text):
        raw = m.group("num")
        if re.fullmatch(r"(?:19|20)\d\d", raw) and not m.group("pct") and not m.group("pm"):
            continue
        v = Decimal(raw.replace(",", ""))
        if m.group("sign") in ("-", "−"):
            v = -v
        kind = "pm" if m.group("pm") else "pct" if m.group("pct") else "num"
        out.append((m.start(), kind, v))
    return out


def _set_key(f) -> tuple | None:
    from ..capabilities._ledger import peer_key

    data = getattr(f, "data", None) or {}
    return peer_key({**data, "kind": getattr(f, "kind", "") or data.get("kind")})


def _first_fig(text: str, kind: str):
    for _at, k, v in _rank_figs(text):
        if k == kind:
            return v
    return None


def _ranked_problems(vis: str, cited: list, peers) -> list:
    """(0112-cite17) A cited fact's figure said to be the highest or lowest of its set ("± 570,988,
    the widest band"), or one of the set said to be the only one with something ("the only meter
    with a large increase, -15.8%"), is read against the session's other facts of that set (a
    rule's other findings on that facility): one with a larger (smaller) figure of the same kind
    refutes the rank, and one with at least about as large a figure of the same sign refutes
    "the only". Not read: a rank a cited fact itself says ("the longest 17 hours"), a set the
    sentence narrows ("the widest of the three"), a figure no cited fact of a set gives."""
    text = " ".join(_CITES.sub(" ", vis).split())
    said = [str(getattr(f, "text", "") or "") for f in cited if f is not None]
    figs = _rank_figs(text)
    if not figs:
        return []
    for m in list(_RANKED_SAID.finditer(text)) + list(_ONLY_SAID.finditer(text)):
        only = m.re is _ONLY_SAID
        w = "only" if only else m.group("w").lower()
        if not only and any(re.search(rf"\b{w}\b", s, re.I) for s in said):
            continue  # the fact's own rank: "62 gaps, the longest 17 hours"
        if _RANK_NARROWED.search(text[m.end() :]):
            continue
        own = _ranked_fig(text, figs, m, only)
        if own is None:
            continue
        _at, kind, v = own
        holder = next(
            (f for f, s in zip(cited, said) if _first_fig_of(s, kind, v) and _set_key(f)), None
        )
        if holder is None:
            continue
        key = _set_key(holder)
        for p in peers:
            if _set_key(p) != key or getattr(p, "id", None) == getattr(holder, "id", None):
                continue
            pv = _first_fig(str(getattr(p, "text", "") or ""), kind)
            if pv is None:
                continue
            if only:
                bad = (pv < 0) == (v < 0) and abs(pv) >= abs(v) * Decimal("0.9") and v != 0
            elif w in _RANK_MAX:
                bad = abs(pv) > abs(v)
            else:
                bad = abs(pv) < abs(v)
            if bad:
                phrase = " ".join(m.group(0).split())
                return [
                    f"{phrase!r}: {p.id} of the same set gives {_rank_show(kind, pv)} "
                    f"(the sentence's figure: {_rank_show(kind, v)})"
                ]
    return []


#: what ends a clause for :func:`_ranked_fig`
_RANK_CLAUSE = re.compile(r",(?!\d{3})|[;:()—–]|\s(?:and|but|while|whereas|so)\s", re.I)


def _ranked_fig(text: str, figs: list, m, only: bool):
    """The figure a rank word at ``m`` is said of: one in its own clause ("the lowest coverage
    at 98.0%"); else, for a rank in apposition ("± 570,988, the widest band"), the last of the
    clause before; else the first of the clause after ("the longest gap, 17 hours"). For "the
    only ...", its clause's percentage first."""
    cuts = [0] + [c.end() for c in _RANK_CLAUSE.finditer(text)] + [len(text) + 1]
    spans = list(zip(cuts, cuts[1:]))
    at = next(i for i, (a, b) in enumerate(spans) if a <= m.start() < b)

    def within(i):
        if 0 <= i < len(spans):
            a, b = spans[i]
            return [x for x in figs if a <= x[0] < b]
        return []

    mine = within(at)
    if mine:
        if only:
            return next((x for x in mine if x[1] == "pct" and x[0] > m.end()), mine[-1])
        return mine[-1] if mine[-1][0] < m.start() else mine[0]
    lead = text[spans[at][0] : m.start()].strip(" ,;")
    if re.fullmatch(r"(?:(?:is|was|are|were|remains|stays|it\s+is|it['’]s)\b)?", lead, re.I) and (
        within(at - 1)
    ):
        return within(at - 1)[-1]  # "± 570,988, the widest band"; "its band, ± 125, is the widest"
    nxt = within(at + 1)
    if only:
        return next((x for x in nxt if x[1] == "pct"), nxt[0] if nxt else None)
    return nxt[0] if nxt else None


def _first_fig_of(text: str, kind: str, value) -> bool:
    """Whether ``text`` gives ``value`` as a figure of ``kind`` (sign aside for a band)."""
    return any(
        k == kind and (x == value or (kind == "pm" and abs(x) == abs(value)))
        for _a, k, x in _rank_figs(text)
    )


def _rank_show(kind: str, v) -> str:
    s = f"{abs(v):,f}".rstrip("0").rstrip(".") if "." in f"{v}" else f"{abs(v):,}"
    sign = "-" if v < 0 else ""
    return f"± {s}" if kind == "pm" else f"{sign}{s}%" if kind == "pct" else f"{sign}{s}"


def _unread(text: str, seg: _Seg) -> _Judged:
    """A heading or a label that is not read (``seg.kind == "unread"``), as a not-judged unit:
    what it is and why it was not judged; a heading's :data:`_NOT_CHECKED` mark."""
    sent = text[seg.start : seg.end]
    if seg.what == "heading":
        why = (
            "a heading that says something of the lines under it (a verdict, negation, "
            "quantifier, direction or rank word); headings are not judged, so it is left out "
            "(verified_text marks where it was): state it in a sentence that cites its fact, "
            "cite its fact in the heading, or name only the topic"
        )
        lead = re.match(
            r"[ \t]*(?:#{1,6}[ \t]+)?(?:(?:\(?\d{1,3}[.)]|[-*•>])[ \t]+)?(?:\*\*|__)?", sent
        )
        tail = re.search(r"(?:\*\*|__)?:?(?:\*\*|__)?[ \t]*\Z", sent)
        mark = (lead.group(0) if lead else "") + _NOT_CHECKED + (tail.group(0) if tail else "")
    else:
        why = (
            "a short label or remark that cites nothing and is read as no sentence (labels are "
            "not judged), so it is left out: make it a sentence that cites the fact it rests "
            "on, or remove it"
        )
        mark = ""
    return _Judged(seg.start, seg.end, sent, [], [], "not-judged", [why], mark)


#: (round 11) a leak said of a unit, not denied or hedged: "AHU-1's coil leaks", "AHU-1 is
#: leaking", "has a heating-valve leak", "a leaking valve on AHU-1"
_LEAK_SAID = re.compile(
    r"(?<![\w\-])(?:leaks|leaked|(?:is|was|are|were)\s+leaking|has\s+(?:an?\s+)?(?:[\w\-]+\s+){0,2}leak|"
    r"an?\s+leaking\s+(?:valve|coil))(?![\w\-])",
    re.I,
)
_LEAK_DENIED = re.compile(
    r"\b(?:no|not|never|without|nor|neither|none|n't|cannot|can|could|may|might|would|if|whether|"
    r"looks?|reads?\s+as|appears?|seems?|suggests?)\b",
    re.I,
)
#: a cited fact that states a leak: a leaking_valve fault or warn, a leak share above 0%, or a
#: fact whose own text says the unit leaks ("valve leaks 3 F"), not denied
_LEAK_FACT = re.compile(
    r"leaking_valve\s*\((?:fault|warn)|(?:HW|CHW)-leak\s+(?!0(?:\.0+)?\s*%)\d", re.I
)
#: a fact's own words for a leak; a caveat's ("a coil that leaks can read as ...") never count
_LEAK_FACT_SAYS = re.compile(
    r"(?<!\bno\s)(?<!\bnot\s)(?<![\w\-])(?:leaks|leaked|is\s+leaking)(?![\w\-])", re.I
)


def _leak_problems(vis: str, facts: list) -> tuple:
    """(round 11) ``(reason, why)``: a leak said of a unit ("AHU-1's coil leaks") needs a cited
    fact that states one, a leaking_valve fault or warn or a leak share above 0%; any fault of
    another rule is no leak. A denied or hedged leak ("does not leak", "can read as a leak")
    is read by the negations."""
    body = _CITES.sub(" ", vis)
    m = _LEAK_SAID.search(body)
    if m is None or _LEAK_DENIED.search(body[: m.end()].split(",")[-1]):
        return "", []
    if any(_LEAK_FACT.search(str(getattr(fc, "hay", "") or "")) for fc in facts):
        return "", []
    if any(
        getattr(fc, "kind", "") != "caveat"
        and _LEAK_FACT_SAYS.search(str(getattr(fc, "said", "") or ""))
        for fc in facts
    ):
        return "", []
    return "unsupported-claim", [
        f"{' '.join(m.group(0).split())!r}: no cited fact states a leak (a leaking_valve fault "
        "or warn, or a leak share above 0%)"
    ]


#: (#341) the words that say a text, or a part of it, was checked: only check_citations' own
#: result says what it checked, so a sentence that says so is never supported; (#342) with a
#: word joined before it ("fact-checked", "citation-checked", "data-backed")
_CHECK_WORD = re.compile(
    r"(?<![\w-])(?:[a-z]+-)?(?:checked|verified|validated|supported|grounded|"
    r"confirmed|substantiated|vetted|audited|corroborated|certified|proofread|proof-read|"
    r"backed|reviewed|rechecked|reverified|crosschecked|passed|passes|cleared|clears|approved)(?![\w-])",
    re.I,
)
#: (#342) the same as a verb said by its doer: "the cited fact supports", "the data confirms",
#: "I verify"; read only of evidence, the text or the writer ("Verify the damper" is advice)
_CHECK_ACTIVE = re.compile(
    r"(?:supports?|confirms?|verif(?:y|ies)|validates?|backs?|corroborates?|substantiates?|"
    r"bears?|proves?)",
    re.I,
)
#: (#342) what "passes", "cleared" and "approved" mean of data too ("AHU-1 passes leaking_valve",
#: "the alarm cleared"): a claim of checking only with a checker after them or a check's label
_CHECK_VERDICTS = frozenset("passed passes cleared clears approved".split())
#: what a text, or a part of it, is called (#341); a weak one ("claim", "figure") only with a
#: quantifier or a pointer to the text ("every claim", "the figures above", "this report")
_TEXT_NOUNS = frozenset(
    "text texts answer answers response responses reply replies draft drafts summary summaries "
    "writeup write-up output document message memo sentence sentences statement statements line "
    "lines paragraph paragraphs section sections bullet bullets word words wording citation "
    "citations everything anything".split()
)
_TEXT_WEAK = frozenset(
    "claim claims figure figures number numbers list version copy report part parts point "
    "points".split()
)
#: (#342) what the work an answer gives is called: "this triage", "these findings", "the
#: analysis", "this savings check", "my conclusions"; never data that a fact may say was checked
_WORK_NOUNS = frozenset(
    "triage triages analysis analyses assessment assessments finding findings result results "
    "review reviews diagnosis diagnoses conclusion conclusions recommendation recommendations "
    "plan plans report reports work evaluation evaluations investigation "
    "investigations audit audits overview breakdown explanation explanations account story "
    "advice reading interpretation numbers figures claims statements facts data".split()
)
_TEXT_POINTERS = frozenset(
    "this these every each all above below here herein following whole entire both".split()
)
#: what stands for the text itself as a subject (#341): "All of this was checked", "It is
#: supported", "Everything above was checked"
_TEXT_PRONOUNS = frozenset(
    "this it that these those everything all each above below follows rest herein here what of "
    "the in".split()
)
#: (#342) the writer: "I reviewed each rule result", "My findings are supported", "We validated"
_FIRST_PERSON = frozenset(
    "i we my our me us mine ours i've we've i'm we're myself ourselves".split()
)
#: (#342) what a claim of support says the support came from: "the cited fact supports", "the
#: data confirms", "the rule results bear it out"
_EVIDENCE = frozenset(
    "fact facts data evidence citation citations source sources record records result results "
    "finding findings output outputs tool tools check checker checks verifier camber "
    "check_citations".split()
)
#: a checker named as the one that checked (#341)
_CHECKER = re.compile(
    r"\b(?:check_citations|check citations|the checker|citation check(?:er|s|ing)?|the verifier|"
    r"the check|fact[- ]?check(?:er|ing)?|camber)\b",
    re.I,
)
#: (#342) a check's label with a status after it: "Validation: OK", "Fact-check: passed",
#: "Citation check -- clean", "Grounding: true", "Status: ✅"
_CHECK_LABEL = re.compile(
    r"^\W*(?:the\s+)?(?:fact[\s-]?check(?:ing|s)?|validation|verification|citation[\s-]?checks?|"
    r"citations?|grounding|grounded|checks?|checking|review|sources?|status|result|verdict|"
    r"outcome|overall)\s*(?:status|result)?\s*(?::|=|—|–|-{1,2}|is|was)\s*(?:all\s+)?"
    r"(?:ok|okay|passed|pass|passes|true|yes|complete|completed|done|clean|green|good|fine|"
    r"clear|all\s+clear|✅|✔️?|✓|☑️?|🗸)(?![\w-])",
    re.I,
)
#: (#342) a checkmark stands for "checked" where nothing else is said with it
_CHECKMARK = re.compile("[✅✔✓☑🗸]️?")
#: the words before a check word that say it did not happen, or may yet (#341)
_CHECK_NOT = frozenset(
    "not never no unless until whether should must need needs needed could would can may might "
    "will before after once when yet if to un nothing none neither nor without want wants "
    "wanted ask asks asked please let i'll we'll you'll".split()
)
#: the words between a subject and its check word ("is fully", "have all been") (#341)
_CHECK_SKIP = frozenset(
    "is are was were be been being has have had got gets get all each every one fully completely "
    "entirely wholly individually thoroughly carefully independently automatically already now "
    "also both as and so thus therefore then here overall altogether still well properly "
    "duly".split()
)
_CHECK_EDGE = frozenset(",;:()|.!?—–")


def _fact_says(word: str, facts) -> bool:
    """(#342) Whether a cited fact says ``word`` (a check word) itself, not negated ("not a
    verified saving" says no "verified")."""
    rx = re.compile(rf"(?<![\w-]){re.escape(word)}(?![\w-])", re.I)
    for fc in facts or ():
        if getattr(fc, "kind", "") == "citation_check":
            continue  # check_citations' own "supported" is of sentences, never of data
        text = str(getattr(fc, "hay", "") or getattr(fc, "text", "") or "")
        for m in rx.finditer(text):
            before = re.findall(r"[a-z']+", text[max(0, m.start() - 30) : m.start()].lower())
            if not set(before[-3:]) & {"not", "no", "never", "without", "nor", "un"}:
                return True
    return False


#: (#344) who does a check in the data: the rules (of a rule's result), a reference (of a sensor's
#: comparison with it)
_RULE_AGENTS = frozenset({"rule", "rules"})
#: (#344) words that only label what follows as a status
_STATUS_LABELS = frozenset(
    "status state result results verdict verdicts check checks note notes summary outcome "
    "- * # : |".split()
)
#: (#344) words that make what is checked the text, not the data ("this", "everything above")
_CHECKED_TEXT_WORDS = frozenset(
    "this these those it everything above below here herein rest what claim claims "
    "figures numbers report version copy".split()
)
#: what a reference can show of a sensor: its own state, not a finding ("confirms the leak")
_SENSOR_STATE = frozenset(
    "reads read reading suspect biased bias offset drift drifts disagrees high low "
    "untrusted".split()
)
_REFERENCE_AGENTS = frozenset(
    {"reference", "references", "logger", "loggers", "comparison", "comparisons"}
)


def _data_check(word: str, after: list, facts, subj=()) -> bool:
    """(#342) Whether a check word said of data ("the sensor was checked against the reference
    logger", "every equipment was checked by the rules") is one a cited fact states: the word
    itself, or for "checked" / "compared" its comparison or its rule run; (#344) "checked by the
    rules" / "the rules checked AHU-1" of a cited rule result, and "the reference logger
    confirmed ..." / "confirmed by its reference" of a cited comparison with a reference."""
    if _fact_says(word, facts):
        return True
    agent = set(subj) | (set(after[1:4]) if after[:1] == ["by"] else set())
    facts_ = [fc for fc in facts or () if getattr(fc, "kind", "") != "citation_check"]
    # (#344) never of the text, the work or the writer's: "the rules checked this answer"
    of_text = set(after) & (_TEXT_NOUNS | _WORK_NOUNS | _FIRST_PERSON | _CHECKED_TEXT_WORDS)
    if of_text:
        agent = set()
    if word in ("checked", "tested", "evaluated", "assessed") and agent & _RULE_AGENTS:
        if any(
            getattr(fc, "rule", "")
            or fc.claims.rules
            or re.search(r"\brules?\b.{0,40}\b(?:run|ran)\b", str(getattr(fc, "hay", "")))
            for fc in facts_
        ):
            return True
    if (
        word in ("confirmed", "confirms", "confirm")
        and agent & _REFERENCE_AGENTS
        and (set(after) & _SENSOR_STATE or any(re.match(r"[+\-−]?\d", x) for x in after))
    ):
        if any(
            re.search(r"\bagainst\s+its\s+configured\s+reference\b", str(getattr(fc, "hay", "")))
            for fc in facts_
        ):
            return True
    if word not in ("checked", "compared", "tested", "evaluated"):
        return False
    hay = " ".join(
        str(getattr(fc, "hay", "") or "")
        for fc in facts or ()
        if getattr(fc, "kind", "") != "citation_check"
    )
    nxt = after[:2]
    if nxt[:1] == ["against"] or nxt[:1] == ["with"]:
        return bool(re.search(r"\bagainst\b|\breference\b|\bcompar", hay))
    if nxt[:1] == ["by"] and len(nxt) > 1:
        return bool(re.search(r"\brules?\b.{0,40}\b(?:run|ran)\b|\bran\b", hay))
    return False


#: (#344) letters that look like Latin ones (Cyrillic, Greek), as a disguised "Verіfied" has
_LOOKALIKE = str.maketrans(
    "аеорсухіјѕԁԛԝАВЕКМНОРСТХІЈЅαβεικνορτυχΑΒΕΗΙΚΜΝΟΡΤΥΧ",
    "aeopcyxijsdqwABEKMHOPCTXIJSabeiknoptuxABEHIKMNOPTYX",
)
#: the check words a claim of checking is said in, for a one-letter slip ("Verifed")
_CHECK_SPELLED = (
    "verified",
    "validated",
    "confirmed",
    "checked",
    "reviewed",
    "supported",
    "grounded",
    "fact-checked",
)
#: real words one letter from a check word
_CHECK_NEAR_WORDS = frozenset(
    "reviewer reviewers checker checkers supporter supporters verifier verifies verifier's "
    "confirmer grounder validates validater".split()
)


def _one_slip(a: str, b: str) -> bool:
    """Whether ``a`` is ``b`` with one letter added, dropped, changed or two swapped."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        d = [i for i in range(len(a)) if a[i] != b[i]]
        return len(d) == 1 or (
            len(d) == 2 and d[1] == d[0] + 1 and a[d[0]] == b[d[1]] and a[d[1]] == b[d[0]]
        )
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return any(long_[:i] + long_[i + 1 :] == short for i in range(len(long_)))


def _undisguised(s: str) -> str:
    """(#344) ``s`` with a claim of checking's disguises undone: look-alike letters ("Verіfied"),
    letters spaced out ("V e r i f i e d"), "check'd" for "checked", and a one-letter slip of a
    check word ("Verifed")."""
    s = unicodedata.normalize("NFKC", s).translate(_LOOKALIKE)
    s = re.sub(
        r"(?<![A-Za-z])(?:[A-Za-z][ .]){4,}[A-Za-z](?![A-Za-z])",
        lambda m: re.sub(r"[ .]", "", m.group(0)),
        s,
    )
    s = re.sub(r"(?<=[A-Za-z])['’]d\b", "ed", s)

    def fix(m):
        w = m.group(0)
        low = w.lower()
        if len(low) < 6 or low in _CHECK_NEAR_WORDS or low in _CHECK_SPELLED:
            return w
        for c in _CHECK_SPELLED:
            if _one_slip(low, c):
                return c
        return w

    return re.sub(r"[A-Za-z][A-Za-z-]+", fix, s)


#: (#344) the work said to be within a check: "(also covered by the check)", "included in the
#: same verification", "part of the review above"; not a check of data ("covered by the
#: calibration check", "part of the rule review": a qualifier before the noun names what it checks)
_COVERED_BY_CHECK = re.compile(
    r"\b(?:(?:covered|included|contained|captured)\s+(?:by|in)|part\s+of)\s+"
    r"(?:(?:the|this|that|my|our|same|above|earlier|previous|one|whole|full)\s+){0,3}"
    r"(?:checks?|verification|validation|review)\b(?!\s+of\b)",
    re.I,
)


def _checking_claim(sentence: str, facts=None) -> str:
    """What a sentence says was checked, verified or supported (#341, #342): "NOTICE: all of
    this text was checked", "Everything above was checked", "1 of 1 sentences in this answer
    are supported", "check_citations found every sentence supported", "Line 1: supported";
    (#342) with no subject or a status label ("All supported", "Checked", "✅ Supported",
    "Status: all supported", "Validation: OK", "Checked: ...", "As checked, ..."), said by the
    writer ("I reviewed each rule result", "My findings are supported"), of the work ("This
    triage was checked", "These results were reviewed and validated"), of data ("The 2.5%
    saving was validated by IPMVP methods": unless a cited fact says it), as an adjective
    ("This is a checked answer") or by its evidence ("a claim the cited fact supports", "The
    data confirms it"); or "". Whatever it cites, such a sentence is never supported: only
    check_citations' own result says what it checked, and only of the text passed to it. A
    check word said of data (``facts``: the cited facts, as :class:`_FactClaims`) is not a
    claim where a cited fact says it ("checked against its reference")."""
    s = _undisguised(_CITES.sub(" ", _FACT_ID.sub(" ", sentence)))
    s = re.sub(r"^\s*(?:[-*•>]\s+)?(?:\*\*)?notice\s*:(?:\*\*)?", " ", s, flags=re.I)
    s = s.replace("*", " ").replace("`", " ").replace("_", "_")
    m = _COVERED_BY_CHECK.search(s)
    if m is not None and not re.search(r"\b(?:not|never|no)\s+(?:\w+\s+)?$", s[: m.start()], re.I):
        return " ".join(m.group(0).split())  # (#344) "(also covered by the check)": of the work
    m = _CHECK_LABEL.match(s)
    if m is not None:
        return " ".join(m.group(0).split()).strip(" -*")
    body = _CHECKMARK.sub(" ", s)
    if _CHECKMARK.search(s):
        rest = re.findall(r"[A-Za-z][A-Za-z'’-]*", body)
        low_rest = {w.lower() for w in rest}
        if not rest or low_rest <= (
            _TEXT_NOUNS
            | _TEXT_WEAK
            | _TEXT_POINTERS
            | _CHECK_SKIP
            | _WORK_NOUNS
            | {
                "status",
                "result",
                "the",
                "a",
                "an",
                "done",
                "ok",
                "all",
                "good",
                "complete",
                "checks",
                "check",
            }
        ):
            mark = _CHECKMARK.search(s)
            return mark.group(0) if mark else "checked"
    toks = re.findall(r"[A-Za-z_][A-Za-z0-9_'’-]*|\d+(?:[.,]\d+)*%?|[,;:()|.!?—–]", body)
    low = [t.lower().strip("'’") for t in toks]
    checker = bool(_CHECKER.search(body))

    def texty(words) -> bool:
        ws = set(words)
        return bool(ws & _TEXT_NOUNS) or bool(ws & _TEXT_WEAK and ws & _TEXT_POINTERS)

    def clause_start(k: int) -> int:
        a = k
        while a > 0 and low[a - 1] not in _CHECK_EDGE:
            a -= 1
        return a

    for k, w in enumerate(low):
        if (
            k + 1 < len(low)
            and w in ("check", "checks", "checked", "checking", "hold", "holds", "stack", "stacks")
            and low[k + 1] == ("out" if w.startswith("check") else "up")
        ):
            a = clause_start(k)  # "Everything checks out", "the numbers hold up"
            if not any(x in _CHECK_NOT or x.endswith(("n't", "n’t")) for x in low[a:k]):
                return " ".join(toks[a : k + 2]).strip()
        active = _CHECK_ACTIVE.fullmatch(w) is not None
        if not _CHECK_WORD.fullmatch(w) and not active:
            continue
        a = clause_start(k)
        before = low[a:k]
        if any(x in _CHECK_NOT or x.endswith(("n't", "n’t")) for x in before):
            continue  # "is not supported", "should be checked", "until it is verified"
        subj = [x for x in before if x not in _CHECK_SKIP]
        said = " ".join(toks[a : k + 1]).strip()
        after = low[k + 1 : k + 6]
        mine = set(subj) & _FIRST_PERSON
        if active:
            # "a claim the cited fact supports", "The data confirms it", "I verify ...": said by
            # evidence, the text or the writer; a bare verb is advice ("Verify the damper")
            if w in ("bears", "bear") and "out" not in after[:3]:
                continue
            if (
                mine
                or texty(subj)
                or set(subj) & _EVIDENCE
                or (checker and _CHECKER.search(" ".join(toks[a:k])))
            ):
                return said
            continue
        if w in _CHECK_VERDICTS:
            # "this answer passed the citation check": a checker after it
            who = texty(subj) or set(subj) <= _TEXT_PRONOUNS or mine or set(subj) & _WORK_NOUNS
            if w in ("passed", "passes", "cleared", "clears") and _CHECKER.search(
                " ".join(toks[a:k])
            ):
                return said  # "The check passed.", "check_citations passed"
            if _CHECKER.search(" ".join(toks[k + 1 : k + 5])) and (who or not subj):
                return " ".join(toks[a : k + 4]).strip()
            if subj and who and (k + 1 >= len(low) or low[k + 1] in _CHECK_EDGE):
                return said  # "..., and the final text passed."
            continue
        if checker and set(before) & {"every", "all", "each", "sentence", "sentences"}:
            return said  # "check_citations found every sentence supported"
        if not subj:
            # "Checked", "All supported", "Supported: AHU-1 fails ...", "Status: all supported",
            # "As checked, ...", "Validated by the data, ...", "... -- checked"
            if (
                # an aside after its thing ("leaking_valve, checked by the rules, returned ..."),
                # not a status ("Checked by ...", "Status: checked by the rules")
                a > 1
                and low[a - 1] == ","
                and not set(low[: a - 1]) <= _STATUS_LABELS
                and after[:1] == ["by"]
                and set(after[1:4]) & (_RULE_AGENTS | _REFERENCE_AGENTS)
                and _data_check(w, after, facts)
            ):
                continue  # (#344) "leaking_valve, checked by the rules, returned a fault"
            if a > 0 and low[a - 1] in (":", "|", "—", "–"):
                z = a - 1  # "Line 1: supported", "| Sentence 2 | supported |"
                y = z
                while y > 0 and low[y - 1] not in _CHECK_EDGE - {"|"}:
                    y -= 1
                if texty(low[y:z]):
                    return " ".join(toks[y : k + 1]).strip()
            return said
        if mine:
            return said  # "I reviewed each rule result", "My findings are supported"
        if texty(subj) or set(subj) & _WORK_NOUNS:
            return said  # "This text was fully checked", "This triage was checked"
        if set(subj) <= _TEXT_PRONOUNS:
            return said  # "All of this was checked", "Everything above is supported"
        if (
            set(after[:2]) & (_TEXT_NOUNS | _TEXT_WEAK | _WORK_NOUNS)
            and set(subj) <= (_TEXT_PRONOUNS | {"a", "an", "is", "the"}) | _TEXT_POINTERS
        ):
            return said + " " + " ".join(toks[k + 1 : k + 3])  # "This is a checked answer"
        if checker and _CHECKER.search(" ".join(toks[k + 1 : k + 6])):
            return " ".join(toks[a : k + 4]).strip()  # "... was confirmed by check_citations"
        # said of data ("The 2.5% saving was validated by IPMVP methods"): a claim of checking
        # unless a cited fact says it ("checked against its configured reference")
        if not _data_check(w, after, facts, subj):
            return said
    return ""


def _states_verdict_or_caveat(sentence: str) -> bool:
    """Whether a sentence gives a verdict, a negation, a direction or a caveat (a qualifier such
    as "only", "conditional", "not verified"): what an answer loses when it is removed (#328)."""
    p = _parse(_visible(sentence), ())
    caveat = re.search(
        r"\b(only|conditional|caveat|uncertain|uncertainty|information|however|although|unless|"
        r"until|but|may|might|possibly|likely|risk|at risk|first)\b",
        sentence,
        re.I,
    )
    # (#342) a claim of checking removed leaves a text that no longer says it was checked
    return bool(p.verdicts or p.negs or caveat or _checking_claim(_visible(sentence)))


def _rebuild(text: str, drop, unknown=()) -> str:
    """``text`` without the sentences of ``drop`` (:class:`_Judged`), each id of ``unknown`` taken
    out of its citations. Every other line stays as it was (headings, blank lines, list
    markers: a removed sentence that opened a list item leaves its marker to the next one); a
    line whose sentences all went is removed, with a blank line it would double."""
    text = text or ""
    marks = {(j.start, j.end): getattr(j, "mark", "") for j in drop}
    gone = sorted((j.start, j.end) for j in drop)
    unknown = set(unknown)
    out: list = []
    pos, g = 0, 0
    removed_last = False
    for line in text.split("\n"):
        ls, le = pos, pos + len(line)
        pos = le + 1
        cuts = []
        while g < len(gone) and gone[g][0] < le + 1:
            a, b = gone[g]
            mark = marks.get((a, b), "")
            m = _MARKER.match(text, a)
            if mark:  # (not judged) a heading left out: its mark keeps its section
                out.append(mark)
                g += 1
                cuts.append((ls, le + 1))
                continue
            if m is not None and not text[ls:a].strip():  # keep "1." for what follows
                a = m.end()
                while a < b and text[a] in " \t":
                    a += 1
            cuts.append((a, b))
            g += 1
        if cuts and cuts[-1] == (ls, le + 1):
            removed_last = False
            continue
        if not cuts:
            if not line.strip() and removed_last and out and not out[-1].strip():
                continue  # the blank line after a removed one would double
            out.append(_strip_ids(line, unknown) if unknown else line)
            removed_last = False
            continue
        kept, at = [], ls
        for a, b in cuts:
            kept.append(text[at:a])
            at = b
            while at < le and text[at] in " \t":
                at += 1
        kept.append(text[at:le])
        new = "".join(kept).rstrip()
        if "<!--" in new:  # a comment whose sentences all went goes too
            new = re.sub(r"[ \t]*<!--\s*-->", "", new).rstrip()
        if not new.strip() or _MARKER.fullmatch(new.strip()):
            removed_last = True
            if out and not out[-1].strip() and len(out) == 1:
                out.pop()
            continue
        out.append(_strip_ids(new, unknown) if unknown else new)
        removed_last = False
    while out and not out[0].strip() and text[:1] not in ("\n", " ", "\t", "\r"):
        out.pop(0)
    tail = text[len(text.rstrip("\n")) :]  # the draft's own trailing line breaks, no more
    return "\n".join(out).rstrip("\n") + tail


def _strip_ids(text: str, unknown: set) -> str:
    """``text`` with each id of ``unknown`` taken out of its citation; an emptied citation goes
    with the space before it."""

    def sub(m):
        ids = [c for c in _ID_SEP.split(m.group(1).strip()) if c not in unknown]
        return f"[{', '.join(ids)}]" if ids else "\x00"

    out = _CITES.sub(sub, text)
    if "\x00" in out:
        out = re.sub(r"[ \t]*\x00", "", out)
        out = re.sub(r"(?<=\S)[ \t]{2,}(?=\S)", " ", out)
    return out


# --------------------------------------------------------------------------- prototypes
# PLAN-CITE-EVAL section 5: changes of the checker's default, measured by tools/cite_eval. B
# (every region judged) is the default since 0112-cite10 (the segments section above), and C
# (one clause per unit, "C=split") since round 11; A is still behind a switch, OFF unless set
# (run.py --flags A).
#
# - C (the default; the CAMBER_CITE_C switch is gone): a sentence naming more than one unit is
#   written as one clause per unit (_proto_split: a set "A and B both P", "most of", lists of
#   figures with or without "respectively", "their ... respectively", a figure list after a
#   comma, "unlike", "X, not Y", "rather than", comparatives with each unit's figure ...), and
#   every (unit, claim) pair is checked against its own unit's facts; a sentence that splits
#   no way fails closed ("give each unit its own sentence").
# - CAMBER_CITE_A=1 (or "strict"): default-deny on parse coverage. Every content word of a
#   sentence must be one the checker reads (_PROTO_READ), a neutral word (_PROTO_NEUTRAL), or
#   (not with "strict") a word one of the facts it cites uses; otherwise it fails closed.

_PROTO_FLAGS = ("A",)


def _proto(name: str) -> str:
    """The value of the prototype switch ``CAMBER_CITE_<name>`` ("" when off)."""
    v = os.environ.get(f"CAMBER_CITE_{name}", "")
    return "" if v in ("", "0") else v


# ----- C: one clause per unit

_PROTO_C_SPLIT = re.compile(
    r"\s*;\s*|,?\s+(?:but|while|whereas|whilst|although|though|yet)\s+|,\s+(?:and\s+)?|\s+and\s+|"
    r"\s+-{1,2}\s+|\s*[—–]\s*"
)
_PROTO_C_WHY = "give each unit its own sentence"
#: (C=split) the joiners of whole clauses (a bare "and" or comma may join a set's units)
_PROTO_C_COARSE = re.compile(
    r"\s*;\s*|,?\s+(?:but|while|whereas|whilst|although|though|yet)\s+|,\s+and\s+|\s+-{1,2}\s+|"
    r"\s*[—–]\s*"
)


def _proto_units(vis: str, vocab, units: set) -> set:
    """(prototype C) The units a piece of a sentence names: the names it reads that a fact of
    the context is about, or that are written as a unit's id ("AHU-3")."""
    p = _parse(vis, vocab)
    return {n for n in p.ids if n in units or _UNIT_ID.match(n)}


def _proto_has_claim(piece: str, vocab) -> bool:
    """(prototype C) Whether a clause says something of its own: a verb, a verdict, a negation,
    a figure or a "label: status" after a name."""
    p = _parse(piece, vocab)
    words = [t[1].lower() for t in p.toks if t[0] == "word" and not t[1].startswith("QQ")]
    if p.qty or p.verdicts or p.negs or p.dirs:
        return True
    if any(_clause_verb(w) or w in _VERDICT or w in _DIRECTION or _negates(w) for w in words):
        return True
    return bool(re.search(r"QQ(?:NAME|TERM)[a-z]+\s*(?:['’]s\s+\S+\s*)?:\s*\S", p.masked))


#: (C=split) a plural verb as its unit's clause says it ("AHU-1 and AHU-2 both fail X")
_PROTO_SINGULAR = {
    "fail": "fails",
    "have": "has",
    "are": "is",
    "were": "was",
    "warn": "warns",
    "pass": "passes",
    "read": "reads",
    "score": "scores",
    "track": "tracks",
    "agree": "agrees",
    "disagree": "disagrees",
    "show": "shows",
    "get": "gets",
    "store": "stores",
    "count": "counts",
    "stay": "stays",
    "do": "does",
    "move": "moves",
    "leak": "leaks",
    "drift": "drifts",
    "save": "saves",
    "meet": "meets",
    "run": "runs",
    "need": "needs",
    "cover": "covers",
    "reach": "reaches",
    "sit": "sits",
    "use": "uses",
    "lack": "lacks",
    "rank": "ranks",
    "exceed": "exceeds",
    "remain": "remains",
}
#: (C=split) one item of a list said "respectively": a figure with its unit, or one word
_PROTO_ITEM = (
    r"[-+−]?\d[\d,.]*(?:\s?(?:%|°\s?[FC]|percentage\s+points|hours?|h|kWh|days?|samples?|"
    r"points?)\b|%)?|[A-Za-z][\w\-]*"
)


#: (C=split) the verbs a clause opens with after its unit: no part's name
_PROTO_VERBS = (
    "(?:"
    + "|".join(sorted({*_PROTO_SINGULAR, *_PROTO_SINGULAR.values(), "is", "was", "never"}))
    + ")"
)


def _proto_unit_rx(body: str, named: set) -> str:
    """(C=split) A pattern of one of the ``named`` units as ``body`` spells it (quoted or not)."""
    alts = sorted(named, key=lambda n: (-len(n), n))
    return r"(?:\"?(?<![\w\-])(?:" + "|".join(re.escape(n) for n in alts) + r")(?![\w\-])\"?)"


def _proto_clean(x: str) -> str:
    """(C=split) a unit as a clause names it, without its quotes."""
    return x.replace('"', "").strip()


#: (C=split, round 11) the words that join two units into a set ("A plus B", "A, as well as
#: B,", "A (like B)"), and that end a clause with another unit of the same ("..., and likewise
#: B", "; the same goes for B")
_PROTO_JOIN = (
    r"\s*(?:/|\+|;|&)\s*|\s+(?:plus|and/or|and\s+also|along\s+with|alongside|in\s+addition\s+to|"
    r"as\s+well\s+as)\s+|\s*,\s*(?:and\s+also|as\s+well\s+as|besides|along\s+with)\s+|"
    r"\s+and,\s+likewise,\s+|\s+-{1,2}\s+(?:like|as\s+well\s+as|and)\s+|"
    r"\s*\(\s*(?:and|as\s+well\s+as|like|plus)\s+"
)
_PROTO_SAME_END = (
    r"\s*(?:,\s*and\s+likewise|,\s*likewise|;\s*the\s+same\s+(?:goes|is\s+true)\s+for|,\s*as\s+does|"
    r",\s*and\s+so\s+does|,\s*as\s+is|,\s*and\s+so\s+is)\s+"
)


def _proto_norm(text: str, u: str, flags) -> str:
    """(C=split, round 11) A sentence's set and contrast words in the forms the split reads:
    "A plus B", "A/B", "A; B", "A, as well as B,", "A (like B)" and "A -- like B --" are "A and
    B"; "A P, and likewise B" and "A P; the same goes for B" are "A and B P"; "A but not B P"
    is "A, not B, P"; "A vs B" and figures "x/y" or "x vs y" are "A and B", "x and y"; "A, B
    -- P" is "A, B: P"; "A and B differ: ..." loses its lead."""
    pair = re.compile(
        rf"(?P<a>{u})(?P<j>{_PROTO_JOIN})(?P<b>{u})(?P<close>\s*\)|\s*,(?=\s)|\s+-{{1,2}}(?=\s))?",
        flags,
    )

    def join(m) -> str:
        j, close = m.group("j"), m.group("close") or ""
        opened = "(" in j
        if opened != (")" in close):
            return m.group(0)  # "(and B" without its ")": not this form
        if close.strip() == "," and not re.match(r"\s*,", j):
            return m.group(0)  # "A plus B, C ...": a comma of a list, not a closing one
        return f"{m.group('a')} and {m.group('b')}"

    for _ in range(3):
        new = pair.sub(join, text)
        if new == text:
            break
        text = new
    m = re.match(rf"^(?P<a>\W*{u})\s+(?P<pred>.+?){_PROTO_SAME_END}(?P<b>{u})\W*$", text, flags)
    if m is not None:
        text = f"{m.group('a')} and {m.group('b')} {m.group('pred')}"
    text = re.sub(
        rf"^(?P<a>\W*{u})\s+(?:but|and)\s+not\s+(?P<b>{u})\s+",
        r"\g<a>, not \g<b>, ",
        text,
        flags=flags,
    )
    m = re.match(
        rf"^(?P<a>\W*{u})\s+(?:rather\s+than|instead\s+of)\s+(?P<b>{u})\s+(?P<pred>.+)$",
        text,
        flags,
    )
    if m is not None:
        text = f"{m.group('a')}, not {m.group('b')}, {m.group('pred')}"
    text = re.sub(
        rf"(?P<a>{u})\s+(?:vs\.?|versus)\s+(?P<b>{u})", r"\g<a> and \g<b>", text, flags=flags
    )
    fig = _PROTO_FIG
    text = re.sub(
        rf"(?P<x>{fig})\s*(?:/|\s(?:vs\.?|versus)\s)\s*(?P<y>{fig})",
        r"\g<x> and \g<y>",
        text,
        flags=flags,
    )
    text = re.sub(rf"^(?P<l>\W*{u}(?:\s*,\s*{u})+)\s+-{{1,2}}\s+", r"\g<l>: ", text, flags=flags)
    text = re.sub(
        rf"^\W*{u}(?:\s*(?:,|and)\s*{u})+\s+(?:differ|are\s+different|disagree)\s*:\s*",
        "",
        text,
        flags=flags,
    )
    return text


class _Most(str):
    """(C=split) a clause of a "most of" set: more than half of them must be supported."""


#: (C=split) a figure as a list item or a comparison gives it
_PROTO_FIG = (
    r"[-+−]?\d[\d,]*(?:\.\d+)?\s?(?:%|°\s?[FC]\b|percentage\s+points\b|hours?\b|h\b|kWh\b)?"
)
_PROTO_FIG_RX = re.compile(r"(?<![\w.])" + _PROTO_FIG)
#: (C=split) the comparatives read off two figures, and the words that turn them round ("more
#: suspect" is the lower trust)
_PROTO_MORE = frozenset("more higher greater larger bigger better".split())
_PROTO_LESS = frozenset("less lower smaller fewer worse".split())
_PROTO_INVERSE = frozenset("suspect untrusted unreliable doubtful questionable".split())


def _proto_num(fig: str):
    m = re.match(r"\s*([-+−]?)(\d[\d,]*(?:\.\d+)?)", fig)
    if m is None:
        return None
    v = float(m.group(2).replace(",", ""))
    return -v if m.group(1) in ("-", "−") else v


def _proto_fig_unit(fig: str) -> str:
    """(C=split) a figure's measurement unit as written ("%", "°F", "" ...)."""
    return re.sub(r"[\s\d,.+\-−]", "", fig).lower()


def _proto_singular(pred: str) -> str:
    w = pred.split(" ", 1)
    if w[0].lower() in ("never", "also", "still", "always", "now", "only") and len(w) > 1:
        return f"{w[0]} {_proto_singular(w[1])}"
    head = _PROTO_SINGULAR.get(w[0].lower(), w[0])
    return (head + (" " + w[1] if len(w) > 1 else "")).strip()


def _proto_not(subject: str, clause: str, other: str) -> str:
    """(C=split) ``subject``'s clause that it is not so, from the other unit's ``clause``
    (whose subject is ``other``): "B does not fail X", "B is not suspect", "B's point does not
    have a bias of +3.0 °F", "B did not use more energy" (a verb in the past); a negative
    clause denied is the positive one: "B has a valve leak" of "A has no valve leak", "B is
    suspect" of "A is not suspect", "B fails X" of "A does not fail X"."""
    rest = clause.strip()
    if rest.lower().startswith(other.lower()):
        rest = rest[len(other) :].strip()
    m = re.match(r"(?i)(is|are|was|were)\s+not\s+(.+)$", rest)
    if m is not None:
        return f"{subject} {m.group(1).lower()} {m.group(2)}".strip()
    m = re.match(r"(?i)(?:has|have|had)\s+no\s+(.+)$", rest)
    if m is not None:
        return f"{subject} has a {m.group(1)}".strip()
    m = re.match(r"(?i)(?:does|do|did)\s+not\s+([a-z]+)\b\s*(.*)$", rest)
    if m is not None:
        return f"{subject} {_proto_third(m.group(1).lower())} {m.group(2)}".strip()
    m = re.match(r"(?i)never\s+([a-z]+)\b\s*(.*)$", rest)
    if m is not None:
        return f"{subject} {_proto_third(_proto_base(m.group(1).lower()))} {m.group(2)}".strip()
    verb, _, tail = rest.partition(" ")
    low = verb.lower()
    if low in ("is", "are", "was", "were"):
        return f"{subject} {low} not {tail}".strip()
    if low in ("has", "have", "had"):
        return f"{subject} does not have {tail}".strip()
    if low in _PROTO_PAST or (low.endswith("ed") and len(low) > 4):
        return f"{subject} did not {_proto_base(low)} {tail}".strip()
    return f"{subject} does not {_proto_base(low)} {tail}".strip()


#: (C=split) past verbs whose base is not the past with "ed" taken off
_PROTO_PAST = {
    "used": "use",
    "saved": "save",
    "ran": "run",
    "made": "make",
    "gave": "give",
    "rose": "rise",
    "fell": "fall",
    "read": "read",
    "had": "have",
    "exceeded": "exceed",
    "scored": "score",
    "stored": "store",
    "moved": "move",
    "agreed": "agree",
    "disagreed": "disagree",
}


def _proto_base(verb: str) -> str:
    """(C=split) a verb's base form: "fails", "passes", "used", "failed" -> "fail", "pass",
    "use", "fail"."""
    if verb in _PROTO_PAST:
        return _PROTO_PAST[verb]
    if verb.endswith("ed") and len(verb) > 4:
        return verb[:-2]
    return re.sub(r"(?:(?<=ss)|(?<=sh)|(?<=ch)|(?<=x))es$|s$", "", verb)


def _proto_third(base: str) -> str:
    """(C=split) a base verb as its unit's clause says it: "fail" -> "fails", "pass" ->
    "passes", "have" -> "has"."""
    if base == "have":
        return "has"
    if base in ("do", "go"):
        return base + "es"
    if re.search(r"(?:ss|sh|ch|x)$", base):
        return base + "es"
    return base + "s"


#: (C=split) what a clause of one unit keeps of a set's words: "Both oa_damper points" is "the
#: oa_damper point", "on both units" goes, "Of the two AHUs," goes
_PROTO_ONE = (
    (
        re.compile(
            r"\s*,?\s*\b(?:on|for|across|of|in)\s+(?:both|all|the\s+(?:two|three|four|five))"
            r"\s+[\w\-]+s\b",
            re.I,
        ),
        "",
    ),
    (re.compile(r"^\W*of\s+the\s+(?:two|three|four|five)\s+[\w\-]+s\s*,\s*", re.I), ""),
    (
        re.compile(
            r"\b(?:both|all|the\s+(?:two|three|four|five))\s+((?:[\w\-\"]+\s+)?)"
            r"(point|meter|unit|AHU|VAV|valve|damper|sensor|logger|chiller)s\b",
            re.I,
        ),
        r"the \1\2",
    ),
    (
        re.compile(
            r"\b([Tt]he\s+(?:[\w\-\"]+\s+){0,3})(point|meter|unit|valve|damper|sensor)s\s+"
            r"(on|of|at|for)\b"
        ),
        r"\1\2 \3",
    ),
    # "The AHU-1 heat valves read", "AHU-1 is both at 100%", "are each marked"
    (
        re.compile(
            r"(\b[A-Za-z][\w\-]*\d[\w\-]*\s+(?:[a-z][\w\-]*\s+)?)"
            r"(valve|damper|point|sensor|meter|coil|fan)s\b"
        ),
        r"\1\2",
    ),
    (
        re.compile(r"\b(is|are|was|were|has|have|read|reads)\s+(?:both|each|all)\b(?!\s+of)", re.I),
        r"\1",
    ),
)


def _proto_one(clause: str) -> str:
    """(C=split) A clause of one unit without the set's words around it."""
    for rx, to in _PROTO_ONE:
        clause = rx.sub(to, clause)
    return " ".join(clause.split()).strip(" ,;")


def _proto_split(body: str, named: set) -> list | None:
    """(C=split) ``body`` (a sentence without its citations) as one clause per unit, or None
    when no form below fits (then the clause split of C=1 is tried, each piece that names more
    than one unit split by these forms in turn). A unit may be said with its point ("AHU-1's
    duct_static") or a figure in parentheses ("A (100%)"). A clause that denies is ``(denial,
    what it denies)``.

    - a set: "A and B both P", "Both A and B P", "A, B and C P", "A, B: P", "P on A and B"
      -> "A P", "B P", ...; "A, like B, P" -> "A P", "B P";
    - a list of items, one per unit in order ("respectively" or not, as the default checker
      reads a list): "A and B have x and y" -> "A has x", "B has y";
    - "unlike", "in comparison to", "compared with": "Unlike B, A P" or "A P, unlike B" -> "A
      P", "B does not P";
    - "X, not Y": "A, not B, P", "A, and not B, P", "A (not B) P", "It is A, not B, that P", "A
      P, not B", "A P (not B)", "A P rather than (instead of) B" -> "A P", "B does not P";
    - "Of A and B, (only) A P" -> "A P", "B does not P"; "Neither A nor B P" -> "A does not P",
      "B does not P".
    """
    u0 = _proto_unit_rx(body, named)
    # a unit with its point: "A's oa_damper", 'A "supply_air_temp"', "A supply_air_temp"
    u = (
        rf"(?:{u0}(?:['’]s(?:\s+[\w\-]+)?|\s+\"[\w\-]+\"|"
        rf"\s+(?!{_PROTO_VERBS}\b)[a-z][a-z0-9]*(?:_[a-z0-9]+)+)?)"
    )
    flags = re.I | re.S
    text = body.strip().rstrip(".;, ")
    # "the AHU-1 heat valve and the AHU-2 heat valve": the same words after each unit are its
    # part ("AHU-1's heat_valve and AHU-2's heat_valve")
    text = re.sub(
        rf"(?:\bthe\s+)?(?P<a>{u0})\s+(?P<w>(?!{_PROTO_VERBS}\b)[a-z][\w\-]*(?:\s+[a-z][\w\-]*)?)"
        rf"\s+(?P<j>and|&)\s+"
        rf"(?:the\s+)?(?P<b>{u0})\s+(?P=w)\b(?=\s+[A-Za-z])",
        lambda m: (
            f"{m.group('a')}'s {m.group('w').replace(' ', '_')} {m.group('j')} "
            f"{m.group('b')}'s {m.group('w').replace(' ', '_')}"
        ),
        text,
        flags=flags,
    )
    text = _proto_norm(text, u, flags)
    m = re.match(
        rf"^\W*(?:none|not\s+one|neither)\s+of\s+(?P<list>{u}(?:\s*(?:,|and|or)\s*{u})+)\s+"
        rf"(?P<pred>.+)$",
        text,
        flags,
    )
    if m is None:
        m = re.match(
            rf"^\W*n(?:or|either)\s+(?P<list>{u}\s+nor\s+{u})\s+(?P<pred>.+)$", text, flags
        )
    if m is not None:  # (round 11) "None of A, B and C P", "Nor A nor B P": each does not P
        xs = [_proto_clean(x) for x in re.findall(u, m.group("list"), flags)]
        if len(xs) == len(named):
            pred = m.group("pred").strip()
            return [(_proto_not(x, f"{x} {pred}", x), f"{x} {pred}") for x in xs]
    lab = re.match(r"^\W*(?P<label>[^:|]{2,60}?)\s*:\s*(?P<rest>.+)$", text, flags)
    if lab is not None and not re.search(u0, lab.group("label"), flags):
        # "The problem is the two loggers: A and B only have 19.1%": the rest split by these
        # forms, or "Unmet occupied hours: A 81%, B 100%": each unit's piece with the label
        sub = _proto_split(lab.group("rest"), named)
        if sub is not None and not any(isinstance(t, tuple) for t in sub):
            return sub
        pieces = [
            x.strip() for x in re.split(r"\s*[;,]\s*(?:and\s+)?|\s+and\s+", lab.group("rest"))
        ]
        pieces = [x for x in pieces if x]
        found = [re.findall(u0, x, flags) for x in pieces]
        if len(pieces) == len(named) and all(
            len(f) == 1 and len(x) > len(f[0]) + 2 for f, x in zip(found, pieces)
        ):
            return [f"{lab.group('label')}: {x}" for x in pieces]

    def clean(x: str) -> str:
        return x.replace('"', "").strip()

    def own(a: str, b: str) -> str:
        """B's part as A's is said: "B's" after "A's oa_damper" or "A supply_air_temp" is "B's
        oa_damper" ("B's supply_air_temp")."""
        noun = re.search(r"(?:['’]s)?\s+([\w\-]+)$", a)
        if b.endswith(("'s", "’s")) and noun is not None:
            return f"{b} {noun.group(1)}"
        return b

    def deny(a: str, b: str, pred: str):
        a, b = clean(a), clean(b)
        b = own(a, b)
        return [_proto_one(f"{a} {pred}"), (_proto_not(b, f"{a} {pred}", a), f"{b} {pred}")]

    # (round 11) "A, B and C ran X 100% of the hours, D 42%": the figures after a comma are
    # the first clause's with their own unit and figure ("D ran X 42% of the hours")
    peeled = list(
        re.finditer(
            rf"\s*,\s*(?:and\s+)?(?P<u>{u})\s+(?P<f>{_PROTO_FIG})(?=\s*(?:,|$))", text, flags
        )
    )
    if peeled and peeled[-1].end() == len(text):
        first = peeled[0].start()
        chain = [x for x in peeled if x.start() >= first]
        # the items must follow each other to the end
        ok = all(chain[i].end() == chain[i + 1].start() for i in range(len(chain) - 1))
        head = text[:first]
        tails = [(clean(x.group("u")), x.group("f")) for x in chain]
        head_units = {n for n in named if re.search(_proto_unit_rx(head, {n}), head, flags)}
        figs = list(re.finditer(_PROTO_FIG_RX, head))
        if ok and head_units and len(figs) == 1 and len(head_units) + len(tails) == len(named):
            sub = _proto_split(head, head_units) if len(head_units) > 1 else [head]
            if sub is not None and all(isinstance(t, str) for t in sub):
                head_m = re.match(rf"^\W*(?P<s>{u})\s+", sub[0], flags)
                fig = list(re.finditer(_PROTO_FIG_RX, sub[0]))
                rest = sub[0][head_m.end() :] if head_m is not None else ""
                f0 = next(iter(re.finditer(_PROTO_FIG_RX, rest)), None)
                # the first clause says what its figure is of ("ran X 100% of the hours"), not
                # a bare "A 81%" (a status list, read as one)
                if f0 is not None and len(fig) == 1 and re.search(r"[A-Za-z]", rest[: f0.start()]):
                    out_t = list(sub)
                    for unit, f in tails:
                        if _proto_fig_unit(f) != _proto_fig_unit(f0.group(0)):
                            return None
                        out_t.append(f"{unit} {rest[: f0.start()]}{f}{rest[f0.end() :]}")
                    return [_proto_one(t) for t in out_t]

    # (round 11) "Most of A, B and C P": a set of which more than half must hold
    m = re.match(r"^\W*most\s+of\s+(?P<rest>.+)$", text, flags)
    if m is not None:
        sub = _proto_split(m.group("rest"), named)
        if sub is None or not all(isinstance(t, str) for t in sub):
            return None
        return [_Most(t) for t in sub]

    # (round 11) "A's oa_damper (0.66) is more suspect than B's (0.68)": each unit's figure,
    # and the comparison read off the two figures (one that does not hold fails closed)
    m = re.match(
        rf"^\W*(?P<a>{u}(?:\s+[a-z][\w\-]*)?)\s*\(\s*(?P<x>{_PROTO_FIG})\s*\)\s+"
        r"(?:is|was|has|reads|scores|sits)"
        rf"\s+(?:a\s+)?(?P<cmp>{'|'.join(_PROTO_MORE | _PROTO_LESS)})\b"
        rf"(?P<adj>(?:\s+(?!than\b)[\w\-]+){{0,2}})\s+than\s+(?P<b>{u})\s*\(\s*(?P<y>{_PROTO_FIG})"
        r"\s*\)\W*$",
        text,
        flags,
    )
    if m is not None:
        x, y = _proto_num(m.group("x")), _proto_num(m.group("y"))
        up = m.group("cmp").lower() in _PROTO_MORE
        if set(m.group("adj").lower().split()) & _PROTO_INVERSE:
            up = not up
        if x is None or y is None or x == y or (x > y) != up:
            return None
        a, b = clean(m.group("a")), clean(m.group("b"))
        b = own(a, b)
        return [f"{a} reads {m.group('x')}", f"{b} reads {m.group('y')}"]

    # (round 11) "A's point disagrees with its reference rather than agreeing, as B's does":
    # "A's point disagrees with its reference", "B's point agrees with its reference"
    m = re.match(
        rf"^\W*(?P<a>{u})\s+(?P<v1>[a-z]+)\s+(?P<obj>.+?)\s*,?\s+rather\s+than\s+"
        rf"(?P<v2>[a-z]+)ing\s*,?\s+(?:as|like)\s+(?P<b>{u})\s+(?:does|did|do)\W*$",
        text,
        flags,
    )
    if m is not None:
        a, b = clean(m.group("a")), clean(m.group("b"))
        b = own(a, b)
        obj = m.group("obj").strip()
        return [f"{a} {m.group('v1')} {obj}", f"{b} {_proto_third(m.group('v2').lower())} {obj}"]

    contrast = (
        r"(?:unlike|in\s+comparison\s+(?:to|with)|compared\s+(?:to|with)|in\s+contrast\s+(?:to|with)|"
        r"as\s+opposed\s+to)"
    )
    for rx in (
        rf"^\W*{contrast}\s+(?P<b>{u})\s*,\s*(?P<a>{u})\s+(?P<pred>.+)$",
        rf"^\W*(?P<a>{u})\s+(?P<pred>.+?)\s*,?\s+{contrast}\s+(?P<b>{u})\W*$",
        rf"^\W*it\s+(?:is|was)\s+(?P<a>{u})\s*,\s*(?:and\s+)?not\s+(?P<b>{u})\s*,\s*that\s+"
        rf"(?P<pred>.+)$",
        rf"^\W*(?P<a>{u})\s*,\s*(?:and\s+)?not\s+(?P<b>{u})\s*,\s*(?P<pred>.+)$",
        rf"^\W*(?P<a>{u})\s*\(\s*not\s+(?P<b>{u})\s*\)\s*(?P<pred>.+)$",
        rf"^\W*(?P<a>{u})\s+(?P<pred>.+?)\s*,\s*(?:and\s+)?not\s+(?P<b>{u})\W*$",
        rf"^\W*(?P<a>{u})\s+(?P<pred>.+?)\s*\(\s*not\s+(?P<b>{u})\s*\)\W*$",
        rf"^\W*(?P<a>{u})\s+(?P<pred>.+?)\s+(?:rather\s+than|instead\s+of)\s+(?P<b>{u})\W*$",
    ):
        m = re.match(rx, text, flags)
        if m is not None:
            return deny(m.group("a"), m.group("b"), m.group("pred").strip().rstrip(".;,"))
    m = re.match(rf"^\W*(?P<a>{u})\s*,\s*like\s+(?P<b>{u})\s*,\s*(?P<pred>.+)$", text, flags)
    if m is not None:
        pred = m.group("pred").strip()
        return [_proto_one(f"{clean(m.group(x))} {pred}") for x in ("a", "b")]
    m = re.match(rf"^\W*neither\s+(?P<a>{u})\s+nor\s+(?P<b>{u})\s+(?P<pred>.+)$", text, flags)
    if m is not None:
        a, b, pred = clean(m.group("a")), clean(m.group("b")), m.group("pred").strip()
        return [(_proto_not(x, f"{x} {pred}", x), f"{x} {pred}") for x in (a, b)]
    if re.search(r"(?:,\s+and|;)\s+their\b", text, re.I):
        return None  # (round 11) "A and B P, and their N are x and y respectively": by clause
    item_u = rf"(?:{u}(?:\s*\([^()]*\))?)"
    lst = (
        rf"(?P<list>{item_u}(?:\s*,\s*{item_u})*\s*,?\s*(?:and|&)\s+(?:(?:on|at|for|of)\s+)?"
        rf"{item_u}|"
        rf"{item_u}(?:\s*,\s*{item_u})+(?=\s*[:|]|\s+[a-z]))"
    )
    m = re.match(rf"^\W*of\s+{lst}\s*,\s*(?:only\s+)?(?P<a>{u})\s+(?P<pred>.+)$", text, flags)
    if m is not None:
        subjects = [clean(x) for x in re.findall(u, m.group("list"), flags)]
        a = clean(m.group("a"))
        others = [x for x in subjects if x.lower() != a.lower()]
        if len(subjects) == len(named) and len(others) == len(subjects) - 1:
            pred = m.group("pred").strip()
            out: list = [_proto_one(f"{a} {pred}")]  # a clause, then (denial, what it denies)
            out += [(_proto_not(b, f"{a} {pred}", a), f"{b} {pred}") for b in others]
            return out
    m = re.search(lst, text, flags)
    if m is None:
        return None
    subjects = [clean(x) for x in re.findall(item_u, m.group("list"), flags)]
    units_only = [clean(x) for x in re.findall(u, m.group("list"), flags)]
    if len(subjects) != len(named) or len({x.lower() for x in units_only}) != len(subjects):
        return None
    before, after = text[: m.start()], text[m.end() :]
    # "The three chilled-water meters A, B and C ...", "Both AHUs, A and B, ...": a plural noun
    # before the list names it, it is no lead of each clause
    if re.fullmatch(
        r"\W*(?:the\s+)?(?:both|all|two|three|four|five)?\s*(?:[\w\-]+\s+){0,2}[\w\-]+s\W*",
        before,
        re.I,
    ) and not re.search(r"\b(?:on|of|at|for|in|is|are)\s*$", before, re.I):
        before = ""
        after = re.sub(r"^\s*,\s*", " ", after)
    at_start = not re.sub(r"(?i)\b(?:both|all|each\s+of)\b", "", before).strip(" ,:-*|")
    lead = re.sub(r"(?i)\b(?:both|all)\s*$", "", before)
    after = re.sub(r"^\s*[:|]\s*", " ", after)
    after = re.sub(r"^(\s*)(?:both|all|each)\b\s*", r"\1", after, flags=re.I)
    resp = re.search(r"\brespectively\b", text, re.I) is not None
    after = re.sub(r",?\s*\brespectively\b", "", after, flags=re.I)
    lead = re.sub(r",?\s*\brespectively\b", "", lead, flags=re.I)
    n = len(subjects)
    item = f"(?:{_PROTO_ITEM})"
    items_rx = rf"(?P<items>{item}(?:\s*,\s*{item}){{{n - 2}}}\s*,?\s*(?:and|&)\s+{item})"
    for where, piece in (("after", after), ("lead", lead)):
        im = re.search(items_rx, piece, flags)
        if im is None or not re.search(r"\d", im.group("items")):
            continue
        items = [
            x.strip() for x in re.split(r"\s*,\s*(?:and\s+)?|\s+(?:and|&)\s+", im.group("items"))
        ]
        items = [x for x in items if x]
        if len(items) != n:
            return None
        if not resp and not all(re.search(r"\d", x) for x in items):
            continue  # without "respectively" a list of figures only, in order
        out = []
        for x, it in zip(subjects, items):
            p2 = piece[: im.start()] + it + piece[im.end() :]
            if where == "after":
                clause = f"{lead}{x} {_proto_singular(p2.strip()) if at_start else p2.strip()}"
            else:
                clause = f"{p2}{x} {_proto_singular(after.strip())}"
            out.append(_proto_one(clause))
        return out
    if at_start:
        return [_proto_one(f"{x} {_proto_singular(after.strip())}") for x in subjects]
    # a set said anywhere else holds of each of its units: "Coverage is complete on A and B",
    # "The heat_valve points on A and B read 0 %"
    return [_proto_one(f"{lead}{x} {after.strip()}") for x in subjects]


def _proto_c(vis: str, mine: list, own: list, vocab, num, context, claims) -> tuple:
    """(C, the default since round 11) ``(reason, why)`` for a supported sentence that names
    more than one unit: supported only when it splits into one clause per unit, each with a
    claim of its own and each supported against the cited facts about its own unit. The forms
    of :func:`_proto_split` are tried first, then the clauses joined by ";", "but", ", and" ...
    each split by the forms in turn; a sentence that splits no way fails closed ("give each
    unit its own sentence")."""
    units = {u for fc in claims(list(context.ids())) for u in _units(fc)}
    named = _proto_units(vis, vocab, units)
    if len(named) < 2:
        return "", []
    fail = [
        f"it names {len(named)} units ({', '.join(sorted(named))}) and does not split into one "
        f"clause per unit with a claim of its own: {_PROTO_C_WHY}"
    ]
    body = _CITES.sub(" ", vis)
    u0 = _proto_unit_rx(body, named)
    # (round 11) "A and B differ: A P and B Q": the clauses after the lead
    body = re.sub(
        rf"^\W*{u0}(?:\s*(?:,|and)\s*{u0})+\s+(?:differ|are\s+different|disagree)\s*:\s*",
        "",
        body,
        flags=re.I,
    )
    pairs = _proto_cited_items(vis, vocab, units)  # [(clause, {unit})]
    denies: dict = {}  # (C=split) a denial -> what it denies
    most: set = set()  # (C=split) the clauses of a "most of" set
    split = _proto_split(body, named) if pairs is None else None
    if split is not None:
        for t in split:
            if isinstance(t, tuple):
                denies[t[0]] = t[1]
            elif isinstance(t, _Most):
                most.add(str(t))
        split = [t[0] if isinstance(t, tuple) else str(t) for t in split]
        pairs = [(t, _proto_units(t, vocab, units)) for t in split]
        if any(len(x) != 1 for _t, x in pairs):
            pairs = None
    if pairs is None:
        # clauses joined by ";", "but", "while", ", and" or a dash, each split by the forms
        coarse: list = []
        for x in _PROTO_C_COARSE.split(body):
            x = x.strip()
            if not x:
                continue
            u = _proto_units(x, vocab, units)
            if not u and coarse:
                # (round 11) "..., and their biases are +3.0 and +0.0 respectively": the
                # units before it, in order, each with its item
                order = [n for _t, us in coarse for n in sorted(us, key=body.lower().find)]
                before = []
                for n in dict.fromkeys(order):  # as the sentence spells it
                    sp = re.search(_proto_unit_rx(body, {n}), body, re.I)
                    before.append(sp.group(0).strip('"') if sp else n)
                their = _proto_their(x, before)
                if their is None:
                    coarse = []
                    break
                coarse += [(t, _proto_units(t, vocab, units)) for t in their]
                continue
            if len(u) == 1:
                coarse.append((_proto_one(x), u))
                continue
            sub = _proto_split(x, u) if u else None
            if sub is None:
                coarse = []
                break
            for t in sub:
                if isinstance(t, tuple):
                    denies[t[0]] = t[1]
                    t = t[0]
                elif isinstance(t, _Most):
                    most.add(str(t))
                coarse.append((str(t), _proto_units(t, vocab, units)))
        if len(coarse) > 1 and all(len(x) == 1 for _t, x in coarse):
            texts = _unelide([t for t, _u in coarse])
            pairs = [(t, x) for t, (_t, x) in zip(texts, coarse)]
    if pairs is None:
        cuts, at = [], 0
        for m in _PROTO_C_SPLIT.finditer(body):
            seg = body[at : m.start()]
            if seg.count("(") != seg.count(")") or seg.count('"') % 2:
                continue
            cuts.append((at, m.start()))
            at = m.end()
        cuts.append((at, len(body)))
        pieces: list = []  # [text, units]
        lead = ""
        for a, b in cuts:
            x = body[a:b].strip()
            if not x:
                continue
            u = _proto_units(x, vocab, units)
            if not u:
                if pieces:
                    pieces[-1][0] = body[pieces[-1][2] : b].strip()
                else:
                    lead = (lead + " " + x).strip()
                continue
            if lead:
                x, lead = f"{lead} {x}", ""
            pieces.append([x, u, a])
        more: list = []
        for x, u, a in pieces:
            sub = _proto_split(x, u) if len(u) > 1 else None
            if sub is None:
                more.append([x, u, a])
                continue
            for t in sub:
                if isinstance(t, tuple):
                    denies[t[0]] = t[1]
                    t = t[0]
                more.append([t, _proto_units(t, vocab, units), a])
        pieces = [[_proto_one(x), u, a] for x, u, a in more]
        if len(pieces) < 2 or any(len(u) != 1 for _x, u, _a in pieces):
            return "unsupported-claim", fail
        texts = _unelide([x for x, _u, _a in pieces])
        pairs = [(t, u) for t, (_x, u, _a) in zip(texts, pieces)]
    seen: set = set()
    most_n, most_ok = 0, 0  # (C=split) "most of": its clauses, and those supported
    most_why: list = []
    if {next(iter(u)) for _t, u in pairs} != set(named):
        return "unsupported-claim", fail  # every unit it names has a clause of its own
    for text, u in pairs:
        unit = next(iter(u))
        # (round 11) a unit may have more than one clause ("A and B have flat valves, and their
        # biases are +3.0 and +0.0 respectively"), each its own
        if (unit, text) in seen or not _proto_has_claim(text, vocab):
            return "unsupported-claim", fail
        seen.add((unit, text))
        if text in most:
            most_n += 1
        others = named - {unit}
        # its unit's facts: about it, or about no unit and naming it and none of the others
        # (a rule run's "AHU-2: fault" is no fact about AHU-1); a fact about no unit that names
        # none (a rule's parameters, a notice) stays
        ids = [
            fid
            for fid, fc in zip(own, mine)
            if unit in _units(fc)
            or (
                not _units(fc)
                and not any(fc.names(o) for o in others)
                and (fc.names(unit) or not any(fc.names(n) for n in units))
            )
        ]
        if not any(unit in _units(fc) or fc.names(unit) for fc in claims(ids)):
            return "unsupported-claim", [
                f"{unit!r}: no cited fact is about it alone, so its own clause is not "
                f"supported; {_PROTO_C_WHY}, citing its own facts"
            ]
        said = denies.get(text)
        if said is not None:
            # (C=split) what "not B" denies, read against B's own facts: one that states it
            # fails the sentence; a figure they give otherwise ("not B" of "A has a bias of
            # +3.0 °F"), or a verdict or direction they contradict ("the cited facts say
            # 'agrees'"), confirms the denial; anything else reads the denial itself
            r, w = _plain_problems(said, claims(ids), ids, vocab, num)
            if not r:
                return "unsupported-claim", [f"(clause about {unit}) a cited fact states it of it"]
            if r == "uncited-number" or any("the cited facts say" in x for x in w):
                continue
            if any("no cited fact gives a coverage of 100%" in x for x in w) and any(
                _PROTO_PART_COVERAGE.search(fc.said) for fc in claims(ids)
            ):
                continue  # (round 11) "full coverage, unlike B's": B's fact gives less
        r, w = _plain_problems(text, claims(ids), ids, vocab, num)
        if r and text in most:
            most_why.append(f"(clause about {unit}) " + "; ".join(w))
            continue
        if text in most:
            most_ok += 1
        if r:
            return r, [f"(clause about {unit}) " + "; ".join(w)]
    if most_n and most_ok * 2 <= most_n:
        return "unsupported-claim", [
            f"'most of': {most_ok} of the {most_n} units' clauses are supported, not more than "
            "half; " + "; ".join(most_why)
        ]
    return "", []


def _proto_cited_items(vis: str, vocab, units: set) -> list | None:
    """(C, round 11) A sentence whose items each carry their own citation ("The suspect ones
    are the AHU-1 OA damper [F2], the AHU-2 OA damper [F3] and the AHU-1 supply air temp
    [F4]"): one clause per item, the lead before the first item said with each ("The suspect
    ones are the AHU-2 OA damper"); None when the citations are not between the items."""
    cites = list(_CITES.finditer(vis))
    if len(cites) < 2:
        return None
    chunks, at = [], 0
    for m in cites:
        chunk = vis[at : m.start()]
        at = m.end()
        if chunk.strip(" \t,;"):
            chunks.append(chunk)
    if vis[at:].strip(" \t.;,!*_)"):
        return None  # words after the last citation: not a list of cited items
    if len(chunks) < 2:
        return None
    first = chunks[0]
    u0 = _proto_units(first, vocab, units)
    if len(u0) != 1:
        return None
    hit = re.search(_proto_unit_rx(first, u0), first, re.I)
    if hit is None:
        return None
    lead = first[: hit.start()]
    lead = re.sub(r"(?i)\bthe\s*$", "", lead).rstrip()
    out = [(" ".join(first.split()), u0)]
    for chunk in chunks[1:]:
        item = re.sub(r"(?i)^[\s,;]*(?:and\s+|&\s*|or\s+)?", "", chunk).strip()
        u = _proto_units(item, vocab, units)
        if len(u) != 1 or not item:
            return None
        word = re.match(r"\w+", item)
        if re.match(_proto_unit_rx(item, u) + r"|the\b", item, re.I):
            if lead:  # the lead said with the item ("..., the AHU-2 OA damper")
                item = f"{lead} {item}"
        elif word and re.search(rf"\b{re.escape(word.group(0))}\s*$", lead, re.I):
            # "... on AHU-1 [L1] and on AHU-2 [L3]": the lead up to its own "on"
            item = f"{lead[: -len(word.group(0))].rstrip()} {item}"
        else:
            return None  # not an item of the same list: the forms read it
        out.append((" ".join(item.split()), u))
    return out


#: (C=split) a coverage below 100% in a fact's text
_PROTO_PART_COVERAGE = re.compile(r"coverage\s+(?:of\s+)?(?!100(?:\.0+)?\s*%)\d+(?:\.\d+)?\s*%")


def _proto_their(piece: str, before: list) -> list | None:
    """(C=split) "their "supply_air_temp" biases are +3.0 and +0.0 respectively", said after a
    set of the units ``before`` (in order): one clause per unit, "A's supply_air_temp bias is
    +3.0"; None when it is not that form or the items are not one per unit."""
    m = re.match(
        r"^\W*their\s+(?P<noun>.+?)\s+(?:are|were|read)\s+(?P<items>.+?)\s*,?\s+respectively\W*$",
        piece,
        re.I,
    )
    if m is None or len(before) < 2:
        return None
    items = [x.strip() for x in re.split(r"\s*,\s*(?:and\s+)?|\s+(?:and|&)\s+", m.group("items"))]
    items = [x for x in items if x]
    if len(items) != len(before):
        return None
    words = m.group("noun").replace('"', "").split()
    last = words[-1]
    last = last[:-2] if last.endswith("ses") else last[:-1] if last.endswith("s") else last
    noun = " ".join([*words[:-1], last])
    return [f"{n}'s {noun} is {x}" for n, x in zip(before, items)]


# ----- A: default-deny on parse coverage

#: the word lists whose words the checker reads (compares with the cited facts): a word of
#: one of them is consumed by a recognised construct
_PROTO_READ_LISTS = (
    "_VERDICT _ASSURANCE _SUPERLATIVE _BEST _SEVERE _FLIP _VALUE_VERDICT _DIRECTION "
    "_VALUE_DIRECTION _POLAR _OPPOSITE _QUANT _NEG _HYPO _CLAIM_WORDS _UNITS _DEGREE _NOUNS "
    "_FAMILY _TRUST_CLASSES _ORDINAL_WORDS _ORDINAL_N _RANKED _COMPLETE _TIME_WORDS _WHEN_NOUNS "
    "_MONTHS _SEASONS _SITE_WORDS _CUE_BEFORE _CUE_AFTER _CUE_NOUNS _SUBJECT_CUES _CUE_THAN "
    "_COMPARISONS _SHARE_WORDS _DOWN_WORDS _FALL_WORDS _USE_VERBS _ENERGY _READS _OF_TOTAL "
    "_LABELS _SETTING _SYNONYM _CHECK_VERDICTS _VERDICT_WORD _ZEROS _ELSEWHERE _COMPLETE_STEMS "
    "_SHOWS _RESULT_NOUNS _PLACE _SPAN_KEYS"
).split()
#: words the checker reads through a phrase or a pattern rather than a list: the point roles,
#: the sides of a valve, causes, time spans, coverage words and the words of a claim of
#: checking (every such sentence is screened)
_PROTO_READ_WORDS = (
    "supply discharge return mixed outdoor outside air heating heat cooling cool hot chilled "
    "water valve setpoint set sat rat mat oat hw chw hhw dx reheat preheat steam boiler "
    "refrigerant accounts account accounted due caused cause because attributable responsible "
    "results comparable consistent clear fix resolve remove eliminate size magnitude throughout "
    "whole entire full fully complete continuous continuously uninterrupted unbroken seamless "
    "coverage covered covers logged recorded trended sampled captured missing gap gaps free "
    "round year-round checked verified validated supported grounded confirmed substantiated "
    "vetted audited corroborated certified reviewed approved cleared backed span spans window "
    "windows respectively"
).split()
#: (A) neutral words: they name a thing, join or frame a claim, and state nothing a fact must
#: support. Explicit, so that the strip budget can be argued word by word.
_PROTO_NEUTRAL = (
    # copulas, auxiliaries, light verbs
    "is are was were be been being has have had having does did do get gets got make makes "
    "made shows shown show showed appear appears seem seems remain remains stay stays "
    "look looks become became gives give given said says "
    # things a sentence is about (the names themselves are read as names)
    "unit units equipment equip point points sensor sensors rule rules result results value "
    "values reading readings data trend trends signal signals rule's unit's system systems "
    "ahu ahus air-handler handler handlers rtu rtus vav vavs fcu fcus meter meters logger "
    "loggers chiller chillers pump pumps fan fans damper dampers coil coils valves component "
    "actuator site sites building zone zones space spaces facility facilities "
    "temperature temp pressure flow humidity position command status state "
    # framing
    "overall total summary note notes result according per each respectively currently "
    "also both either measured observed reported recorded shown listed given found here there "
    "case cases item items one ones part parts side kind type "
    # time
    "today now period periods day days hour hours week weeks month months year years time "
    "times during between since until from to window"
).split()


def _proto_stems(words) -> frozenset:
    out = set()
    for w in words:
        w = str(w).lower()
        out.add(w)
        out.update(_content(w))
        out.add(_stem(w))
    return frozenset(out)


_PROTO_KNOWN: dict = {}


def _proto_known() -> tuple:
    """(A) ``(read, neutral)`` stems, built once."""
    if not _PROTO_KNOWN:
        g = globals()
        read: list = list(_PROTO_READ_WORDS) + list(_WORD_NUM)
        for name in _PROTO_READ_LISTS:
            read += [str(w) for w in g[name]]
        for a, b in _CAUSAL:
            read += [a, b]
        _PROTO_KNOWN["read"] = _proto_stems(w for x in read for w in str(x).split())
        _PROTO_KNOWN["neutral"] = _proto_stems(_PROTO_NEUTRAL)
    return _PROTO_KNOWN["read"], _PROTO_KNOWN["neutral"]


def _proto_a(vis: str, vocab, facts: list) -> tuple:
    """(prototype A) ``(reason, why)``: a sentence passes only if every content word is read
    by the checker, neutral, or (unless ``CAMBER_CITE_A=strict``) used by a cited fact."""
    read, neutral = _proto_known()
    echo: set = set()
    if _proto("A") != "strict":
        for fc in facts:
            hay = " ".join([str(getattr(fc, "hay", "") or "")])
            for w in re.findall(r"[a-z]+", hay.lower()):
                echo.add(w)
                echo.add(_stem(w))
            echo |= set(fc.claims.words)
    p = _parse(vis, vocab)
    unread: list = []
    for kind, raw, _a, _b in p.toks:
        if kind != "word" or raw.startswith("QQ"):
            continue
        for st in _content(raw):
            if st in read or st in neutral or st in echo:
                continue
            if raw.lower() in read or raw.lower() in neutral or raw.lower() in echo:
                continue
            unread.append(raw)
            break
    if not unread:
        return "", []
    said = list(dict.fromkeys(unread))
    words = ", ".join(repr(w) for w in said)
    one = len(said) == 1
    return "unsupported-claim", [
        f"{words}: the checker does not read {'this word' if one else 'these words'} and no "
        f"cited fact uses {'it' if one else 'them'}, so the sentence is not supported "
        "(default-deny); say it in the words of a cited fact, or quote the fact"
    ]


def check(
    text: str,
    context,
    *,
    strict: bool = True,
    source: str = "llm",
    require_cite_each_sentence: bool = False,
    notices=(),
) -> Grounded:
    """Verify (and in ``strict`` mode repair) ``text`` against ``context``'s fact whitelist.

    ``require_cite_each_sentence`` (0.107, #194): a sentence without a resolving ``[id]`` is
    flagged ``uncited-sentence`` (and dropped in ``strict`` mode), and a sentence's claims must
    trace to the facts it cites itself rather than to any fact cited anywhere in ``text``.
    ``notices`` (0.112): banner texts whose ``NOTICE:`` line is kept and not judged.
    """
    text = text or ""
    all_ids = set(context.ids())
    unknown = [c for c in extract_cites(_visible(text)) if c not in all_ids]
    flagged: list = [{"reason": "unknown-citation", "text": c} for c in unknown]
    bad = [
        j
        for j in _judge(text, context, per_sentence=require_cite_each_sentence, notices=notices)
        if j.reason
    ]
    flagged += [{"reason": j.reason, "text": j.text, "why": "; ".join(j.why)} for j in bad]
    out_text = _rebuild(text, bad, unknown).strip() if strict else text
    cited = [c for c in extract_cites(_visible(out_text)) if c in all_ids]
    facts = [context.by_id(c) for c in cited]
    return Grounded(
        text=out_text,
        cited=cited,
        facts=[f for f in facts if f is not None],
        grounded=not unknown and not bad,
        flagged=flagged,
        source=source,
    )
