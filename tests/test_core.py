import pytest

from app.core.celery_app import celery, dead_letter_queue
from app.core.config import Settings
from app.core.llm import OpenAICompatChatLLM


def test_every_dead_letter_route_is_bound():
    """A dlx message whose routing key has no binding is dropped by RabbitMQ."""
    routed = {
        queue.queue_arguments["x-dead-letter-routing-key"]
        for queue in celery.conf.task_queues
        if queue.queue_arguments
    }
    assert routed == {b.routing_key for b in dead_letter_queue.bindings}


def test_failed_tasks_are_rejected_not_acked():
    assert celery.conf.task_acks_late is True
    assert celery.conf.task_acks_on_failure_or_timeout is False


@pytest.mark.parametrize("key", ["", "change-me-in-production", "dev-secret-change-me"])
def test_default_secret_key_refused_outside_debug(key):
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        Settings(_env_file=None, debug=False, secret_key=key).ensure_production_safe()


def test_secret_key_accepted():
    Settings(_env_file=None, debug=False, secret_key="a-real-one").ensure_production_safe()
    Settings(_env_file=None, debug=True, secret_key="dev-secret-change-me").ensure_production_safe()


@pytest.mark.parametrize(("effort", "sent"), [("low", {"reasoning_effort": "low"}), ("", {})])
def test_reasoning_effort_sent_only_when_configured(effort, sent):
    llm = OpenAICompatChatLLM(base_url="http://x", api_key="k", model="m", reasoning_effort=effort)
    payload = llm._payload([], temperature=0.0, max_tokens=10)
    assert {k: v for k, v in payload.items() if k == "reasoning_effort"} == sent


def test_null_completion_content_becomes_empty_string():
    data = {"choices": [{"message": {"content": None, "reasoning": "hmm"}}]}
    assert OpenAICompatChatLLM._content(data) == ""
