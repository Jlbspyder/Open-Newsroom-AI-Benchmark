"""Disposable API transport for the React correction regression; never uses live data."""
import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fastapi.testclient import TestClient
from backend.app import main
from backend.app.annotations import Store
from backend.app.captions import SYNTHETIC_SEED
from backend.app.runner import Runner
from backend.app.evaluation import Engine

folder = Path(sys.argv[1])
main.store = Store(folder / "real")
main.synthetic_store = Store(folder / "synthetic", SYNTHETIC_SEED)
main.runner = Runner(folder / "runner-mock", folder / "runner-real", main.store, env={})
main.evaluation = Engine(main.runner, folder / 'evaluations')
request = json.load(sys.stdin)
with TestClient(main.app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 12345)) as client:
    def send():
        return client.request(request["method"], request["path"], headers=request.get("headers"), json=request.get("body"))
    if request.get("fail_persist"):
        with patch.object(main.synthetic_store, "persist", side_effect=OSError("Synthetic disk failure")):
            response = send()
    else:
        response = send()
    print(json.dumps({"status": response.status_code, "body": response.json()}))
