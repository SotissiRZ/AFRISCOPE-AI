import uuid

import pytest

from app.core.permissions import Actor, Permission, PermissionDenied
from app.tools.registry import Tool, ToolArguments, ToolRegistry, ToolStatus
from app.tools.search_tools import SearchDocumentsTool
from tests.test_answering import PASSAGES

READER = Actor(
    user_id=uuid.uuid4(),
    organization_id=uuid.uuid4(),
    permissions=frozenset({Permission.DOCUMENTS_READ.value, Permission.CHAT_USE.value}),
)
NO_RIGHTS = Actor(user_id=uuid.uuid4(), organization_id=uuid.uuid4(), permissions=frozenset())


class RecordingRetriever:
    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[tuple[Actor, str, int]] = []
        self.error = error

    def search(self, actor, query, *, top_k=5):
        self.calls.append((actor, query, top_k))
        if self.error:
            raise self.error
        return PASSAGES[:top_k]


def registry(retriever: RecordingRetriever | None = None) -> tuple[ToolRegistry, RecordingRetriever]:
    retriever = retriever or RecordingRetriever()
    return ToolRegistry([SearchDocumentsTool(retriever, top_k=2)]), retriever


def test_search_runs_with_the_server_side_actor_and_fixed_top_k() -> None:
    tools, retriever = registry()
    call = tools.call(READER, "rechercher_documents", {"requete": "  chiffre d'affaires  "})
    assert call.ok and call.output == PASSAGES[:2]
    assert retriever.calls == [(READER, "chiffre d'affaires", 2)]
    assert call.duration_s >= 0


def test_unknown_tool_is_refused_without_running_anything() -> None:
    tools, retriever = registry()
    call = tools.call(READER, "executer_shell", {"commande": "dir"})
    assert call.status is ToolStatus.UNKNOWN_TOOL
    assert retriever.calls == []


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"requete": "ab"},
        {"requete": "x" * 2001},
        {"requete": 42},
        {"requete": "budget", "organization_id": str(uuid.uuid4())},  # élargir son périmètre
        ["budget"],
    ],
)
def test_invalid_arguments_are_rejected(arguments) -> None:
    tools, retriever = registry()
    call = tools.call(READER, "rechercher_documents", arguments)
    assert call.status is ToolStatus.INVALID_ARGUMENTS
    assert call.error.startswith(("Arguments invalides", "Les arguments"))
    assert retriever.calls == []


def test_permission_is_checked_before_arguments() -> None:
    tools, retriever = registry()
    call = tools.call(NO_RIGHTS, "rechercher_documents", {"requete": "ab"})
    assert call.status is ToolStatus.DENIED
    assert retriever.calls == []


def test_permission_denied_raised_by_the_tool_is_reported() -> None:
    tools, _ = registry(RecordingRetriever(PermissionDenied("Permission requise : x.")))
    call = tools.call(READER, "rechercher_documents", {"requete": "budget"})
    assert call.status is ToolStatus.DENIED


def test_internal_error_is_contained_and_not_detailed() -> None:
    tools, _ = registry(RecordingRetriever(RuntimeError("mot de passe=secret")))
    call = tools.call(READER, "rechercher_documents", {"requete": "budget"})
    assert call.status is ToolStatus.ERROR
    assert "secret" not in call.error


def test_duplicate_tool_names_are_refused() -> None:
    with pytest.raises(ValueError):
        ToolRegistry([SearchDocumentsTool(RecordingRetriever()), SearchDocumentsTool(RecordingRetriever())])


def test_tool_arguments_forbid_unknown_fields() -> None:
    class Args(ToolArguments):
        valeur: int

    class Double(Tool):
        name, description, arguments, permission = "doubler", "x", Args, Permission.CHAT_USE

        def run(self, actor, args):
            return args.valeur * 2

    tools = ToolRegistry([Double()])
    assert tools.call(READER, "doubler", {"valeur": 21}).output == 42
    assert tools.call(READER, "doubler", {"valeur": 21, "autre": 1}).status is ToolStatus.INVALID_ARGUMENTS
