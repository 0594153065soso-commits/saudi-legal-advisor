"""المرحلة 4: تكامل Claude دون مفتاح حقيقي — عميل وهمي يحاكي المهلة وتحديد المعدل والاستجابة غير الصالحة والاختلاق.
اختبار الاتصال الحقيقي: tests/test_review_fixes.py::test_47_configured_model_exists (يُتخطى دون ANTHROPIC_API_KEY)."""
import json
import logging
from types import SimpleNamespace

import pytest

from app import analysis
from app.config import settings
from app.db import q, q1, tx
from app.llm import AnthropicProvider, InvalidModelResponse, parse_model_json

from .conftest import admin_headers, make_user, new_case

LABOR = "الشركة فصلتني بدون إشعار قبل شهرين وما صرفوا راتبي الأخير ولا مكافأة نهاية الخدمة، اشتغلت عندهم 4 سنوات"
FAKE_KEY = "sk-ant-test-" + "k" * 30


class APITimeoutError(Exception):
    pass


class RateLimitError(Exception):
    status_code = 429


class FakeMessages:
    def __init__(self, behaviour):
        self.behaviour, self.calls, self.sent = behaviour, 0, []

    def create(self, **kw):
        self.calls += 1
        self.sent.append(kw)
        b = self.behaviour(kw) if callable(self.behaviour) else self.behaviour
        if isinstance(b, Exception):
            raise b
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=b)], usage=SimpleNamespace(input_tokens=1200, output_tokens=300))


def _provider(behaviour):
    msgs = FakeMessages(behaviour)
    return AnthropicProvider(FAKE_KEY, "claude-sonnet-5-5", client=SimpleNamespace(messages=msgs)), msgs


def _consented_case(client, monkeypatch, provider):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "anthropic_api_key", FAKE_KEY)
    monkeypatch.setattr(analysis, "get_provider", lambda: provider)
    h, uid = make_user(client, plan="pro")
    cid = new_case(client, h, LABOR, answers={"role": "worker"})
    assert client.post(f"/api/cases/{cid}/consent", json={"external_ai": True}, headers=h).status_code == 200
    return h, uid, cid


def _usage(uid):
    return [dict(r) for r in q("SELECT * FROM llm_usage WHERE user_id=? ORDER BY id", (uid,))]


@pytest.mark.parametrize("exc,outcome", [(APITimeoutError("timed out"), "timeout"), (RateLimitError("slow down"), "rate_limited"), (RuntimeError("503"), "error")])
def test_provider_failure_falls_back_safely_and_is_logged(client, monkeypatch, exc, outcome):
    prov, _ = _provider(exc)
    h, uid, cid = _consented_case(client, monkeypatch, prov)
    res = client.post(f"/api/cases/{cid}/analyze", headers=h).json()
    assert "fallback_notice" in res and "extractive" in res["model"]
    u = _usage(uid)
    assert u[-1]["outcome"] == outcome and u[-1]["latency_ms"] is not None


@pytest.mark.parametrize("text", ["ليس JSON إطلاقاً", '{"legal_texts": "ليست قائمة"}', '{"legal_texts": [1, 2]}', '{"legal_texts": [ {"article_id": 1,'])
def test_invalid_response_is_not_shown_as_complete(client, monkeypatch, text):
    with pytest.raises(InvalidModelResponse):
        parse_model_json(text, "m")
    prov, _ = _provider(text)
    h, uid, cid = _consented_case(client, monkeypatch, prov)
    res = client.post(f"/api/cases/{cid}/analyze", headers=h).json()
    assert "fallback_notice" in res
    assert _usage(uid)[-1]["outcome"] == "invalid_response"


def test_model_cannot_add_article_or_quote_outside_library(client, monkeypatch):
    def fabricate(kw):
        ids = [int(x.split('"')[0]) for x in kw["messages"][0]["content"].split('article_id="')[1:]]
        return json.dumps({"legal_texts": [{"article_id": 987654, "quote": "المادة 999: يستحق العامل تعويضاً مضاعفاً", "explanation": "x"},
                                           {"article_id": ids[0], "quote": "نص مختلق غير موجود في المادة", "explanation": "y"}],
                           "claims": [{"party": "worker", "kind": "right", "text": "يستحق العامل تعويض 24 شهراً",
                                       "citations": [{"article_id": ids[0], "quote": "يستحق العامل تعويض 24 شهراً"}]}]}, ensure_ascii=False)
    prov, _ = _provider(fabricate)
    h, uid, cid = _consented_case(client, monkeypatch, prov)
    res = client.post(f"/api/cases/{cid}/analyze", headers=h).json()
    assert res.get("status") == "insufficient_sources" or not res.get("legal_texts")
    assert "987654" not in json.dumps(res.get("legal_texts", [])) and "24 شهراً" not in json.dumps(res.get("parties", {}), ensure_ascii=False)
    assert _usage(uid)[-1]["outcome"] == "ok"


def test_usage_log_has_tokens_but_no_case_content(client, monkeypatch):
    prov, msgs = _provider('{"legal_texts": [], "claims": []}')
    h, uid, cid = _consented_case(client, monkeypatch, prov)
    client.post(f"/api/cases/{cid}/analyze", headers=h)
    u = _usage(uid)[-1]
    assert u["input_tokens"] == 1200 and u["output_tokens"] == 300 and u["model"] == "claude-sonnet-5-5"
    assert "فصلتني" not in json.dumps(u, ensure_ascii=False)
    # البيانات المرسلة: وصف بعد إخفاء البيانات الشخصية + المقاطع فقط، لا مستندات
    sent = msgs.sent[-1]["messages"][0]["content"]
    assert "<case_facts>" in sent and "<user_role>worker</user_role>" in sent
    stats = client.get("/api/admin/llm-usage", headers=admin_headers(client)).json()
    assert any(o["outcome"] == "ok" for o in stats["by_outcome"]) and stats["limits"]["per_user_daily"] == settings.llm_daily_limit_per_user


def test_daily_quota_blocks_external_calls(client, monkeypatch):
    prov, msgs = _provider('{"legal_texts": [], "claims": []}')
    h, uid, cid = _consented_case(client, monkeypatch, prov)
    monkeypatch.setattr(settings, "llm_daily_limit_per_user", 2)
    for _ in range(2):
        client.post(f"/api/cases/{cid}/analyze", headers=h)
    before = msgs.calls
    res = client.post(f"/api/cases/{cid}/analyze", headers=h).json()
    assert msgs.calls == before, "لا اتصال خارجي بعد بلوغ الحد"
    assert "quota_notice" in res and res["model"] == "extractive-v1"
    assert _usage(uid)[-1]["outcome"] == "blocked_quota"


def test_api_key_never_leaks_to_logs_or_readiness(client, monkeypatch, caplog):
    class Boom(Exception):
        pass

    def bad(_kw):
        return Boom("auth failed for key " + FAKE_KEY)
    prov, _ = _provider(bad)
    h, uid, cid = _consented_case(client, monkeypatch, prov)
    with caplog.at_level(logging.DEBUG):
        res = client.post(f"/api/cases/{cid}/analyze", headers=h)
    assert FAKE_KEY not in res.text and FAKE_KEY not in caplog.text
    assert FAKE_KEY not in json.dumps(_usage(uid))
    import anthropic

    class FakeModels:
        def retrieve(self, m):
            raise Boom("invalid x-api-key " + FAKE_KEY)
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: SimpleNamespace(models=FakeModels()))
    r = client.get("/api/admin/readiness", headers=admin_headers(client)).text
    assert FAKE_KEY not in r and "[محجوب]" in r


def test_client_configured_with_timeout(monkeypatch):
    import anthropic
    captured = {}
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: captured.update(kw) or SimpleNamespace(messages=None))
    AnthropicProvider(FAKE_KEY, "claude-sonnet-5-5")
    assert captured["timeout"] == settings.llm_timeout_seconds and captured["max_retries"] == 1
