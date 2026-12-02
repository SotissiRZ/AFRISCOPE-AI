import json

import httpx
import pytest

from app.rag import llm
from app.rag.llm import LLMError, OllamaChatModel


def fake_post(body: dict, sent: list | None = None):
    def post(url, json=None, timeout=None):
        if sent is not None:
            sent.append(json)
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    return post


def reply(content: str, done_reason: str = "stop") -> dict:
    return {"message": {"content": content}, "done_reason": done_reason, "prompt_eval_count": 10, "eval_count": 5}


def test_returns_parsed_json(monkeypatch) -> None:
    monkeypatch.setattr(llm.httpx, "post", fake_post(reply(json.dumps({"ok": True}))))
    result = OllamaChatModel("http://x", "m").generate_json("s", "u", {})
    assert result.data == {"ok": True} and result.completion_tokens == 5


def test_truncated_output_is_reported_as_such(monkeypatch) -> None:
    # JSON coupé : le message doit parler de troncature, pas d'indisponibilité.
    monkeypatch.setattr(llm.httpx, "post", fake_post(reply('{"motif": "une longue', "length")))
    with pytest.raises(LLMError, match="tronquée.*150 tokens"):
        OllamaChatModel("http://x", "m").generate_json("s", "u", {}, max_tokens=150)


def test_max_tokens_overrides_num_predict_for_one_call(monkeypatch) -> None:
    sent: list = []
    monkeypatch.setattr(llm.httpx, "post", fake_post(reply("{}"), sent))
    model = OllamaChatModel("http://x", "m", num_predict=600)
    model.generate_json("s", "u", {}, max_tokens=120)
    model.generate_json("s", "u", {})
    assert [p["options"]["num_predict"] for p in sent] == [120, 600]


def test_invalid_json_is_an_llm_error(monkeypatch) -> None:
    monkeypatch.setattr(llm.httpx, "post", fake_post(reply("pas du json")))
    with pytest.raises(LLMError, match="indisponible"):
        OllamaChatModel("http://x", "m").generate_json("s", "u", {})
