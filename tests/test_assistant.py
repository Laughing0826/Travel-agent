import asyncio
import json
from types import SimpleNamespace as NS

import pytest

from app import agent, ai, config, trips
from helpers import day, make_trip


class FakeClaude:
    """Just enough of the Managed Agents API to run one turn, with a dropped stream in the middle."""

    def __init__(self):
        self.log, self.made, self.streams = [], [], 0
        self.beta = NS(environments=NS(create=self._make("env")), agents=NS(create=self._make("agent"), update=None),
                       sessions=NS(create=self._make("session"), events=self))

    def _make(self, kind):
        async def create(**kw):
            self.made.append((kind, kw))
            return NS(id=f"{kind}_1")
        return create

    def with_options(self, **_):
        return self

    def _add(self, type_, **kw):
        self.log.append(NS(id=f"e{len(self.log)}", type=type_, processed_at=1, **kw))

    async def send(self, session, events):
        for e in events:
            if e["type"] == "user.message":
                self._add("user.message")
                self._add("agent.custom_tool_use", name="create_trip", input={"title": "Osaka"},
                          evaluated_permission="allow")
                self._add("agent.custom_tool_use", name="get_trip", input={"trip_id": 999},
                          evaluated_permission="allow")
                self._add("session.status_idle", stop_reason=NS(type="requires_action"))
            else:
                self._add("user.custom_tool_result", custom_tool_use_id=e["custom_tool_use_id"],
                          is_error=e["is_error"], content=e["content"])
                if sum(x.type == "user.custom_tool_result" for x in self.log) == 2:
                    self._add("agent.message", content=[NS(type="text", text="Added Osaka.")])
                    self._add("session.status_idle", stop_reason=NS(type="end_turn"))

    async def _iter(self, items):
        for i in items:
            yield i

    def list(self, session):
        return self._iter(list(self.log))

    async def stream(self, session):
        self.streams += 1
        outer = self

        class S:
            async def __aenter__(self):
                return outer._iter([])  # ends at once, like a dropped connection

            async def __aexit__(self, *a):
                return False
        return S()


def test_assistant_runs_tools_once_and_survives_a_dropped_stream(user, monkeypatch):
    fake = FakeClaude()
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(ai, "client", lambda: fake)

    async def go():
        agent.send(user, "Add an Osaka trip")
        with pytest.raises(ValueError):
            agent.send(user, "again")
        await agent._busy[user]
    asyncio.run(go())
    assert [t["title"] for t in trips.list_trips(user)] == ["Osaka"]
    assert [m["text"] for m in agent.transcript(user)["messages"]] == ["Add an Osaka trip", "Added Osaka."]
    assert sorted(e.is_error for e in fake.log if e.type == "user.custom_tool_result") == [False, True]
    assert fake.streams == 2
    session = dict(fake.made)["session"]
    assert session["async_tools"] == {"type": "enabled"} and session["budget"]["type"] == "limit"


def test_agent_tools_cannot_delete_send_or_book():
    names = {t["name"] for t in agent.definition()["tools"]}
    assert not any(w in n for n in names for w in ("delete", "remove", "email", "book", "pay"))
    assert all(t["input_schema"]["type"] == "object" for t in agent.definition()["tools"])


def test_assistant_records_an_expense(user):
    t = make_trip(user, currency="JPY")
    run = lambda tool, **a: asyncio.run(agent.call_tool(user, tool, a))
    run("add_traveller", trip_id=t, name="Alex")
    run("add_expense", trip_id=t, title="Lunch", amount=3000, day=day(60), category="food", paid_by="alex")
    s = json.loads(run("get_trip_spending", trip_id=t))
    assert s["total"] == 3000 and s["mine"] == 1500 and s["settle"][0]["amount"] == 1500
    with pytest.raises(ValueError, match="Travellers"):
        run("add_expense", trip_id=t, title="Tea", amount=1, day=day(60), paid_by="Nobody")
