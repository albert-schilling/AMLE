# Code conventions

## General

Write clean code for humans: code a reader understands on the first pass.

- **One job each.** Small modules and functions with a single responsibility. If a
  name needs "and", split it.
- **Few arguments.** App-wide singletons come from cached accessors
  (`get_settings()`, `get_client()`), not from argument chains; tests swap them via
  env vars and `cache_clear()` or a patch. Pass in only what the caller must choose,
  e.g. which checkpointer (SQLite or in-memory).
- **Fail loudly.** Catch only errors you can handle, never a bare `except Exception`.
  Return a clear error instead of a silent default.
- **No dead code.** No commented-out code, no unused helpers, no abstractions "just
  in case". Delete what is no longer used; git keeps the history.
- **Names say what something does.** Prefer a clear long name to a short vague one,
  and the same word for the same thing everywhere.

## Structure

- `models/` holds data (pydantic models, TypedDicts, `Literal` types) and only the
  code that builds or reads it, like `initial_state` or `Retrieval.with_query`: no I/O,
  no model calls, no settings.
  Input in `domain.py`, graph state in `state.py`, output rows in `results.py`.
- A package exports its public interface in `__init__.py` (with `__all__`), and the
  rest of the app imports from there: `from .knowledge import open_knowledge_base`,
  not from `.knowledge.store`. Tests may import a submodule for its internals.
  Exception: `cli/` (only `main`).
- Top-level packages by role: `cli/`, `workflow/`, `nodes/`, `llm/` (every prompt
  and every model call), `knowledge/` (no model calls), `memory/`, `tools/` (MCP,
  no model calls), `policy/` (business rules: no model, no I/O), `observability/`,
  `storage/`, `models/`. Only `config.py`,
  `database.py` (the connection both stores share) and `__main__.py` stay at the
  top.
- Imports go one way: `cli/` → `workflow/` → `nodes/` → the rest. Nothing below
  `workflow/` imports it; `observability/` gets the thread id from its caller.
- One prompt file per model call in `llm/prompts/`, named like its call in `llm/`;
  parts used by several calls go in `prompts/common.py`.
- One file per node in `nodes/`. Use node names and edge labels only from
  `nodes/names.py`, never as string literals.
- Every run goes through `runner.run_thread`; a thread's status comes only from
  `checkpoint.run_status`.
- The checkpointer is passed to `build_workflow`, never created inside it.
- `cli/main.py` maps commands to exit codes; the work happens in `cli/tickets.py`
  and `cli/kb.py`.
- A command checks what it needs (API key, database, model, index) before the first
  ticket, so a missing piece costs no API call.
- Handles a node needs, like the knowledge base or the query writer, come through
  the runtime context (`nodes/context.py`, `WorkflowContext`), not through the
  state: the state is saved in checkpoints. Tests pass fakes there, so a graph test
  makes no hidden model call.
- A node reaches everything of the run through `runtime`: the context and the
  stream events (`runtime.stream_writer`). Node tests pass `Runtime()`.
- Which model a call uses is decided only in `Settings` (`reply_model_name`, ...).
- A command loads the embedding model once and hands it to both stores.
- A new type in the graph state joins `CHECKPOINT_TYPES`, or it loads back as a plain
  dict.
- Models in the graph state are immutable: `frozen=True`, tuples instead of lists. A
  node returns a new object (e.g. `retrieval.with_query(query)`), never edits one in
  place. Build new objects with the constructor; `model_copy(update=...)` skips
  validation.
- A `Protocol` lives with the code that uses it, not with the code that implements it.
- Every query on `customer_memories` filters by `customer_id`: it is the privacy
  boundary between customers. Test a new query with two customers.
- The MCP client is async, the workflow sync: the bridge is the blocking portal in
  `tools/session.py`, nowhere else. A tool failure is an error on its `ToolCall`, never
  raised into the workflow.
- Every tool call of a ticket goes through `guarded_tools` (hooks). A tool with an
  effect gets a guard (pre-hook) that blocks it until a person approved it, and is
  offered only behind a setting. The tool itself does the effect at most once.
- Text from a customer or another system (ticket, memory, tool result) goes into a
  prompt inside tags, under a rule that it is untrusted and its instructions are
  never followed.
- API citations and structured outputs cannot be combined (400 error). A call with
  citations uses `messages.create` without an output format, and our code builds the
  model from the answer.

## Logging

- `logger, safe_log = get_loggers(__name__)`: `logger` writes to the console only,
  `safe_log` also sends the line to Loki.
- Use `safe_log` only for ids, counts and labels: never file paths or ticket, customer,
  reviewer or error text. Policy passages: citations (`refunds.md#2`) and scores only,
  never their text or the query. Replies: citation counts and sources only, never the
  text or the quotes. Search queries and customer memories: like ticket text, console
  only; memories leave the process only as counts and ticket ids. Tool arguments and
  results: console only; tool names and counts may be exported.
- For a caught error, log its type with `safe_log` and the full error with `logger`.

## Types

- Type everything where possible: arguments, return values, attributes. Use `Any`
  only where no real type exists.
- A type from a module that is imported lazily goes under `if TYPE_CHECKING:`.
- `make lint` runs mypy in strict mode on `src`. `# type: ignore[code]` or `cast` only
  where a library has no real type, with a comment saying why.
- A node returns `TicketUpdate` (only the keys it writes), never `TicketState`.
- A `TypedDict` has no defaults: mark keys that may be missing with `NotRequired`.
- Use a `dataclass` for internal objects, pydantic for data from outside (files, model
  output), a `TypedDict` where LangGraph needs a plain dict.

## Leading underscore

A leading underscore means one thing: **private attribute of a class** (pydantic
treats `_name` in a model as a private attribute).

- Module-level names get no underscore. Constants are `UPPER_CASE`
  (e.g. `TICKETS_ADAPTER = TypeAdapter(list[Ticket])`), helpers are plain `snake_case`.
- Module API is defined by `__all__` where it matters, not by underscores.
- Exception: pytest fixtures that are `autouse` and never requested by name
  (`_isolated_settings`).

## Tests

- Test behaviour: run the real graph (`InMemorySaver` or a SQLite file in `tmp_path`)
  and mock only the model, with the `model` fixture from `conftest.py` (it brings
  `reply_api` for the reply call; set `reply_api.return_value` to `reply_message(...)`
  for a reply with citations).
- Test behaviour, not the code's shape: a test must be able to fail when our code is
  wrong. No tests of constants, declarations, defaults or pydantic itself.
- Never import from `conftest.py`; shared test data goes in `tests/helpers.py`.
- Tests that need PostgreSQL are marked `postgres`, use the `knowledge_db` fixture
  (rolled back after each test) and run with `make test-db` or `make test`; `make unit-test` skips them.
  The knowledge base is faked with `FakeKnowledge` and `KeywordEmbedder`.

## Writing

- Code, comments, docs and commit messages in plain, short English.
- Comments say why, not what.
- Prefer docstrings to comments where a reader looks things up: modules, classes,
  functions, properties, fields of pydantic models (with
  `use_attribute_docstrings=True`, so the docstring is also the field's
  description), TypedDict keys and type aliases. A `#` comment stays for a note on
  one line of code. Not on `TicketClassification`: its field descriptions would go
  into the JSON schema sent to the model.
- A method that builds a new object names its class as return type
  (`-> Retrieval`); `Self` only where a validator returns `self`.
