import contextlib
import importlib
import sys
from types import ModuleType, SimpleNamespace

import pytest
from sqlalchemy import Column, DateTime, Integer, String, Text
from sqlalchemy.orm import declarative_base

_Base = declarative_base()


class _AuditLog(_Base):
    __tablename__ = "audit_log_test"
    id = Column(Integer, primary_key=True)
    username = Column(String)
    command = Column(String)
    command_arguments = Column(Text)
    command_result = Column(Text)
    creation_time = Column(DateTime)


def _stub_module(monkeypatch, name, **attrs):
    module = ModuleType(name)
    module.__dict__.update(attrs)
    monkeypatch.setitem(sys.modules, name, module)
    return module


class _FakeRow:
    def __init__(self, ident):
        self.ident = ident

    def to_dict(self):
        return {"id": self.ident}


class _FakeResult:
    def __init__(self, rows, count):
        self._rows = rows
        self._count = count

    def scalars(self):
        return self

    def all(self):
        return self._rows

    def scalar_one(self):
        return self._count


class _FakeSession:
    def __init__(self, rows, count):
        self._rows = rows
        self._count = count

    def execute(self, _stmt):
        return _FakeResult(self._rows, self._count)


@pytest.fixture
def audit_log(monkeypatch):
    # rcon/__init__ connects to Redis on import, so stub the models module
    # that audit_log imports from (AuditLog, enter_session are patched below).
    _stub_module(monkeypatch, "rcon", models=None)
    _stub_module(
        monkeypatch,
        "rcon.models",
        AuditLog=_AuditLog,
        enter_session=None,
    )
    _stub_module(
        monkeypatch,
        "rconweb.api.auth",
        api_response=lambda result=None, failed=True, command=None, **kw: {
            "result": result,
            "failed": failed,
            "command": command,
        },
        login_required=lambda *a, **k: lambda f: f,
    )
    _stub_module(
        monkeypatch,
        "rconweb.api.decorators",
        permission_required=lambda *a, **k: lambda f: f,
        require_http_methods=lambda methods: lambda f: f,
    )
    _stub_module(monkeypatch, "rconweb.api.utils", _get_data=lambda request: {})
    sys.modules.pop("rconweb.api.audit_log", None)
    module = importlib.import_module("rconweb.api.audit_log")

    rows = [_FakeRow(1), _FakeRow(2)]

    @contextlib.contextmanager
    def fake_session():
        yield _FakeSession(rows, count=2)

    monkeypatch.setattr(module, "enter_session", fake_session)
    return module


def test_get_audit_logs_without_page_returns_paged_shape(audit_log):
    # The issue: the response shape must not depend on whether `page` is passed.
    request = SimpleNamespace(GET={})
    response = audit_log.get_audit_logs.__wrapped__(request)

    result = response["result"]
    assert isinstance(result, dict), (
        f"expected paged dict, got {type(result).__name__}: {result!r}"
    )
    assert result["audit_logs"] == [{"id": 1}, {"id": 2}]
    assert result["page"] == 1
    assert result["page_size"] == 10
    assert result["total_entries"] == 2
    assert result["total_pages"] == 1
