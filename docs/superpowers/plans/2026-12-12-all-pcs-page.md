# "All computers" page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A CYD page, second in the swipe order, with one card per paired computer showing CPU, GPU, RAM and network, shown only with 2+ computers.

**Architecture:** The bridge polls every computer's `/api/state` every 2 s (one thread per computer; the one on screen reuses the main loop's reading) and `/api/quotas` every 30 s, and sends one `all` message every 2 s. The firmware adds logical page 7, placed at visual column 1 when visible, builds cards for 2 / 3–4 / 5–6 computers, and keeps sparkline history itself.

**Tech Stack:** Python 3 standard library + pyserial (bridge, pytest); C++ Arduino, LVGL 8.3.11, ArduinoJson 7 (firmware, PlatformIO env `cyd`).

**Spec:** `docs/superpowers/specs/2026-12-12-all-pcs-page-design.md`

## Global Constraints

- Logical page ids 0–6 unchanged (bridge `QUOTAS_PAGE = 1`, `PROCS_PAGE = 4`, `/page?n=`); the new page is logical 7.
- The page exists in the swipe order only while 2+ computers are paired; no gaps when hidden.
- At most 6 computers (`MAX_COMPUTERS`, `MAX_PCS`).
- Colors: CPU `C_TEAL`, GPU `C_LIME`, RAM `C_PURPLE`, network `C_ORANGE`; card `C_CARD`; on-screen computer border `C_TEAL`.
- Text in English and Italian (`src/i18n.*`); firmware version becomes `1.3.0`.
- Serial: one `all` message every 2 s, integers only.

## Review Focus

- A computer that goes down while the page is open: its card turns red within ~4 s, the others keep updating (one slow computer must not stall the rest) — Task 1 test `test_all_message_marks_a_computer_that_stops_answering`.
- The computer on screen: its card must match Home (same reading, not a second request) — Task 1 test `test_all_uses_the_main_loop_reading_for_the_computer_on_screen`.
- GPU missing (`pc.gpu` null, e.g. a server without a GPU): card shows `--`, no crash — Task 1 test `test_summarize_state_without_gpu`.
- Count changes between 2 and 3 computers at runtime (restart of the bridge with a new list): the firmware rebuilds the layout and keeps dots/pages consistent — Task 2 manual check step.
- Requesting `/page?n=7` with a single computer: ignored, no blank page — Task 2 manual check step.

---

### Task 1: Bridge — poll every computer and send `all`

**Files:**
- Modify: `bridge/phonebox_cyd_bridge.py` (`Bridge.__init__`, `msg_state`, `msg_quotas`, `check_pcs` → `poll_pc`, `step`, `run`, `DemoAgent`)
- Test: `tests/test_bridge.py`

**Interfaces:**
- Produces: `summarize_state(s: dict) -> dict` → `{"c": int|None, "g": int|None, "r": int|None, "n": int}` (CPU %, GPU util %, RAM % = round(used*100/total), download bytes/s); `claude_pct(q: dict) -> int|None` (first limit of provider `claude`, else of the first provider, as `msg_quotas`); `Bridge.msg_all(force=False) -> dict|None` → `{"t": "all", "l": [{"ok": 0|1|2, "c", "g", "r", "n", "cl"}, ...]}` in `self.pcs` order, `None` with fewer than 2 computers or when sent less than 2 s ago (unless `force`); values omitted when `ok != 1`.
- Per computer, `self.pcs[i]` gains `"sum"` (last `summarize_state`) and `"cl"` (last `claude_pct`).

- [ ] **Step 1: Write the failing tests** in `tests/test_bridge.py`, reusing `two_pc_bridge`:
  - `test_summarize_state` — `{"pc": {"cpu": 12.6, "gpu": {"util": 33.4}, "ramUsedGb": 3, "ramTotalGb": 12, "netDownBps": 1500.7}}` → `{"c": 13, "g": 33, "r": 25, "n": 1501}`.
  - `test_summarize_state_without_gpu` — `{"pc": {"cpu": 5, "ramUsedGb": 1, "ramTotalGb": 0}}` → `{"c": 5, "g": None, "r": None, "n": 0}`.
  - `test_claude_pct` — `{"providers": [{"id": "codex", "limits": [{"percent": 5}]}, {"id": "claude", "limits": [{"percent": 41.6}]}]}` → `42`; `{"providers": []}` → `None`.
  - `test_all_uses_the_main_loop_reading_for_the_computer_on_screen` — after `br.msg_state()` on computer 0, `br.pcs[0]["sum"]["c"] == 12` (STATE cpu 12.5 → 12 or 13, assert `== round(12.5)`), and `br.poll_pc(0)` does not call the agent while 0 is active (FakeAgent records gets: add a `gets` list to `FakeAgent`).
  - `test_all_message_marks_a_computer_that_stops_answering` — `br.poll_pc(1)` with a remote whose `get` raises `OSError` → `br.pcs[1]["ok"] is False`; `msg_all(force=True)["l"][1] == {"ok": 0}`; with it answering → `{"ok": 1, "c": .., "g": .., "r": .., "n": .., "cl": None}`.
  - `test_all_needs_two_computers` — a bridge with one computer → `msg_all(force=True) is None`.
  - Extend `test_demo_has_two_computers`: after `br.step()` and one `br.poll_pc(1)`, an `all` message is sent with two entries.
- [ ] **Step 2: Run** `python3 -m pytest -q tests` — the new tests FAIL (`summarize_state` not defined).
- [ ] **Step 3: Implement.** `summarize_state` and `claude_pct` at module level next to `toggle_key`; `msg_quotas` uses `claude_pct` semantics unchanged and stores `self.pcs[active]["cl"]`; `msg_state` stores `self.pcs[active]["sum"]`. Replace `check_pcs` with `poll_pc(i) -> None` (one pass: skip when `i == self.active`; `/api/state` → `sum`, `ok`; `/api/quotas` at most every 30 s per computer → `cl`; errors set `ok = False` and log once per down-transition, as `check_pcs` does) and `poll_loop(i)` (calls `poll_pc(i)` then sleeps 2 s, forever); `run()` starts one `poll_loop` thread per computer when 2+. `step()` sends `msg_all()` after `msg_pcs`; on resync `force=True`. `DemoAgent` already answers `/api/state` and `/api/quotas`.
- [ ] **Step 4: Run** `python3 -m pytest -q tests` and `uvx --with types-pyserial --with pytest mypy --ignore-missing-imports bridge/phonebox_cyd_bridge.py tests/test_bridge.py` — all pass, no mypy issues.
- [ ] **Step 5: Commit** `bridge: poll every paired computer every 2 s and send them to the display`.

### Task 2: Firmware — the page, its place in the swipe order, the cards

**Files:**
- Modify: `src/ui.cpp` (pages/navigation, new `buildAll`, `onAll`, `choosePc`), `src/i18n.h`, `src/i18n.cpp`, `src/main.cpp` (`FW_VERSION "1.3.0"`)

**Interfaces:**
- Consumes: `{"t":"all","l":[{ok,c,g,r,n,cl}]}` from Task 1; existing `{"t":"pcs"}` (names, links, active).
- Produces: logical page 7; `{"c":"pc","n":i}` + go to Home on a card tap (same message as the picker).

- [ ] **Step 1: Pages in visual order.** `NPAGES 8`; `static int order[NPAGES]` (visual column → logical id) and `static int nVisible`; `static void layoutTiles()` places each visible tile with `lv_obj_set_pos(tile, col * 320, 0)` and sets `((lv_tileview_tile_t *)tile)->dir` (LEFT unless first, RIGHT unless last), hides logical 7 (`LV_OBJ_FLAG_HIDDEN`, moved to column 9) unless `pcCount >= 2`, where the order is `{0, 7, 1, 2, 3, 4, 5, 6}`; called from `ui_init` and from `onPcs` when `pcCount >= 2` changes. Dots: `nVisible` dots, the active one at `curPage`'s visual column (dots 8..: hidden). `ui_goto_page(7)` while hidden: return without effect. `tvCb`/`page` messages keep sending logical ids.
- [ ] **Step 2: Cards.** `buildAll(lv_obj_t *p)` creates nothing until data; `static void layoutCards(int n)` deletes the tile's children and builds: n=2 → two cards 154×220 at x 4/162, y 4, header (dot `pb_f12`, name `pb_f16m`), second line link + `Claude N%` (`pb_f12`, `C_DIM`), four rows every 44 px from y 44 (label `pb_f11b` in the metric color, bar 4 px `C_TRACK` track, value right-aligned `pb_f12`), a 40-point `lv_chart` 22 px under each row; n=3–4 → 2×2 cards 154×104, rows every 17 px from y 36, no charts; n=5–6 → 3×2 cards 102×104, header + four lines `LABEL value` (`pb_f12`). Unreachable: red dot and `tr(T_NOT_REACHABLE)` instead of the rows. Active card border 2 px `C_TEAL`. Rebuild only when `n` changes; `onAll` updates labels/bars/charts in place. Network: per computer a 30-sample ring of `n`; bar = current / max(ring) (0 when max is 0), value via `fmtRateStr`.
- [ ] **Step 3: Tap.** Factor the body of `pickCb` into `static void choosePc(int i)`; the picker and a card tap both call it, the card then calls `ui_goto_page(0)`. `pcActive` changes refresh the card borders.
- [ ] **Step 4: Text.** `T_NOT_REACHABLE`: "not reachable" / "non raggiungibile".
- [ ] **Step 5: Build and flash** (`systemctl --user stop phonebox-cyd && pio run -e cyd -t upload && systemctl --user start phonebox-cyd`). Expected: SUCCESS, `/ping` → `"fw": "1.3.0"`.
- [ ] **Step 6: Check on the display** via the control port: `/page?n=7` + `/shot` shows two cards with live values (asus, minipc); swipe order Home → cards → quotas (`/tap` drag x 300→20); `/tap` on the minipc card → Home shows minipc; stop the minipc agent → its card goes red within ~4 s, restart → green. Restart the bridge in `--demo` with a temporary 3–4 computer list is not possible (demo has 2): verify the 2×2 and 3×2 layouts by adding temporary fake entries to a scratch `--computers` file (unreachable hosts) and restarting the bridge against it, then restore. With a single computer (`--computers` pointing to an empty file): 7 dots, `/page?n=7` ignored.
- [ ] **Step 7: Commit** `firmware 1.3.0: a page with every paired computer`.

### Task 3: Docs, screenshot, release prep, add-on row

**Files:**
- Modify: `README.md`, `docs/screenshots/` (add `8-all-computers.png` from `--demo`), PhoneBox fork `README.md` on branch `docs/addon-phonebox-cyd-1.2` (PR #1643)

- [ ] **Step 1: README.** Pages: eight pages (the second, "All computers", only with 2+ computers; tap a card to show it on Home); Several computers: mention the page; Privacy: each paired computer gets `/api/state` every 2 s and `/api/quotas` every 30 s (replaces `/api/wake/macs` every 30 s); How it works: `all` message; screenshots table: add the new one; flash command and image name `1.3.0`.
- [ ] **Step 2: Screenshot** from `--demo` (stop the service, run the demo bridge, `/page?n=7`, `/shot`, stop the demo by the PID holding `/dev/ttyUSB0` other than the service's, restart the service).
- [ ] **Step 3: Verify** `python3 -m pytest -q tests`, mypy as in Task 1, `pio run -e cyd`. Expected: all pass.
- [ ] **Step 4: Commit** `README: the all-computers page`. Push, merged image and release `v1.3.0` only after the user confirms.
- [ ] **Step 5: Add-on row**: replace "`/api/wake/macs` every 30 s to see whether the others answer" with "`/api/state` every 2 s and `/api/quotas` every 30 s for each of them, for the page with all computers"; mention the page in "What it does". Commit on the PR branch, push after the user confirms.
