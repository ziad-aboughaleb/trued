# Graph Report - trued (2026-12-19)

## Corpus Check

- cluster-only mode — file stats not available

## Summary

- 246 nodes · 533 edges · 21 communities (8 shown, 13 thin omitted)
- Extraction: 92% EXTRACTED · 8% INFERRED · 0% AMBIGUOUS · INFERRED: 44 edges (avg confidence: 0.91)
- Token cost: 957 input · 193 output

## Graph Freshness

- Built from commit: `ee2d49af`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)

- Repository Layout Management
- CLI Entry Point
- Module and Hook Loading
- User Interface Utilities
- UI Component Testing
- File Ignore Patterns
- CLI Command Testing
- Command Execution Testing
- Core Project Package

## God Nodes (most connected - your core abstractions)

1. `RepoLayout` - 36 edges
2. `RepoError` - 30 edges
3. `paint()` - 16 edges
4. `init()` - 13 edges
5. `load_module()` - 12 edges
6. `_FakeTTY` - 11 edges
7. `run()` - 11 edges
8. `_target_home()` - 10 edges
9. `save_repo_path()` - 10 edges
10. `cli()` - 10 edges

## Surprising Connections (you probably didn't know these)

- `test_build_ignore_set_collects_files_and_units()` --uses--> `RepoLayout` [INFERRED]
  tests/core/test_ignores.py → src/trued/common/paths.py
- `test_build_ignore_set_empty_files_dir()` --uses--> `RepoLayout` [INFERRED]
  tests/core/test_ignores.py → src/trued/common/paths.py
- `test_build_ignore_set_missing_files_dir()` --uses--> `RepoLayout` [INFERRED]
  tests/core/test_ignores.py → src/trued/common/paths.py
- `_make_repo()` --uses--> `RepoLayout` [INFERRED]
  tests/core/test_modules.py → src/trued/common/paths.py
- `test_find_repo_raises_when_uninitialized()` --uses--> `RepoError` [INFERRED]
  tests/common/test_paths.py → src/trued/common/errors.py

## Import Cycles

- None detected.

## Communities (21 total, 13 thin omitted)

### Community 0 - "Repository Layout Management"

Cohesion: 0.11
Nodes (19): find_repo(), RepoLayout, _target_home(), _validate_repo(), _make_repo(), reset_state(), test_find_repo_raises_when_uninitialized(), test_is_valid_and_missing() (+11 more)

### Community 1 - "CLI Entry Point"

Cohesion: 0.08
Nodes (6): main(), init(), StateError, TruedError, save_repo_path(), run()

### Community 2 - "Module and Hook Loading"

Cohesion: 0.12
Nodes (15): RepoError, _change_hook_map(), _check_no_imports(), _hook_tuple(), load_module(), load_modules(), Module, ModuleSet (+7 more)

### Community 3 - "User Interface Utilities"

Cohesion: 0.10
Nodes (14): Context, _color_enabled(), confirm(), _demo(), error(), heading(), info(), init() (+6 more)

### Community 4 - "UI Component Testing"

Cohesion: 0.16
Nodes (13): _FakeTTY, _reset_ctx(), test_confirm_eof_returns_false(), test_confirm_interactive(), test_confirm_non_interactive(), test_confirm_retries_on_invalid_input(), test_output_helpers(), test_paint_respects_tty_and_no_color() (+5 more)

### Community 5 - "File Ignore Patterns"

Cohesion: 0.13
Nodes (6): build_ignore_set(), IgnoreSet, test_build_ignore_set_collects_files_and_units(), test_build_ignore_set_empty_files_dir(), test_build_ignore_set_missing_files_dir(), test_ignore_set_matches_patterns_and_managed()

### Community 6 - "CLI Command Testing"

Cohesion: 0.18
Nodes (6): cli(), _reset_ctx(), test_init_creates_required_dirs_and_saves_pointer(), test_init_dry_run_makes_no_changes(), test_init_rejects_existing_valid_repo(), test_init_rejects_non_empty_dir()

### Community 7 - "Command Execution Testing"

Cohesion: 0.22
Nodes (9): CommandError, _reset_ctx(), test_run_dry_run_skips_subprocess(), test_run_executes_command(), test_run_missing_command_raises_command_error(), test_run_nonzero_exit_ignored_when_check_false(), test_run_nonzero_exit_raises_with_capture_detail(), test_run_sudo_prepends_when_non_root() (+1 more)

## Knowledge Gaps

- **1 isolated node(s):** `trued`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 96 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **13 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions

_Questions this graph is uniquely positioned to answer:_

- **Why does `RepoLayout` connect `Repository Layout Management` to `CLI Entry Point`, `Module and Hook Loading`, `File Ignore Patterns`?**
  _High betweenness centrality (0.135) - this node is a cross-community bridge._
- **Are the 15 inferred relationships involving `RepoLayout` (e.g. with `RepoError` and `reset_state()`) actually correct?**
  _`RepoLayout` has 15 INFERRED edges - model-reasoned connections that need verification._
- **What connects `trued` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `Repository Layout Management` be split into smaller, more focused modules?**
  _Cohesion score 0.10531400966183575 - nodes in this community are weakly interconnected._
- **Why does `RepoError` connect `Module and Hook Loading` to `Repository Layout Management`, `CLI Entry Point`, `File Ignore Patterns`?**
  _High betweenness centrality (0.115) - this node is a cross-community bridge._
- **Are the 10 inferred relationships involving `RepoError` (e.g. with `RepoLayout` and `test_find_repo_raises_when_uninitialized()`) actually correct?**
  _`RepoError` has 10 INFERRED edges - model-reasoned connections that need verification._
- **Should `CLI Entry Point` be split into smaller, more focused modules?**
  _Cohesion score 0.08076923076923077 - nodes in this community are weakly interconnected._
