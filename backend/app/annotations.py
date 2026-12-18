"""Local, human-operated annotation drafts. Never writes public benchmark results."""
import copy
import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field

from .scoring import ROOT, load

SEED = ROOT / "data/candidates/longbeach-20200414-20-0310.json"
LOCAL = ROOT / "data/local-admin"
LOCK = threading.RLock()


class Fields(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Fact(Fields):
    id: str = Field(pattern=r"^lb-20200414-[a-zA-Z0-9-]{1,60}$")
    statement: str = Field(min_length=1, max_length=5000)
    categories: list[str] = Field(min_length=1, max_length=5)
    transcript_excerpt: str = Field(max_length=20000)
    source_url: str = Field(max_length=3000)
    location: str = Field(max_length=1000)
    input_supported: Literal["unknown", "yes", "no"]
    completeness: bool
    status: Literal["pending", "approved", "rejected", "uncertain"]
    notes: str = Field(max_length=10000)


class FactEdit(Fields):
    expected_revision: int = Field(ge=0)
    reviewer: str = Field(min_length=1, max_length=200)
    action: Literal["save", "approve", "reject", "uncertain"]
    fact: Fact


class Source(Fields):
    rights_status: Literal["pending", "cleared", "restricted"]
    rights_notes: str = Field(max_length=10000)
    rights_evidence_url: str = Field(max_length=3000)
    transcript_original: str = Field(max_length=200000)
    transcript_reviewed: str = Field(max_length=200000)
    transcript_status: Literal["pending", "reviewed"]
    correction_notes: str = Field(max_length=20000)
    boundary_notes: str = Field(max_length=10000)
    external_processing: bool = False
    external_providers: list[Literal["openai", "anthropic", "gemini"]] = Field(default_factory=list)
    external_usage_notes: str = Field(default="", max_length=10000)


class SourceEdit(Fields):
    expected_revision: int = Field(ge=0)
    reviewer: str = Field(min_length=1, max_length=200)
    source: Source


class Freeze(Fields):
    expected_revision: int = Field(ge=0)
    reviewer: str = Field(min_length=1, max_length=200)
    notes: str = Field(min_length=1, max_length=10000)


class Conflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def web_url(value):
    parsed = urlparse(value)
    return parsed.scheme in {"https", "http"} and bool(parsed.hostname) and not parsed.username


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


class Store:
    def __init__(self, folder=LOCAL, seed=SEED):
        self.folder, self.seed = Path(folder), Path(seed)

    def read(self):
        path = self.folder / "workspace.json"
        return load(path if path.exists() else self.seed)

    def check(self, revision):
        doc = self.read()
        if revision != doc["revision"]:
            raise Conflict("Another save changed this workspace. Reload before editing again.")
        return doc

    def persist(self, doc):
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / "workspace.json"
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, path)

    def record(self, doc, actor, action, before, after):
        if not actor.strip():
            raise ValueError("Enter the human reviewer's name.")
        doc["revision"] += 1
        doc["history"].append({"revision": doc["revision"], "at": now(), "reviewer": actor.strip(),
                               "action": action, "before": before, "after": after})
        self.persist(doc)
        return doc

    def fact(self, edit: FactEdit):
        with LOCK:
            doc = self.check(edit.expected_revision)
            fact = edit.fact.model_dump()
            allowed = {c["id"] for c in load(ROOT / "data/categories.json")["categories"]}
            if not set(fact["categories"]) <= allowed or len(set(fact["categories"])) != len(fact["categories"]):
                raise ValueError("Choose distinct categories from the current evaluation criteria.")
            if not fact["statement"].strip() or not web_url(fact["source_url"]) or not fact["location"].strip():
                raise ValueError("A factual statement, HTTP(S) source URL and page/time location are required.")
            old = next((f for f in doc["facts"] if f["id"] == fact["id"]), None)
            if fact["transcript_excerpt"].strip() and doc["source"]["rights_status"] != "cleared":
                raise ValueError("Clear the intended source use before storing transcript excerpts.")
            fact["status"] = {"save": "pending", "approve": "approved", "reject": "rejected", "uncertain": "uncertain"}[edit.action]
            if edit.action == "approve":
                self.validate_approved(fact, doc["source"])
            fact["reviewer"] = edit.reviewer.strip() if edit.action != "save" else None
            fact["reviewed_at"] = now() if edit.action != "save" else None
            if old:
                doc["facts"][doc["facts"].index(old)] = fact
            else:
                doc["facts"].append(fact)
            return self.record(doc, edit.reviewer, "fact:" + edit.action, old, fact)

    @staticmethod
    def validate_source(source):
        if source["rights_status"] != "cleared":
            raise ValueError("Source usage has not been cleared for the intended use.")
        if not source["rights_notes"].strip() or not web_url(source["rights_evidence_url"]):
            raise ValueError("Document the permission or usage basis and its evidence URL.")
        if source["transcript_status"] != "reviewed" or not source["transcript_reviewed"].strip():
            raise ValueError("A human must review the intended transcript first.")
        if not source["transcript_original"].strip() or not source["boundary_notes"].strip() or not source["correction_notes"].strip():
            raise ValueError("Preserve the original transcript and document boundaries and correction checks.")

    @classmethod
    def validate_approved(cls, fact, source):
        cls.validate_source(source)
        excerpt = fact["transcript_excerpt"]
        if fact["input_supported"] != "yes" or not excerpt.strip() or excerpt not in source["transcript_reviewed"]:
            raise ValueError("Approval needs an exact excerpt from the reviewed model input and confirmed input support.")

    def source(self, edit: SourceEdit):
        with LOCK:
            doc = self.check(edit.expected_revision)
            before, source = doc["source"], edit.source.model_dump()
            if doc.get("ingestion"):
                if source["transcript_original"] != before["transcript_original"] or source["transcript_reviewed"] != before["transcript_reviewed"]:
                    raise ValueError("Use the timestamped checklist to correct imported wording, or the range controls to change boundaries. Original captions cannot be edited.")
                if source["transcript_status"] == "reviewed":
                    from .captions import validate_review
                    validate_review(doc)
            if source["rights_status"] != "cleared" and (source["transcript_original"].strip() or source["transcript_reviewed"].strip()):
                raise ValueError("Do not save source text until its intended local use is cleared. Remove text before revoking clearance.")
            if source["rights_status"] == "cleared" and (not source["rights_notes"].strip() or not web_url(source["rights_evidence_url"])):
                raise ValueError("A clearance requires documented usage terms and an evidence URL.")
            if source["transcript_status"] == "reviewed":
                self.validate_source(source)
            source["reviewer"] = edit.reviewer.strip()
            source["reviewed_at"] = now()
            # Any source edit requires explicit reapproval against the current input.
            for fact in doc["facts"]:
                if fact["status"] == "approved":
                    fact.update(status="pending", reviewer=None, reviewed_at=None)
            doc["source"] = source
            return self.record(doc, edit.reviewer, "source:update (approved facts reset)", before, source)

    def freeze(self, request: Freeze):
        with LOCK:
            doc = self.check(request.expected_revision)
            if doc["kind"] == "synthetic-caption-workspace":
                raise ValueError("Synthetic caption workspaces cannot be frozen as real reference datasets.")
            from .captions import validate_review
            validate_review(doc)
            self.validate_source(doc["source"])
            if any(f["status"] == "pending" for f in doc["facts"]):
                raise ValueError("Review every pending fact; reject or mark unresolved facts uncertain.")
            facts = [f for f in doc["facts"] if f["status"] == "approved"]
            if not facts or not any(f["completeness"] for f in facts):
                raise ValueError("At least one approved important fact is required; no numerical quota is imposed.")
            for fact in facts:
                self.validate_approved(fact, doc["source"])
                if not fact.get("reviewer") or not fact.get("reviewed_at"):
                    raise ValueError("Approved facts require a recorded human reviewer and date.")
            if not request.reviewer.strip() or not request.notes.strip():
                raise ValueError("A human reviewer and freeze notes are required.")
            versions = self.folder / "frozen"
            versions.mkdir(parents=True, exist_ok=True)
            number = max([int(p.stem[1:]) for p in versions.glob("v[0-9][0-9][0-9][0-9].json")] or [0]) + 1
            version = f"v{number:04d}"
            snapshot = {"kind": "human-reviewed-reference", "public": False, "version": version,
                        "frozen_at": now(), "frozen_by": request.reviewer.strip(), "notes": request.notes,
                        "workspace_revision": doc["revision"], "meeting": doc["meeting"],
                        "source": copy.deepcopy(doc["source"]), "categories": load(ROOT / "data/categories.json"),
                        "facts": facts, "unscored_facts": [f for f in doc["facts"] if f["status"] != "approved"],
                        "input_sha256": hashlib.sha256(doc["source"]["transcript_reviewed"].encode()).hexdigest()}
            if doc.get("ingestion"):
                snapshot["ingestion"] = copy.deepcopy(doc["ingestion"])
            snapshot["sha256"] = fingerprint(snapshot)
            # Exclusive create: an older version is never overwritten.
            with (versions / f"{version}.json").open("x", encoding="utf-8") as handle:
                json.dump(snapshot, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            doc["freezes"].append({k: snapshot[k] for k in ["version", "frozen_at", "frozen_by", "sha256", "input_sha256"]})
            return self.record(doc, request.reviewer, "freeze", None, doc["freezes"][-1])
