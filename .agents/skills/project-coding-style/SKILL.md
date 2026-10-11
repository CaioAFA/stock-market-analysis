---
name: project-coding-style
description: Write or refactor code in the B3 market analytics project using its readability, early return, shared helper, and central configuration conventions. Use for implementation and code review in this repository; do not invoke for documentation-only work.
---

# Project coding style

Apply these conventions when changing code in the B3 market analytics repository. Follow the existing language and framework conventions where they are more specific.

- Write small functions with one clear responsibility. Give functions and variables names that explain their purpose. Split a function when it mixes orchestration, validation, data transformation, and persistence.
- Use early returns for invalid input, already-complete work, and no-op cases when this makes the main path easier to read. Keep error messages concrete.
- Keep DAG tasks focused on orchestration. Put reusable source parsing, storage, and service operations in `airflow/include/` modules.
- Group multiple related modules in a purpose-named directory instead of adding each file to a broad root directory. For example, keep COTAHIST ingestion modules under `airflow/include/cotahist/` rather than directly in `airflow/include/`. Apply the same principle throughout the project, adding subdirectories when they make a cohesive domain or feature easier to navigate; do not create folders for a single file without a clear organizational benefit.
- Combine imports from the same module in one declaration. When several imported names need a multiline layout, use a parenthesized import and place one name per line; follow a language-specific formatter when it prescribes a different valid layout.
- Leave a blank line after a completed `if`/`else` or `try`/`except`/`finally` block before the next distinct step. Use the same separation when straight-line code changes responsibility, so each code paragraph has one subject.
- Use two blank lines after class, function, and method definitions before the next definition or distinct code section.
- Add concise docstrings to classes and methods, especially when their purpose is not clear from the name and signature. Add a function docstring when its purpose is not immediately clear. When inputs or outputs are not straightforward, include a small input/output example in the docstring.
- Type-hint every function and method parameter and return value. At framework boundaries where a precise type is unavailable, use the narrowest practical type, including `Any` when needed.
- When one Airflow task passes a small, known set of values to another, use separate named, typed parameters instead of a `dict`. Use a typed value object or `dict` only when the values form a larger cohesive payload and named parameters would obscure the task interface.
- Before adding a helper, search `airflow/include/common/` and nearby modules for an existing one. Put logic shared by multiple modules in `airflow/include/common/`; keep code used only once near its caller. Avoid duplicate implementations and abstract helpers that merely rename a single library call.
- Wrap repeated or distracting library boilerplate in small, domain-named functions. Let the wrapper own the library details, while callers express the business step. Do not build a generic framework for one use case.
- Keep shared runtime settings and values such as bucket names, environment variable names, and parameters used by multiple modules in `airflow/include/config.py` (or the existing central config module if one is established). Read environment-backed values there and validate required settings at the boundary. Do not put credentials or deployment-specific bucket names in source code.
- Define the project default time zone in `airflow/include/config.py` and import it where needed; do not repeat the time-zone identifier in individual modules.
- Do not add Airflow pools, `max_active_tis_per_dag`, or other concurrency limits unless a documented operational constraint requires them or the user asks for them.
- Log important lifecycle events, validation results, external-library operations, and meaningful counts so Airflow task logs explain a run's progress. Never log credentials, connection secrets, or full raw source records.
- Put reusable platform-connection code in `airflow/include/common/connections/`. Name adapters for the capability they provide, such as `cloud_storage.py` or `analytical_warehouse.py`, rather than the current vendor, unless a vendor-specific behavior must be exposed.
- Use constants for repeated domain values; leave one-off, obvious values local. Pass values as parameters when a function needs to be reusable or easy to test.
- Use explicit, domain-oriented names for complex operations. Prefer a longer name when it prevents ambiguity, while keeping names readable rather than turning them into sentences.
- Preserve the raw/bronze data contract and operational behavior while refactoring. Prefer the smallest change that makes the code clear, and verify the changed behavior with focused checks.

When reviewing code, call out concrete violations of these conventions and suggest the smallest useful correction. Do not demand stylistic rewrites that add complexity without improving readability or reuse.
