# Code conventions

Rules that hold across the code. Facts about one module live in its docstrings; the
folders are in the Layout table of the [README](../README.md).

## General

Write clean code for humans: code a reader understands on the first pass.

- **One job each.** Small modules and functions with a single responsibility. If a
  name needs "and", split it.
- **Few arguments.** App-wide singletons come from cached accessors
  (`get_settings()`, `get_client()`), not from argument chains; tests swap them via
  env vars and `cache_clear()` or a patch. Pass in only what the caller must choose.
- **Fail loudly.** Catch only errors you can handle, never a bare `except Exception`.
  Return a clear error instead of a silent default.
- **No dead code.** No commented-out code, no unused helpers, no abstractions "just
  in case". Git keeps the history.
- **Names say what something does.** Prefer a clear long name to a short vague one,
  and the same word for the same thing everywhere.
- **Group with blank lines.** A blank line between groups of related lines, after a
  docstring, and before the final `return`.
- **Check the docs** of the pinned library version before using an API or a setting.

## Structure

- A package exports its public interface in `__init__.py` (with `__all__`), and the
  rest of the app imports from there. Tests may import a submodule. Exception:
  `cli/` (only `main`).
- Imports go one way: `cli/` → `workflow/` → `nodes/` → the rest. Nothing below
  `workflow/` imports it.
- Model calls only in `llm/`, with one prompt file per call in `llm/prompts/`, named
  like the call. `policy/` holds business rules: no model, no I/O. `models/` holds
  data and the code that builds or reads it: no I/O, no model calls, no settings.
- Which model a call uses is decided only in `Settings`.
- One file per node in `nodes/`. Node names and edge labels come only from
  `nodes/names.py`, never as string literals.
- Every run goes through `runner.run_thread`; a thread's status comes only from
  `checkpoint.run_status`.
- What a node needs (knowledge base, tools, model calls) comes through the runtime
  context (`WorkflowContext`), never through the state: the state is saved.
- A command checks what it needs (API key, database, index) before the first ticket,
  so a missing piece costs no API call.
- Models in the graph state are immutable: `frozen=True`, tuples instead of lists. A
  node returns a new object, never edits one in place. Build it with the
  constructor: `model_copy(update=...)` skips validation.
- A `Protocol` lives with the code that uses it, not with the code that implements it.

## Model calls and tools

- Structured output (triage, strategy, query) runs through Pydantic AI agents on
  `anthropic_model`; the tool loop and the reply use the SDK client. Both come from
  `llm/client.py`. The reply stays on the SDK: Pydantic AI 2.77 does not map
  citations on `search_result` blocks.
- A fixed rule on a model's answer is fixed in code (`policy/`), not by asking the
  model again.
- Text from a customer or another system (ticket, memory, tool result) goes into a
  prompt inside tags, under a rule that it is untrusted.
- Every tool call of a ticket goes through `guarded_tools` (hooks). A tool with an
  effect gets a guard that blocks it until a person approved it, is offered only
  behind a setting, and does its effect at most once.
- A tool failure is an error on its `ToolCall`, never raised into the workflow.

## Privacy

- Every query on `customer_memories` filters by `customer_id`. Test a new query with
  two customers.
- `logger, safe_log = get_loggers(__name__)`: `logger` writes to the console only,
  `safe_log` also exports the line.
- `safe_log` gets only ids, counts, labels, scores and citations (`refunds.md#2`).
  Never text from a ticket, customer, reviewer, policy, reply, query, memory, tool
  or error, and never file paths.
- For a caught error, log its type with `safe_log` and the full error with `logger`.

## Types

- Type everything: arguments, return values, attributes. `Any` only where no real
  type exists; `# type: ignore[code]` or `cast` only where a library has no real
  type, with a comment saying why.
- A type from a module that is imported lazily goes under `if TYPE_CHECKING:`.
- A node returns `TicketUpdate` (only the keys it writes), never `TicketState`.
- A `TypedDict` has no defaults: mark keys that may be missing with `NotRequired`.
- A `dataclass` for internal objects, pydantic for data from outside (files, model
  output), a `TypedDict` where LangGraph needs a plain dict.
- A method that builds a new object names its class as return type; `Self` only
  where a validator returns `self`.
- A leading underscore only for a private attribute of a class. Module-level names
  get none: constants are `UPPER_CASE`, helpers plain `snake_case`. Exception:
  `autouse` fixtures never requested by name.

## Tests

- Test behaviour: run the real graph and fake only the model calls, with the
  `triage` fixture from `conftest.py` (it brings the other fakes). No real model
  request can leave a test.
- Single behaviours use fakes; `test_composition.py` runs the real pieces together
  once (graph, order server and ledger, guard, audit). A new piece joins it.
- A test must be able to fail when our code is wrong. No tests of constants,
  declarations, defaults or pydantic itself.
- Never import from `conftest.py`; shared test data goes in `tests/helpers.py`.
- Tests that need PostgreSQL are marked `postgres` and use the `knowledge_db`
  fixture; `make unit-test` skips them.

## Writing

- Code, comments, docs and commit messages in plain, short English.
- Comments say why, not what. No history in comments ("was", "now", "no longer").
- Prefer docstrings to comments where a reader looks things up: modules, classes,
  functions, fields (pydantic with `use_attribute_docstrings=True`), TypedDict keys
  and type aliases. A `#` comment stays for a note on one line of code.
