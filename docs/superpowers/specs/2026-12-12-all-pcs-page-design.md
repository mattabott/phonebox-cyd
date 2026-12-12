# "All computers" page on the CYD — design

Date: 2026-12-12. Status: approved by the user in conversation (layout B, "va bene così, procedi").

## Intent

With several computers paired (1.2.0), the display shows one at a time. The user wants to see at a glance how
loaded each computer is — CPU, GPU, RAM, network: "the bottom bar of the Home page" — for all of them on one screen.

## Goals

- One page with a card per paired computer: name, link (USB / Wi-Fi / Tailscale), Claude usage when that computer
  has it, and CPU, GPU, RAM, network.
- Readable at a glance on the 320×240 panel; a computer that does not answer is obvious.
- Tap a card → that computer is shown on Home (same as choosing it in the picker), and the display goes to Home.

## Non-goals

- The Honor 7 / PhoneBox Android app (not ours; a separate project if ever).
- Temperatures, disks, processes, media on the cards (the user asked for the Home bottom bar's values only).
- Any change to how computers are paired or stored.

## Anti-goals

- The page must not appear with a single computer (it would duplicate Home).
- No gaps in the swipe order and no renumbering of the pages the bridge and `/page?n=` already know.
- No noticeable extra load: a few small requests per computer, nothing on the serial link beyond one short message
  every 2 s.

## Layout (approved: option B, "cards")

The second page in the swipe order (right after Home), only while 2+ computers are paired.

- **2 computers**: two cards side by side (154×220). Header: status dot + name; second line: link and, if any,
  `Claude N%`. Four rows: label (CPU teal, GPU lime, RAM purple, RETE orange), horizontal bar, value; under each
  row a sparkline of the recent history.
- **3–4 computers**: 2×2 grid (154×~104), header + four bar rows, no sparklines.
- **5–6 computers**: 3×2 grid, header + the four values as numbers only (bars do not fit).
- Unreachable computer: red dot, "non raggiungibile" / "not reachable", no values.
- The computer on Home has a teal border, as in the picker.
- Network bar: current download relative to that computer's recent maximum (the network charts already autoscale
  this way). Value: download rate, formatted like the Home tile.

Mockups: `.superpowers/brainstorm/*/content/layout-v2.html` (not committed).

## Approaches considered

1. **Bridge sends current values; firmware keeps the history** (chosen). One `all` message every 2 s with a few
   numbers per computer; the display pushes them into its own sparklines. Small serial traffic, history survives
   tile rebuilds as long as the count does not change.
2. Bridge keeps the history and sends the sparkline points. ~10× more serial data every 2 s for the same picture.
3. Firmware asks for each computer in turn (switching the active one). Disturbs Home and the other pages; rejected.

## How (decided)

- **Bridge**: a background poller reads `/api/state` of every computer every 2 s (the one on screen is already read
  every second: reuse that result) and `/api/quotas` of each every 30 s, for the Claude figure. It replaces today's
  30-s `/api/wake/macs` reachability check (`/api/state` answers that too). It sends
  `{"t":"all","l":[{ok, cpu, gpu, ram %, net down bytes/s, cl}, …]}` every 2 s while 2+ computers are paired; the
  list order and names are those of the existing `pcs` message.
- **Firmware**: logical page ids stay as they are (0 Home … 6 Music); the new page is logical id 7 but shown second.
  Tiles are placed by visual column; with fewer than 2 computers the page's tile is hidden and the columns close up.
  Dots follow the visual order. The card layout is rebuilt only when the number of computers changes; values update
  in place.
- **Tap a card**: same path as the picker (`{"c":"pc","n":i}`, "switching" header state), then go to Home.

## Left to the builder

- Exact pixel positions, fonts and the wording of the empty / unreachable states (English and Italian).
- Sparkline length (Home uses 40 points) and the network autoscale window.
- Whether the `all` message carries numbers rounded to integers (it should stay short).

## Docs that change with it

- README: Pages list (a page with all computers), "Several computers", Privacy (now `/api/state` every 2 s and
  `/api/quotas` every 30 s for each paired computer, instead of `/api/wake/macs` every 30 s), protocol (`all`).
- PhoneBox add-on row in PR ersinkoc/phonebox#1643 mentions `/api/wake/macs` every 30 s: update it to match.
