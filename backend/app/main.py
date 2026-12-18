from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from urllib.parse import urlparse
from .annotations import Store, FactEdit, SourceEdit, Freeze, Conflict
from .captions import CaptionWorkflow, Ingest, ResolveFlag, SYNTHETIC_SEED
from .scoring import ROOT, load, score
from .runner import Runner, PlanRequest, ExecuteRequest
from .evaluation import Engine, Start, Review, EvaluationPlan

app = FastAPI(title="Open Newsroom local demo administration")
store = Store()
synthetic_store = Store(ROOT / "data/local-admin/synthetic-captions", SYNTHETIC_SEED)
runner = Runner()
evaluation = Engine(runner)


@app.get('/admin/evaluation')
def evaluation_state():
    return runner_operation(evaluation.state)


@app.post('/admin/evaluation/start')
def evaluation_start(request: Start):
    return runner_operation(evaluation.start, request)


@app.put('/admin/evaluation/review')
def evaluation_review(request: Review):
    return runner_operation(evaluation.review, request)


@app.post('/admin/evaluation/plan')
def evaluation_plan(request: EvaluationPlan):
    return runner_operation(evaluation.plan, request.model_dump())


@app.post('/admin/evaluation/execute')
def evaluation_execute(request: ExecuteRequest):
    return runner_operation(evaluation.execute, request)


def selected_store(synthetic):
    return synthetic_store if synthetic else store


@app.middleware("http")
async def local_admin_only(request: Request, call_next):
    if request.url.path.startswith("/admin/"):
        host = request.url.hostname
        client = request.client.host if request.client else ""
        if host not in {"localhost", "127.0.0.1", "::1"} or client not in {"127.0.0.1", "::1"}:
            return JSONResponse({"detail": "Annotation administration is localhost-only."}, status_code=403)
        if request.method not in {"GET", "HEAD"}:
            origin = urlparse(request.headers.get("origin", ""))
            try:
                origin_port = origin.port
            except ValueError:
                origin_port = None
            if (origin.scheme != "http" or origin.hostname not in {"localhost", "127.0.0.1", "::1"}
                    or origin_port not in {5173, 8000} or request.headers.get("x-onab-admin") != "1"):
                return JSONResponse({"detail": "Use the local admin page to save changes."}, status_code=403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response
    return await call_next(request)


def mutate(operation, value):
    try:
        return operation(value)
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/admin/workspace")
def workspace(synthetic: bool = False):
    return {"workspace": selected_store(synthetic).read(), "categories": load(ROOT / "data/categories.json")}


@app.put("/admin/fact")
def edit_fact(edit: FactEdit, synthetic: bool = False):
    return mutate(selected_store(synthetic).fact, edit)


@app.put("/admin/source")
def edit_source(edit: SourceEdit, synthetic: bool = False):
    return mutate(selected_store(synthetic).source, edit)


@app.post("/admin/freeze")
def freeze(request: Freeze, synthetic: bool = False):
    return mutate(selected_store(synthetic).freeze, request)


@app.post("/admin/captions/ingest")
def ingest_captions(request: Ingest, synthetic: bool = False):
    return mutate(CaptionWorkflow(selected_store(synthetic), synthetic).ingest, request)


@app.put("/admin/captions/review")
def review_captions(request: ResolveFlag, synthetic: bool = False):
    try:
        return mutate(CaptionWorkflow(selected_store(synthetic), synthetic).resolve, request)
    except OSError as error:
        raise HTTPException(500, "The correction could not be written to local storage. Check folder permissions and available disk space, then retry. Your correction has not been saved.") from error


def runner_operation(operation, value=None):
    try:
        return operation() if value is None else operation(value)
    except Conflict as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    except KeyError:
        raise HTTPException(422, "Runner metadata is incomplete. Check the frozen reference and model configuration.") from None
    except OSError:
        raise HTTPException(500, "Local runner files could not be read or saved. Check storage before any further execution; inspect saved run statuses. Do not blindly retry paid calls.") from None


@app.get("/admin/runner")
def runner_state():
    return runner_operation(runner.state)


@app.post("/admin/runner/plan")
def runner_plan(request: PlanRequest):
    return runner_operation(runner.plan, request)


@app.post("/admin/runner/execute")
def runner_execute(request: ExecuteRequest):
    return runner_operation(runner.execute, request)


@app.get("/health")
def health():
    return {"status": "ok", "mode": "mock-only"}


@app.get("/demo")
def demo():
    return score(load(ROOT / "data/fixtures/council-demo.json"),
                 load(ROOT / "data/fixtures/mock-report.json"),
                 load(ROOT / "data/categories.json"))
