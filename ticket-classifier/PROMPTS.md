# Prompts

## Optimizing AGENTS.md

- What can the agent extract from the run for the AGENTS.md?

## Check the Exercise and Create a Plan

Check the exercises for [WEEK AND DAY] and create a plan. Make explicit if some parts of the exercises are just meant as detours and probably should not stay as parts of the long-term ticket classifier / scout-bot.

## Explanation in German

Kannst du mir auf Deutsch kurz und knapp zusammenfassen, um was es in [ASSIGNMENT] geht? Was sollten wir im Kern lernen?

## Implement without Detours

Please implement [ASSIGNMENT], but without any detours. Only do what makes sense for the long run, no detours. Create a very short summary file when you are done. Update existing documentation, create new if sensible. Add diagrams and visualizations.

## Architecture and Code Structure Review

Please do a review of the last changes regarding architecture, readability, code structure, folder organization, file and variable names. Human readability is very important. What do you suggest to fix?

## Immediate Review and Fixes

Please do a review of the last changes regarding architecture, readability, code structure, folder organization, file and variable names. Human readability is very important. Implement you suggested fixes immediately.

## Organize TODOS

Please give all open todos a number and add a section below grouping the todos once by criticality and once by size (from small changes / low hanging fruits to complex tasks involving affecting many files).

## Review Tests

Please review the tests for best practices. Read docs/conventions.md (section Tests) first. Check:

- Behaviour, not shape: each test can fail when our code is wrong. No tests of constants, defaults, declarations or library behaviour.
- One behaviour per test; the name says what is expected ("test_late_order_is_at_least_medium"), not what is called.
- Arrange, act, assert in that order, separated by blank lines. Asserts check results, not internals, unless the call itself is the behaviour (no second model call, no refund paid).
- Fakes over mocks: fake only the edges (model, MCP server, database, clock). No patching of our own functions unless there is no other seam. No test can reach the real API.
- Fixtures and helpers: shared ones in conftest.py or helpers.py, no duplicates across files, no helper used only once, no fixture that hides what the test checks.
- Edge cases and failure paths: invalid model output, API errors, empty input, missing setup, privacy (no ticket text in spans or exported logs).
- Parametrize instead of copy-pasted tests; no loops or ifs inside a test.
- Speed and isolation: no sleeps, no order dependence, no shared state between tests; tmp_path for files.
- Gaps: behaviour in src/ that no test covers.
- Readability: a reader understands a test without opening other files. Plain, short names; types on helpers.

List the findings grouped by severity, then implement the fixes immediately. Run make lint, make format and make test afterwards.