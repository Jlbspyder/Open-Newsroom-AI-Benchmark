"""Small WebVTT importer and human correction queue; no inference or paid services."""
import copy
import hashlib
import html
import re
import urllib.error
import urllib.request
from typing import Literal

from pydantic import Field

from .annotations import Fields, LOCK, ROOT, SEED, now, web_url
from .scoring import load

CAPTIONS_URL = "https://longbeach.granicus.com/videos/11270/captions.vtt"
FIXTURE = ROOT / "data/fixtures/caption-ingestion-synthetic.vtt"
SYNTHETIC_SEED = ROOT / "data/fixtures/caption-ingestion-synthetic.json"
MAX_BYTES = 1_000_000
DEFAULT_START = "01:05:17.606"
DEFAULT_END = "01:12:35.946"
TIME = re.compile(r"(?:(\d{2,}):)?(\d{2}):(\d{2})\.(\d{3})$")


class Ingest(Fields):
    expected_revision: int = Field(ge=0)
    reviewer: str = Field(min_length=1, max_length=200)
    start: str = DEFAULT_START
    end: str = DEFAULT_END


class CueChange(Fields):
    cue_id: str = Field(max_length=30)
    text: str = Field(min_length=1, max_length=10000)


class ResolveFlag(Fields):
    expected_revision: int = Field(ge=0)
    reviewer: str = Field(min_length=1, max_length=200)
    flag_id: str = Field(max_length=100)
    decision: Literal["confirmed", "corrected", "uncertain"]
    notes: str = Field(min_length=1, max_length=10000)
    changes: list[CueChange] = Field(default_factory=list, max_length=500)


def milliseconds(value):
    match = TIME.fullmatch(value)
    if not match:
        raise ValueError("Use a timestamp such as 01:05:17.606 (or 05:17.606).")
    hours, minutes, seconds, fraction = match.groups()
    if int(minutes) > 59 or int(seconds) > 59:
        raise ValueError("Timestamp minutes and seconds must be between 00 and 59.")
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(fraction)


def timestamp(ms):
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{fraction:03}"


def clean_text(text):
    # Only presentation markup, HTML entities and whitespace. No spelling, numbers,
    # punctuation, speaker guesses, missing words or negation are repaired.
    text = re.sub(r"<v(?:\.[^ >]+)*\s+([^>]+)>", lambda m: m[1] + ": ", text)
    text = re.sub(r"</?(?:b|i|u|c(?:\.[^ >]+)*|v|lang(?:\s+[^>]+)?)>", "", text)
    text = re.sub(r"<(?:\d{2,}:)?\d{2}:\d{2}\.\d{3}>", "", text)
    return " ".join(html.unescape(text).split())


def parse_vtt(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError("Caption file exceeds the one-megabyte import limit.")
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError as error:
        raise ValueError("Expected UTF-8 WebVTT captions.") from error
    if not re.match(r"^WEBVTT(?:[ \t].*)?\n", text):
        raise ValueError("The response is not a WebVTT caption file.")
    cues = []
    for block in re.split(r"\n[ \t]*\n", text):
        lines = block.splitlines()
        if not lines or lines[0].startswith(("WEBVTT", "NOTE", "STYLE", "REGION")):
            continue
        line = next((i for i, value in enumerate(lines[:2]) if "-->" in value), None)
        if line is None:
            raise ValueError("Unrecognised caption block; original retained, import stopped rather than silently dropping text.")
        timing = re.fullmatch(r"(\S+)\s+-->\s+(\S+)(.*)", lines[line])
        if not timing:
            raise ValueError("Malformed caption timing line.")
        start, end = milliseconds(timing[1]), milliseconds(timing[2])
        original = "\n".join(lines[line + 1:])
        cleaned = clean_text(original)
        cues.append({"id": f"cue-{len(cues) + 1:05}", "source_id": lines[0] if line else None,
                     "start_ms": start, "end_ms": end, "timing_line": lines[line],
                     "original": original, "cleaned": cleaned, "text": cleaned,
                     "formatting_changed": original != cleaned})
    if not cues:
        raise ValueError("No caption cues were found.")
    return cues


def overlaps(cue, start, end):
    return cue["start_ms"] < end and max(cue["start_ms"] + 1, cue["end_ms"]) > start


def render(cues, original=False):
    return "\n\n".join(f"[{timestamp(c['start_ms'])} --> {timestamp(c['end_ms'])}]\n{c['original'] if original else c['text']}" for c in cues)


def fetch_official():
    # Fixed URL, no caller-supplied network destination and no redirect following.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, request, response, code, message, headers, newurl):
            return None
    try:
        opener = urllib.request.build_opener(NoRedirect)
        request = urllib.request.Request(CAPTIONS_URL, headers={"User-Agent": "ONAB-local-caption-review/1.0"})
        with opener.open(request, timeout=25) as response:
            raw = response.read(MAX_BYTES + 1)
    except (OSError, urllib.error.URLError) as error:
        raise ValueError("Municipal captions could not be retrieved. No transcript was changed; retry after checking the official source.") from error
    if len(raw) > MAX_BYTES:
        raise ValueError("Municipal caption response exceeds the import limit.")
    return raw


# The known issues are review prompts, not findings or proposed corrections.
# Times come from the Phase 2 investigation and remain unverified against audio.
ISSUES = [
    ("boundary-start", "boundary", "01:05:05.000", "01:05:42.000", "Confirm the beginning: exclude the previous item's vote and retain this item's introduction. Chapter marker is early."),
    ("staff-speaker", "speaker", "01:05:41.000", "01:06:04.000", "Identify the staff speaker using the recording and contemporaneous records; do not infer a name from generic caption markers."),
    ("history", "financial", "01:05:57.000", "01:06:20.000", "Verify the historical year, initial grant and historical lending total. Different document time periods are not automatically contradictions."),
    ("loan-terms", "financial", "01:06:21.000", "01:06:48.000", "Check the loan maximum, upper-bound wording, repayment years and employee limit. Do not repair damaged words by guessing."),
    ("eligibility", "wording", "01:06:47.000", "01:07:04.000", "Listen for missing negation in the SBA eligibility discussion and verify nonprofit/for-profit wording."),
    ("implementation", "wording", "01:07:04.000", "01:07:34.000", "Confirm emergency-period operation, borrower assistance and repayment expectations; distinguish plans from guarantees."),
    ("fees-interest", "financial", "01:08:54.000", "01:09:20.000", "Verify who described fees, deferment and the interest cap. Compare the 2.5% caption description with the staff report's 2.44% without silently substituting either."),
    ("mover-seconder", "speaker", "01:09:19.000", "01:10:05.000", "Verify the mover and seconder and their identities; distinguish support from the final decision."),
    ("council-speakers", "speaker", "01:10:05.000", "01:11:52.000", "Confirm the speakers in the Austin/Pearce discussion; names in captions are not verified turn labels."),
    ("boundary-end", "boundary", "01:11:49.000", "01:12:43.000", "Check all nine roll-call responses and the final motion outcome. Retain the outcome; exclude the next leases item. The next chapter marker cuts into this vote."),
]


def checklist(context, selected, start, end):
    flags = []
    for ident, kind, first, last, question in ISSUES:
        a, b = milliseconds(first), milliseconds(last)
        flags.append({"id": ident, "kind": kind, "start": first, "end": last, "question": question,
                      "cue_ids": [c["id"] for c in context if overlaps(c, a, b)],
                      "decision": "pending", "notes": "", "reviewer": None, "reviewed_at": None})
    previous = None
    for cue in selected:
        problem = None
        if cue["end_ms"] <= cue["start_ms"]:
            problem = "Cue ends before or at its start. Listen for actual timing; the importer preserved the supplied times."
        elif previous and cue["start_ms"] < previous["end_ms"]:
            problem = "Cue overlaps or precedes the prior cue. Verify repeated text/timing; nothing was deduplicated or reordered."
        if not cue["text"].strip():
            problem = "This cue contains no readable text. Check the recording; do not invent missing speech."
        if problem:
            flags.append({"id": "timing-" + cue["id"], "kind": "timing", "start": timestamp(cue["start_ms"]),
                          "end": timestamp(max(cue["end_ms"], cue["start_ms"] + 1000)), "question": problem,
                          "cue_ids": [cue["id"]], "decision": "pending", "notes": "", "reviewer": None, "reviewed_at": None})
        previous = cue
    if not any(re.search(r"motion\s+carries", c["text"], re.I) for c in selected):
        flags.append({"id": "missing-outcome", "kind": "boundary", "start": timestamp(start), "end": timestamp(end),
                      "question": "No motion-carries wording was located. Confirm the final decision is retained, or adjust the range; do not infer passage.",
                      "cue_ids": [c["id"] for c in selected[-4:]], "decision": "pending", "notes": "", "reviewer": None, "reviewed_at": None})
    return flags


def suggest(doc):
    ingestion = doc["ingestion"]
    selected = [c for c in ingestion["cues"] if c["selected"]]
    text = render(selected)
    suggestions = []
    # Original fact locations are persistent retrieval hints, not truth labels.
    hints = {f["id"]: f["location"] for f in load(SEED)["facts"]}
    for fact in doc["facts"]:
        hint = hints.get(fact["id"], fact["location"])
        windows = re.findall(r"(\d{2}:\d{2}:\d{2})\s*[–-]\s*(\d{2}:\d{2}:\d{2})", hint)
        hits = [i for i, cue in enumerate(selected) if any(overlaps(cue, milliseconds(a + ".000") - 1500, milliseconds(b + ".000") + 1500) for a, b in windows)]
        if not hits:
            suggestions.append({"fact_id": fact["id"], "status": "no_match", "excerpt": "", "location": hint,
                                "cue_ids": [], "method": "No matching caption time window; manual evidence search required."})
            continue
        # A contiguous range remains an exact substring of the intended input.
        # Multi-part claims may span much of the item; no artificial joined quote.
        cues = selected[min(hits):max(hits) + 1]
        excerpt = render(cues)
        if excerpt not in text or len(excerpt) > 20000:
            raise ValueError("Suggested evidence exceeds the supported excerpt length.")
        suggestions.append({"fact_id": fact["id"], "status": "proposed", "excerpt": excerpt,
                            "location": timestamp(cues[0]["start_ms"]) + "–" + timestamp(cues[-1]["end_ms"]),
                            "cue_ids": [c["id"] for c in cues], "method": "Caption time-window locator only; not a semantic support judgment."})
    ingestion["suggestions"] = suggestions


def validate_review(doc):
    ingestion = doc.get("ingestion")
    if not ingestion:
        return
    if any(f["decision"] == "pending" or (f["kind"] == "boundary" and f["decision"] == "uncertain") for f in ingestion["flags"]):
        raise ValueError("Resolve the listening checklist and confirm the boundaries before marking the transcript reviewed or freezing.")


class CaptionWorkflow:
    def __init__(self, store, synthetic=False):
        self.store, self.synthetic = store, synthetic

    def ingest(self, request: Ingest):
        with LOCK:
            doc = self.store.check(request.expected_revision)
            if not request.reviewer.strip():
                raise ValueError("Enter the operator's name.")
            if self.synthetic != (doc["kind"] == "synthetic-caption-workspace"):
                raise ValueError("Synthetic and real workspaces must remain separate.")
            source = doc["source"]
            if not self.synthetic and (source["rights_status"] != "cleared" or not source["rights_notes"].strip() or not web_url(source["rights_evidence_url"])):
                raise ValueError("Document applicable source usage clearance before fetching or retaining official captions. Use the separate synthetic preview meanwhile.")
            start, end = milliseconds(request.start), milliseconds(request.end)
            if start >= end or end - start > 20 * 60 * 1000:
                raise ValueError("Choose a positive agenda range no longer than 20 minutes.")
            before = {"source": copy.deepcopy(source), "ingestion": copy.deepcopy(doc.get("ingestion")), "facts": copy.deepcopy(doc["facts"])}
            prior = doc.get("ingestion")
            if prior:
                raw = (self.store.folder / "captions" / (prior["raw_sha256"] + ".vtt")).read_bytes()
                if hashlib.sha256(raw).hexdigest() != prior["raw_sha256"]:
                    raise ValueError("Saved original caption checksum mismatch; import stopped.")
            else:
                raw = FIXTURE.read_bytes() if self.synthetic else fetch_official()
            cues = parse_vtt(raw)
            if not any(overlaps(c, start, end) for c in cues):
                raise ValueError("No cues overlap the requested range; no workspace changes made.")
            previous = {c["id"]: c for c in prior["cues"]} if prior else {}
            context = [c for c in cues if overlaps(c, start - 20000, end + 20000)]
            for cue in context:
                cue["selected"] = overlaps(cue, start, end)
                if cue["id"] in previous:
                    cue["text"] = previous[cue["id"]]["text"]
            selected = [c for c in context if c["selected"]]
            digest = hashlib.sha256(raw).hexdigest()
            doc["ingestion"] = {"kind": "synthetic" if self.synthetic else "official-municipal-captions",
                                "usage_basis_at_import": {k: source.get(k) for k in ["rights_status", "rights_notes", "rights_evidence_url", "reviewer", "reviewed_at"]},
                                "source_url": "synthetic-fixture://caption-ingestion" if self.synthetic else CAPTIONS_URL,
                                "retrieved_at": prior["retrieved_at"] if prior else now(), "raw_sha256": digest,
                                "raw_file": "captions/" + digest + ".vtt", "parser_version": "webvtt-format-only-v1",
                                "start": timestamp(start), "end": timestamp(end), "cues": context,
                                "flags": checklist(context, selected, start, end),
                                "suggestions": prior.get("suggestions", []) if prior else [],
                                "corrections": prior["corrections"] if prior else [],
                                "formatting_changes": sum(c["formatting_changed"] for c in selected)}
            source.update(transcript_original=render(selected, original=True), transcript_reviewed=render(selected),
                          transcript_status="pending", reviewer=None, reviewed_at=None,
                          boundary_notes=f"Proposed range {timestamp(start)}–{timestamp(end)}. Complete overlapping cues retained without changing their times; human boundary review pending.",
                          correction_notes="Formatting-only import: caption styling/entities/whitespace cleaned. No substantive automatic corrections. See structured listening checklist and correction history.")
            if self.synthetic:
                for flag in doc["ingestion"]["flags"]:
                    flag["question"] = "SYNTHETIC TEST: " + flag["question"].replace("Austin/Pearce", "fictional councillor").replace("2.5%", "4.5%").replace("2.44%", "4.44%")
            self.refresh(doc)
            folder = self.store.folder / "captions"
            folder.mkdir(parents=True, exist_ok=True)
            raw_path = folder / (digest + ".vtt")
            if not raw_path.exists():
                with raw_path.open("xb") as handle:
                    handle.write(raw)
            elif raw_path.read_bytes() != raw:
                raise ValueError("Original caption archive differs from its checksum.")
            return self.store.record(doc, request.reviewer, "captions:synthetic-import" if self.synthetic else "captions:official-import", before,
                                     {"raw_sha256": digest, "start": timestamp(start), "end": timestamp(end), "suggestions": doc["ingestion"]["suggestions"]})

    @staticmethod
    def refresh(doc):
        ingestion = doc["ingestion"]
        old = {s["fact_id"]: s for s in ingestion.get("suggestions", [])}
        doc["source"]["transcript_reviewed"] = render([c for c in ingestion["cues"] if c["selected"]])
        doc["source"].update(transcript_status="pending", reviewer=None, reviewed_at=None)
        suggest(doc)
        for fact in doc["facts"]:
            suggestion = next(s for s in ingestion["suggestions"] if s["fact_id"] == fact["id"])
            # Never overwrite manually supplied evidence. Refresh only an empty field
            # or a previously auto-filled suggestion; a human still checks support.
            if not fact["transcript_excerpt"] or fact["transcript_excerpt"] == old.get(fact["id"], {}).get("excerpt"):
                fact.update(transcript_excerpt=suggestion["excerpt"], location=suggestion["location"],
                            source_url=doc["meeting"]["recording_url"])
            if fact["status"] == "approved":
                fact.update(status="pending", reviewer=None, reviewed_at=None)
            fact["input_supported"] = "unknown"

    def resolve(self, request: ResolveFlag):
        with LOCK:
            doc = self.store.check(request.expected_revision)
            ingestion = doc.get("ingestion")
            if not ingestion:
                raise ValueError("Import captions first.")
            if not request.reviewer.strip() or not request.notes.strip():
                raise ValueError("A reviewer and listening notes are required.")
            flag = next((f for f in ingestion["flags"] if f["id"] == request.flag_id), None)
            if not flag:
                raise ValueError("Unknown listening-checklist item.")
            if request.decision != "corrected" and request.changes:
                raise ValueError("Use the corrected decision when changing wording.")
            if request.decision == "corrected" and not request.changes:
                raise ValueError("Provide the actual correction, or confirm without changing wording. Change boundaries with the range controls.")
            before = copy.deepcopy(ingestion)
            cues = {c["id"]: c for c in ingestion["cues"]}
            changed = set()
            for change in request.changes:
                if change.cue_id not in flag["cue_ids"] or change.cue_id in changed:
                    raise ValueError("Corrections must use distinct cues from the selected checklist item.")
                cue = cues[change.cue_id]
                if not change.text.strip() or change.text == cue["text"]:
                    raise ValueError("A correction must contain changed, nonempty wording; use an explicit unclear/inaudible marker when appropriate.")
                ingestion["corrections"].append({"cue_id": cue["id"], "start": timestamp(cue["start_ms"]), "end": timestamp(cue["end_ms"]),
                                                  "before": cue["text"], "after": change.text, "notes": request.notes,
                                                  "reviewer": request.reviewer.strip(), "at": now()})
                cue["text"] = change.text
                changed.add(cue["id"])
            for other in ingestion["flags"]:
                if other is not flag and changed.intersection(other["cue_ids"]):
                    other.update(decision="pending", reviewer=None, reviewed_at=None)
            flag.update(decision=request.decision, notes=request.notes, reviewer=request.reviewer.strip(), reviewed_at=now())
            self.refresh(doc)
            return self.store.record(doc, request.reviewer, "captions:review:" + request.decision, before, copy.deepcopy(ingestion))
