# Every computer on the phone panel — design

**Why.** The CYD's page with every computer (1.3.0) shows CPU, GPU, RAM and network of each paired computer at a
glance. The user wants the same view on the Android panel (Honor 7) of the PC it is plugged into (asus).

**Approach (approved).** PhoneBox's Android app cannot be changed, and a Custom HTML widget cannot reach other
computers. But the bridge already reads every computer every 2 s. So:

- the bridge pushes those values to the local agent's push API (`POST 127.0.0.1:8765/api/push/cyd-computers`,
  every 2 s, `ttl` 20 s so they disappear if the bridge stops);
- a Custom HTML widget (one page, full size) draws one card per computer from that pushed value.

Alternatives dropped: a page per remote computer on the remote's own agent (needs the remote's webhook key and only
shows one computer); an external web page by URL (needs a server and the phone reaching it).

**Behaviour.**
- Pushed with 2+ computers, also while the display is unplugged: then the bridge also polls the computer on screen,
  which otherwise only the display's main loop reads.
- Payload `{"v":1,"pcs":[{"name","via","ok":1|0|2,"active":bool,"c","g","r","n","cl"}]}` (same values as the
  display's `all` message; `n` = download B/s).
- Widget: cards like the CYD's (dot, name, link + Claude %, CPU/GPU/RAM/network with bars, sparklines with up to 4
  computers); 2 side by side, 3–4 in 2×2, 5–6 in 3×2; the computer on the display has a teal border; unreachable =
  red dot + "not reachable". No data for 20 s: "Start the PhoneBox CYD bridge". Italian/English from the phone's
  language. No tap action: a widget cannot switch the phone to another computer.
- `--no-panel` turns the push off. New command `add-page` adds (or updates) the page "Computers" in the local
  PhoneBox settings through `GET`/`PUT /api/settings`, swipe on.

**Limits (told to the user).** Only on the panel of the PC running the bridge, and only while the phone shows that
PC. The agent saves pushed values to disk (debounced 2 s).

**Non-goals.** Changing the PhoneBox app or agent; pushing to other computers.
