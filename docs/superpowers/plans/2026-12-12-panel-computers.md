# Every computer on the phone panel — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

**Goal:** the Android panel shows a page with every paired computer, fed by the bridge.
**Architecture:** bridge thread pushes a summary to the local agent; a Custom HTML widget draws it.
**Tech Stack:** Python 3 stdlib bridge, plain HTML/CSS/JS widget.
**Spec:** docs/superpowers/specs/2026-12-12-panel-computers-design.md

## Global Constraints
- Push key `cyd-computers`, every 2 s, `ttl=20`, only with 2+ computers, never in `--demo`.
- Stdlib only; widget builds text with `textContent`.

## Review Focus
- Display unplugged: the computer on screen is still polled, so its card does not freeze.
- Local agent down: the push fails quietly (logged once), the display keeps working.
- `add-page` run twice: one page, updated, not two; other settings untouched.

### Task 1: bridge push
**Files:** `bridge/phonebox_cyd_bridge.py`, `tests/test_bridge.py`
- Produces: `Bridge.msg_panel() -> dict|None`, `Bridge.panel_tick()`, `Agent.push(key, obj, ttl)`; `poll_pc` polls
  the active computer while `self.ser is None`.
- Tests: `test_panel_message`, `test_panel_needs_two_computers`, `test_panel_push_failure_is_quiet`,
  `test_active_computer_polled_without_display`, `test_no_panel_in_demo`.
- Verify: `python3 -m pytest -q tests` → all pass. Commit "bridge: push every computer to the phone panel".

### Task 2: widget and add-page
**Files:** `panel/computers.html`, `bridge/phonebox_cyd_bridge.py` (`cmd_add_page`, `page_with_widget`), tests.
- Tests: `test_add_page_adds_once_and_updates`, `test_add_page_keeps_other_pages`.
- Verify on the Honor: page shows both computers, minipc stopped → red, restarted → green. Screenshot via adb.
- Commit "panel: a Custom HTML page with every computer".

### Task 3: docs
README section "On the phone panel", Privacy line, screenshot `docs/screenshots/9-panel.png`. Commit.
