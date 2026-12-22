import httpx
import pytest

from backend.services.core_client import CoreClient, CoreError, decision_request_id
from scripts.mock_core import Core


def client(core: Core, drop: set[int] | None = None):
    """A client wired to the mock core. `drop` lists call numbers whose *answer* is lost after the core has acted."""
    count = 0

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal count
        count += 1
        status, xml = core.answer(request.headers["SOAPAction"], request.content.decode())
        if drop and count in drop:
            raise httpx.ReadTimeout("lost answer")
        return httpx.Response(status, text=xml)

    return CoreClient(httpx.MockTransport(handle), sleep=lambda _: None)


def quiet(**options) -> Core:
    core = Core(delay=(0, 0), **{"busy_rate": 0, **options})
    core.policies["P1"] = {
        "plan": "SMART",
        "memberName": "Asha & Co",
        "sumInsured": "5,00,000",
        "age": 40,
        "firstPolicyStartDate": "2022-01-01",
    }
    return core


def test_expired_sessions_are_renewed():
    core = quiet(calls_per_session=2)
    adapter = client(core)
    for _ in range(7):
        assert adapter.get_policy("P1")["sumInsured"] == 500_000
    assert core.log.count("Login") == 4


def test_a_lost_answer_does_not_create_a_second_decision():
    core = quiet()
    result = client(core, drop={2, 3}).submit_decision("C1", "partial", 100, "ok", "key-1")
    assert core.log.count("SubmitClaimDecision") == 3
    assert len(core.requests) == 1
    assert result["referenceNumber"] == "CORE-000001"


def test_attempts_are_bounded_when_the_core_stays_busy():
    core = quiet(busy_rate=1)
    with pytest.raises(CoreError) as error:
        client(core).get_policy("P1")
    assert error.value.retryable
    assert len(core.log) == 4


def test_a_permanent_fault_is_not_retried():
    core = quiet()
    with pytest.raises(CoreError) as error:
        client(core).get_policy("NOPE")
    assert error.value.code == "POLICY_NOT_FOUND"
    assert core.log == ["Login", "GetPolicy"]


def test_request_id_changes_with_the_decision_only():
    key = decision_request_id("C1", "partial", 100)
    assert key == decision_request_id("C1", "partial", 100)
    assert key != decision_request_id("C1", "partial", 101)
    assert key != decision_request_id("C1", "partial", 100, revision=2)


@pytest.mark.parametrize("suffix", ["", "/", "/responses", "/chat/completions"])
def test_the_model_address_can_be_pasted_as_the_portal_shows_it(monkeypatch, suffix):
    from backend.services import foundry

    settings = foundry.get_settings()
    monkeypatch.setattr(settings, "foundry_base_url", f"https://model.example/openai/v1{suffix}")
    monkeypatch.setattr(settings, "foundry_api_key", "key")
    monkeypatch.setattr(settings, "foundry_model_deployment", "model")
    called = []

    def post(self, url, **_):
        called.append(url)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 3, "completion_tokens": 1}}
        )

    monkeypatch.setattr(httpx.Client, "post", post)
    assert foundry.chat_completion([{"role": "user", "content": "hi"}]) == ("ok", {"input": 3, "output": 1})
    assert called == ["https://model.example/openai/v1/chat/completions"]
