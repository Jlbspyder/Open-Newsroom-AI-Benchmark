"""Manual, file-based report generation. No evaluation or public publication."""
import hashlib
import importlib.util
import json
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
from typing import Literal

from pydantic import Field

from .annotations import Fields, Store, ROOT, Conflict, fingerprint, now, web_url
from .captions import FIXTURE, DEFAULT_START, DEFAULT_END, milliseconds, overlaps, parse_vtt, render, validate_review
from .providers import mock_generate, live_generate, parameters, ProviderFailure
from .scoring import load

PROMPT = ROOT / "data/prompts/reporting-v1.json"
KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY"}
SDK_MODULES = {"openai": "openai", "anthropic": "anthropic", "gemini": "google.genai"}
EXECUTION_LOCK = threading.Lock()


class Model(Fields):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,80}$")
    provider: Literal["openai", "anthropic", "gemini"]
    model: str = Field(pattern=r"^[a-zA-Z0-9_.:-]{1,150}$")
    input_usd_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    output_usd_per_million: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    pricing_url: str = ""
    pricing_checked_at: str = ""


class PlanRequest(Fields):
    dataset_id: str = Field(max_length=100)
    model_ids: list[str] = Field(min_length=1, max_length=20)
    repeats: int = Field(default=1, ge=1, le=20)
    mode: Literal["mock", "live"] = "mock"


class ExecuteRequest(Fields):
    plan_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    mode: Literal["mock", "live"] = "mock"
    operator: str = Field(min_length=1, max_length=200)
    authorize: bool = False
    confirmation: str = Field(max_length=100)


def text_hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def sdk_available(provider):
    try:
        return importlib.util.find_spec(SDK_MODULES[provider]) is not None
    except (ModuleNotFoundError, ValueError):
        return False


class Runner:
    prompt_path = PROMPT
    def __init__(self, mock_folder=None, real_folder=None, reference_store=None, env=None, generator=None):
        self.mock_folder = Path(mock_folder or ROOT / "results/mock/model-runner")
        self.real_folder = Path(real_folder or ROOT / "results/runs/local")
        self.references = reference_store or Store()
        self.env = os.environ if env is None else env
        self.generator = generator  # Test injection only; never configurable over HTTP.

    def secrets(self):
        return [self.env[name] for name in KEYS.values() if self.env.get(name)]

    def safe(self, value):
        encoded = json.dumps(value, ensure_ascii=False, default=str)
        if any(secret in encoded for secret in self.secrets()):
            raise ValueError("Credential-like content was detected; this payload cannot be displayed or stored.")
        return value

    def limits(self):
        try:
            limits = {"max_api_calls": int(self.env.get("ONAB_MAX_API_CALLS", "6")),
                      "max_input_bytes": int(self.env.get("ONAB_MAX_INPUT_BYTES", "100000")),
                      "max_output_tokens": int(self.env.get("ONAB_MAX_OUTPUT_TOKENS", "2048")),
                      "timeout_seconds": int(self.env.get("ONAB_PROVIDER_TIMEOUT_SECONDS", "30")),
                      "budget_usd": str(Decimal(self.env.get("ONAB_LIVE_BUDGET_USD", "0")))}
            if not (1 <= limits["max_api_calls"] <= 100 and 100 <= limits["max_input_bytes"] <= 1000000
                    and 16 <= limits["max_output_tokens"] <= 16000 and 1 <= limits["timeout_seconds"] <= 60
                    and Decimal(limits["budget_usd"]).is_finite() and Decimal(limits["budget_usd"]) >= 0):
                raise ValueError()
            return limits
        except Exception:
            raise ValueError("Invalid runner limits in the backend environment.") from None

    def models(self, mode):
        if mode == "mock":
            return [Model(id=f"mock-{provider}", provider=provider, model=f"mock-{provider}-v1").model_dump() for provider in KEYS]
        filename = self.env.get("ONAB_MODEL_CONFIG", "data/runner-models.local.json")
        path = ROOT / filename
        if not path.is_file():
            return []
        try:
            models = [Model.model_validate(row).model_dump() for row in load(path)]
            if len({row["id"] for row in models}) != len(models):
                raise ValueError()
            return self.safe(models)
        except Exception:
            raise ValueError("Invalid model configuration. Use the documented model configuration schema; never include credentials.") from None

    def folder(self, mode):
        return self.mock_folder if mode == "mock" else self.real_folder

    def clearance(self, source, providers):
        if (source.get("rights_status") != "cleared" or source.get("external_processing") is not True
                or not source.get("external_usage_notes", "").strip()
                or not set(providers) <= set(source.get("external_providers", []))
                or not source.get("rights_notes", "").strip() or not web_url(source.get("rights_evidence_url", ""))):
            raise ValueError("Source clearance must explicitly permit sending this input to every selected external provider, with documented terms and restrictions.")

    def dataset(self, ident, providers=()):
        if ident == "synthetic-caption-fixture-v1":
            cues = parse_vtt(FIXTURE.read_bytes())
            transcript = render([c for c in cues if overlaps(c, milliseconds(DEFAULT_START), milliseconds(DEFAULT_END))])
            return {"id": ident, "meeting_id": "synthetic-caption-fixture", "reference_version": "synthetic-fixture-v1",
                    "reference_sha256": None, "condition": "synthetic", "label": "Invented caption fixture — not a real meeting",
                    "transcript": transcript, "transcript_sha256": text_hash(transcript)}
        if not re.fullmatch(r"reference-v\d{4}", ident):
            raise ValueError("Choose a listed meeting dataset.")
        path = self.references.folder / "frozen" / (ident.removeprefix("reference-") + ".json")
        if not path.is_file():
            raise ValueError("An approved frozen reference dataset is required.")
        frozen = load(path)
        original = dict(frozen)
        digest = original.pop("sha256", None)
        if (digest != fingerprint(original) or frozen.get("kind") != "human-reviewed-reference"
                or frozen.get("version") != path.stem or not frozen.get("frozen_by") or not frozen.get("frozen_at")
                or not frozen.get("facts")):
            raise ValueError("Frozen reference approval or checksum validation failed.")
        source = frozen["source"]
        Store.validate_source(source)
        validate_review(frozen)
        self.clearance(source, providers)
        # A later restriction in the active workspace must also stop old snapshots.
        self.clearance(self.references.read()["source"], providers)
        for fact in frozen["facts"]:
            if fact.get("status") != "approved" or not fact.get("reviewer") or not fact.get("reviewed_at"):
                raise ValueError("Reference facts must have explicit human approval before real generation.")
            Store.validate_approved(fact, source)
        transcript = source["transcript_reviewed"]
        if text_hash(transcript) != frozen.get("input_sha256"):
            raise ValueError("Frozen input hash mismatch.")
        if frozen["meeting"]["id"].startswith("synthetic"):
            raise ValueError("Synthetic references cannot be used as real benchmark inputs.")
        # Only input/provenance leaves this function; reference answers never do.
        return self.safe({"id": ident, "meeting_id": frozen["meeting"]["id"], "reference_version": frozen["version"],
                          "reference_sha256": digest, "condition": "real", "label": f"{frozen['meeting']['id']} / {frozen['version']}",
                          "transcript": transcript, "transcript_sha256": text_hash(transcript)})

    def history(self, mode):
        runs = [load(path) for path in (self.folder(mode) / "reports").glob("*.json")]
        return self.safe(sorted(runs, key=lambda run: run["started_at"], reverse=True))

    def state(self):
        datasets = [{"id": "synthetic-caption-fixture-v1", "label": "Synthetic caption fixture (invented)", "condition": "synthetic", "eligible": True, "reason": None}]
        for path in sorted((self.references.folder / "frozen").glob("v[0-9][0-9][0-9][0-9].json")):
            ident = "reference-" + path.stem
            try:
                dataset = self.dataset(ident)
                datasets.append({k: dataset[k] for k in ["id", "label", "condition"]} | {"eligible": True, "reason": None})
            except (ValueError, KeyError, OSError):
                datasets.append({"id": ident, "label": ident, "condition": "real", "eligible": False, "reason": "Frozen input, approvals or external-provider clearance is incomplete."})
        models = self.models("live")
        for model in models:
            model["configured"] = bool(self.env.get(KEYS[model["provider"]])) and sdk_available(model["provider"])
        return self.safe({"datasets": datasets, "mock_models": self.models("mock"), "live_models": models,
                          "live_enabled": self.env.get("ONAB_LIVE_ENABLED", "false").lower() == "true", "limits": self.limits(),
                          "budget_reserved_usd": self.reserved(), "history": {"mock": self.history("mock"), "live": self.history("live")}})

    def reserved(self):
        path = self.ledger_path()
        return load(path)["reserved_usd"] if path.exists() else "0"

    def ledger_path(self):
        return self.real_folder / "ledger.json"

    def plan(self, request: PlanRequest):
        limits = self.limits()
        if len(set(request.model_ids)) != len(request.model_ids):
            raise ValueError("Select each configured model only once.")
        available = {m["id"]: m for m in self.models(request.mode)}
        if any(ident not in available for ident in request.model_ids):
            raise ValueError("A selected model is not configured for this execution mode.")
        models = [available[ident] for ident in request.model_ids]
        if len(models) * request.repeats > limits["max_api_calls"]:
            raise ValueError("Planned calls exceed ONAB_MAX_API_CALLS.")
        dataset = self.dataset(request.dataset_id, [m["provider"] for m in models])
        if (request.mode == "mock") != (dataset["condition"] == "synthetic"):
            raise ValueError("Mocked responses require a synthetic input; real inputs require live mode and its approval gates.")
        prompt = load(self.prompt_path)
        instructions = prompt["task"] + "\n\n" + prompt["source_handling"]
        input_bytes = len((instructions + dataset["transcript"]).encode("utf-8"))
        if input_bytes > limits["max_input_bytes"]:
            raise ValueError("Input exceeds ONAB_MAX_INPUT_BYTES; no transcript was truncated.")
        total = Decimal("0")
        # Deliberately loose estimate: one token per UTF-8 byte plus 8K framing tokens.
        # Not a provider tokenizer or a guaranteed billing upper bound.
        token_allowance = input_bytes + 8192
        for model in models:
            model["parameters"] = parameters(model["provider"], limits["max_output_tokens"])
            model["estimated_max_cost_usd"] = "0"
            if request.mode == "live":
                if self.env.get("ONAB_LIVE_ENABLED", "false").lower() != "true":
                    raise ValueError("Live execution is disabled by default. Enable it explicitly in the backend environment first.")
                if not self.env.get(KEYS[model["provider"]]) or not sdk_available(model["provider"]):
                    raise ValueError("A selected provider is missing its backend API key or optional SDK.")
                if (model["input_usd_per_million"] is None or model["output_usd_per_million"] is None
                        or not web_url(model["pricing_url"])):
                    raise ValueError("Live execution requires documented per-model input/output pricing before estimating spending.")
                try:
                    age = (datetime.now(timezone.utc).date() - datetime.strptime(model["pricing_checked_at"], "%Y-%m-%d").date()).days
                    if not 0 <= age <= 31:
                        raise ValueError()
                except ValueError:
                    raise ValueError("Review and date the model pricing within the last 31 days before live execution.") from None
                cost = (Decimal(str(model["input_usd_per_million"])) * token_allowance + Decimal(str(model["output_usd_per_million"])) * limits["max_output_tokens"]) / 1000000
                model["estimated_max_cost_usd"] = str(cost.quantize(Decimal("0.000001"), rounding=ROUND_CEILING))
                total += Decimal(model["estimated_max_cost_usd"]) * request.repeats
        if request.mode == "live" and (Decimal(limits["budget_usd"]) <= 0 or Decimal(self.reserved()) + total > Decimal(limits["budget_usd"])):
            raise ValueError("The conservative batch estimate exceeds the remaining cumulative live spending limit.")
        plan = {"id": uuid.uuid4().hex, "created_at": now(), "status": "planned", "mode": request.mode,
                "condition": dataset["condition"], "request": request.model_dump(), "dataset": dataset,
                "prompt_version": prompt["version"], "instructions": instructions, "prompt_sha256": text_hash(instructions),
                "models": models, "repeats": request.repeats, "planned_calls": len(models) * request.repeats,
                "estimated_max_cost_usd": str(total), "input_bytes": input_bytes, "input_token_allowance": token_allowance,
                "limits": limits, "comparison_notes": "Same instructions/transcript and requested output-token cap. Sampling/reasoning defaults and token accounting differ across providers; no temperature, tools, retries or automatic continuation are requested."}
        plan["configuration_sha256"] = fingerprint({k: plan[k] for k in ["dataset", "instructions", "models", "repeats", "limits"]})
        self.safe(plan)
        write_json(self.folder(request.mode) / "plans" / (plan["id"] + ".json"), plan)
        return plan

    def execute(self, request: ExecuteRequest):
        if not request.authorize or not request.operator.strip() or request.confirmation != ("AUTHORIZE PAID CALLS" if request.mode == "live" else "RUN MOCK"):
            raise ValueError("Explicit operator authorization and the matching confirmation phrase are required.")
        if not EXECUTION_LOCK.acquire(blocking=False):
            raise Conflict("Another generation batch is executing. Wait for it to finish.")
        try:
            path = self.folder(request.mode) / "plans" / (request.plan_id + ".json")
            if not path.is_file():
                raise ValueError("Preview the generation plan before executing it.")
            plan = load(path)
            if plan["mode"] != request.mode or fingerprint({k: plan[k] for k in ["dataset", "instructions", "models", "repeats", "limits"]}) != plan["configuration_sha256"]:
                raise ValueError("Saved plan integrity check failed. Preview a fresh plan.")
            if plan["status"] != "planned":
                raise Conflict("This plan was already consumed. Preview a new plan for another run; no automatic retry is allowed.")
            if (datetime.now(timezone.utc) - datetime.fromisoformat(plan["created_at"])).total_seconds() > 900:
                raise ValueError("The plan expired. Preview a fresh plan before authorization.")
            # Recheck input hashes, model settings, permissions, budget and credentials.
            fresh = self.plan(PlanRequest.model_validate(plan["request"]))
            (self.folder(request.mode) / "plans" / (fresh["id"] + ".json")).unlink()
            if fresh["configuration_sha256"] != plan["configuration_sha256"]:
                raise Conflict("Input, prompt or configuration changed after preview. Review a new plan.")
            plan.update(status="executing", authorized_by=request.operator.strip(), authorized_at=now())
            self.safe(plan)
            write_json(path, plan)  # Consume before any API request; replay is forbidden.
            if request.mode == "live":
                write_json(self.ledger_path(), {"reserved_usd": str(Decimal(self.reserved()) + Decimal(plan["estimated_max_cost_usd"])), "updated_at": now(), "last_plan_id": plan["id"]})
            runs = []
            for model in plan["models"]:
                for repetition in range(plan["repeats"]):
                    run = {"schema_version": "generation-v1", "id": uuid.uuid4().hex, "batch_id": plan["id"], "kind": "mock-generation" if request.mode == "mock" else "actual-generation",
                           "condition": plan["condition"], "execution_mode": request.mode, "public": False, "approval_status": "not_evaluated",
                           "meeting_id": plan["dataset"]["meeting_id"], "reference_version": plan["dataset"]["reference_version"],
                           "reference_sha256": plan["dataset"]["reference_sha256"], "transcript_sha256": plan["dataset"]["transcript_sha256"],
                           "prompt_version": plan["prompt_version"], "prompt_sha256": plan["prompt_sha256"],
                           "exact_input": {"instructions": plan["instructions"], "transcript": plan["dataset"]["transcript"]},
                           "provider": model["provider"], "requested_model": model["model"], "returned_model": None,
                           "model_identity_note": None,
                           "generation_parameters": model["parameters"], "comparison_notes": plan["comparison_notes"],
                           "operator": request.operator.strip(), "repetition": repetition + 1, "started_at": now(), "finished_at": None,
                           "status": "running", "report": None, "usage": None, "raw_response": None, "response_time_ms": None,
                           "estimated_max_cost_usd": model["estimated_max_cost_usd"], "reported_cost_usd": None,
                           "cost_basis": "mock-no-charge" if request.mode == "mock" else "conservative-estimate-not-provider-bill",
                           "pricing": {k: model[k] for k in ["input_usd_per_million", "output_usd_per_million", "pricing_url", "pricing_checked_at"]}, "error": None}
                    self.safe(run)
                    run_path = self.folder(request.mode) / "reports" / (run["id"] + ".json")
                    write_json(run_path, run)
                    started = time.perf_counter()
                    try:
                        generate = self.generator or (mock_generate if request.mode == "mock" else live_generate)
                        response = generate(model["provider"], model["model"], plan["instructions"], plan["dataset"]["transcript"],
                                            plan["limits"]["max_output_tokens"], key=self.env.get(KEYS[model["provider"]]) if request.mode == "live" else None,
                                            timeout=plan["limits"]["timeout_seconds"])
                        self.safe(response.__dict__)
                        run.update(report=response.report, returned_model=response.returned_model, usage=response.usage,
                                   raw_response=response.raw_response, status=response.status if response.report else "incomplete")
                        if response.returned_model and response.returned_model != model["model"]:
                            run["model_identity_note"] = "Returned model identifier differs from the requested identifier. Check alias resolution or provider routing before evaluating comparability."
                    except ProviderFailure as error:
                        run.update(status="failed", error={"code": error.code, "message": error.message})
                    except Exception:
                        run.update(status="failed", error={"code": "response_error", "message": "Response could not be safely retained. No automatic retry was made."})
                    run.update(finished_at=now(), response_time_ms=round((time.perf_counter() - started) * 1000, 3))
                    self.safe(run)
                    write_json(run_path, run)  # Successful siblings survive later failures.
                    runs.append(run)
            plan["status"] = "completed"
            write_json(path, plan)
            return {"batch_id": plan["id"], "runs": runs}
        finally:
            EXECUTION_LOCK.release()
