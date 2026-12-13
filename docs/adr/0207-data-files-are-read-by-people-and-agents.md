# Data Files Are Also Read by People and Agents

**Status**: Accepted (Amends [ADR 0148](0148-factory-facts-are-declared-once-in-tables.md), decision 1). No code changes: the external download registry already works this way.

ADR 0148 decision 1 says a data file is used only when a consumer that is not Python reads the file directly. The external download registry, `downloads.yaml`, does not fit that wording. Its only code reader is the Python checker in `sandboxes/sandbox/downloads.py`, but its purpose is that an agent reads it before a large download, and `docs/agents/downloads.md` tells agents to read it. Under the old wording the list would have to move into a Python module that agents must open to find a source, or into a Markdown table that drifts from the checker.

## Decisions

1. **A data file may also be the list that people and agents read.** A version 1 data file is used when a consumer that is not Python reads it directly, or when documentation tells people and agents to read it as the one list of a fact. A single Python module interprets the file. This amends decision 1 of ADR 0148.
2. **One authority per fact still holds.** Documentation points to the file and does not copy its entries. A test parses the file with its Python interpreter, so the file and the interpreter cannot disagree unnoticed.

## Consequences

- `downloads.yaml` stays the registry of record, and `sandboxes/sandbox/downloads.py` stays its only interpreter.
- Another list that people or agents must find quickly may take this form, provided it has one interpreter and a test that reads it.
