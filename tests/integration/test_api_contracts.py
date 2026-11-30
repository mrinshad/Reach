import json
import os
from pathlib import Path
import pytest
from starlette.testclient import TestClient

from src.app import app

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures"

@pytest.fixture(scope="module")
def api_client():
    os.environ["REACH_DRY_RUN"] = "1"
    return TestClient(app)

@pytest.fixture(scope="module")
def contract_snapshot():
    with open(FIXTURES_DIR / "api_contract_snapshot.json", "r", encoding="utf-8") as f:
        return json.load(f)

def test_api_routes_match_contract(api_client, contract_snapshot):
    """
    Test every route captured in api_contract_snapshot.json on reach_dev.
    Asserts status codes and response JSON shapes match the snapshot baseline.
    """
    for route_key, spec in contract_snapshot.items():
        method, path = route_key.split(" ", 1)
        expected_status = spec["status_code"]
        expected_shape = spec["shape"]
        
        if method == "GET":
            resp = api_client.get(path)
        elif method == "POST":
            resp = api_client.post(path)
        else:
            continue
            
        assert resp.status_code == expected_status, f"{route_key} returned status {resp.status_code}, expected {expected_status}"
        
        if expected_shape["type"] == "dict":
            data = resp.json()
            assert isinstance(data, dict), f"{route_key} response is not a dict"
            actual_keys = sorted(list(data.keys()))
            assert actual_keys == expected_shape["keys"], f"{route_key} keys mismatch: {actual_keys} vs {expected_shape['keys']}"
        elif expected_shape["type"] == "list":
            data = resp.json()
            assert isinstance(data, list), f"{route_key} response is not a list"
            if expected_shape.get("item_keys") and data:
                actual_item_keys = sorted(list(data[0].keys()))
                assert actual_item_keys == expected_shape["item_keys"], f"{route_key} item keys mismatch"
        elif expected_shape["type"] == "text/html":
            assert len(resp.text) > 0, f"{route_key} returned empty text/html response"

def test_post_validation_contracts(api_client):
    """
    Verify input validation (e.g. 422 Unprocessable Entity) on write routes
    when required request bodies are missing or invalid.
    """
    # Missing required body on post status update
    resp = api_client.post("/api/posts/invalid_id/status", json={})
    assert resp.status_code in (400, 422)
    
    # Missing required body on manual JD ingest
    resp = api_client.post("/api/posts/manual", json={})
    assert resp.status_code in (400, 422)
