# Claude Strip

![Claude Strip showing four sessions: working, waiting on you, nearly full context, and low context](preview.png)

A thin status strip at the top of every terminal window running Claude Code, so
you can tell your agents apart when several run side by side:

```
● native-cards · fixing OTA asset paths · 3 tools running
```

The dot is accent-colored while the agent works, muted when idle, and urgent
red when it is waiting on a permission prompt. On the right, the strip shows
the tool count and a bar for how full the context window is (it turns red
above 85%). While the agent is waiting on you, the bar gives way to a red
"waiting for you" and the divider line turns red too.

It has two halves that talk through a small state file per session:

| Part | Where | Job |
| --- | --- | --- |
| `claude-mod/` | Claude Code mod (`session-strip`) | Publishes project, task and running-tool count for each session |
| `omarchy-plugin/` | Omarchy shell plugin (`taylorburke.claude-strip`) | Draws a strip over each matching terminal window |

The strip is terminal-agnostic: each session is matched to its Hyprland window
by walking the process tree, so foot, Alacritty, kitty and ghostty all work.
It is a header in the theme's background color with a 2px divider line below
it, drawn over the top of the window. With a terminal's usual small padding it
covers the first one or two terminal rows; give Claude windows real top padding
(see [Top padding](#top-padding)) and it sits in empty space instead. Its text is the same size as the terminal's own text (read from the
terminal's config: foot, Alacritty, kitty and ghostty are supported). Hovering the
strip shows the full title in a tooltip, but only when a narrow window elides it.

**Optional: a map icon.** If [roundhouse](https://github.com/TaylorBurke/roundhouse) is installed
(its `roundhouse` command is on your PATH), each strip gets a small hub-and-spokes icon at the
far right. Click it to show or hide a window with a live map of that session; it is lit while
the window is open. The window's header repeats the strip's text, so the two are easy to pair,
and a `/clear` carries the window over to the new conversation. Without roundhouse the icon
is not shown and nothing else changes.

A new session shows no strip until you send its first prompt, so Claude Code's
startup banner stays fully visible.

**Drag the strip to move its window.** A floating window follows the cursor. A
tiled window lifts out of the layout while you hold it and is re-tiled where you
drop it, on the side of the window under the cursor, like Hyprland's own drag.

## Install

Requires Omarchy (Hyprland + Quickshell shell), Python 3, and Claude Code.

```sh
omarchy plugin add https://github.com/TaylorBurke/claude-strip --enable
```

The strip is driven by the `session-strip` Claude Code mod. If the mod is not
installed, the plugin shows a notification offering to install it (at most once a
week); nothing is installed unless you click it. To install it yourself instead,
type this at a Claude Code prompt:

```
/plugin install session-strip --marketplace TaylorBurke/claude-strip
```

Open Claude Code sessions need `/reload-plugins` (or a restart) to pick the mod up.

## Uninstall

```sh
omarchy plugin remove taylorburke.claude-strip
claude plugin uninstall session-strip
rm -rf "$XDG_RUNTIME_DIR/claude-strip"    # optional: leftover state files
```

Neither half edits your shell, Hyprland or terminal configuration. The plugin
only adds itself to the plugin list in `shell.json` when you enable it.

## Configuration

Mod options (Claude Code config menu):

- **Summarize the task with Haiku** (default **off**). Off, the title is your first prompt,
  truncated, and the mod makes no model call. Turn it on in the config menu to send session text
  to Anthropic's Haiku model, through your session's own Claude Code client (the same account and
  API your session already uses), for a better title. Each call sends:
  - the project name (the last part of the session's root path),
  - the strip's current title (at most 240 characters; before the first Haiku title, that is
    your first prompt),
  - your last four prompts, each cut to 300 characters,
  - the minutes since your last prompt,
  - Claude's last four messages, each cut to 300 characters, and the tools it used, with the
    one-line description it gave each (cut to 80 characters). If the transcript cannot be read,
    Claude's last reply instead, cut to 300 characters.

  With it on, one call is made per prompt you send, as soon as Claude has begun to answer (a tool
  call finishes or the turn ends), so it can see what the answer is about. If the task then runs
  long (more than 3 minutes since your prompt), the title is rewritten every 2 minutes as the work
  changes gears. It is checked only when a tool call or a turn finishes, so an idle session is
  left alone. The title leads with what Claude is doing now and, when that is a part of something
  bigger, ends with the bigger task in brackets, e.g. `disabling failing tests until code changes
  land (updating testing policy for native-cards)`. One call costs about $0.001. Before mod 0.4.0
  this option was on by default; an install that never changed it is now off.
- **A long task starts after N minutes** (default 3) and **Re-summarize a long task every N
  minutes** (default 2). Used only with Haiku titles on.

The strip's text size is taken from each window's terminal config, so it always
matches the session text. Its height follows Omarchy's system font setting
(`Style.fontScale`); `dividerHeight`, `padding` and `borderSize` sit at the top
of `omarchy-plugin/Service.qml`. Long titles are elided on the right in narrow
windows.

### Top padding

The strip is 31px tall at Omarchy's default font size and starts 2px inside the
window, so a terminal needs about 44px of top padding for the strip to cover
nothing. The plugin never edits terminal configuration, so this is yours to set.

For foot (1.28+, which takes per-side padding), this wrapper pads only the
windows Omarchy's agent launcher opens (`--app-id=org.omarchy.agent`) and leaves
every other terminal alone. Save it as `~/.local/bin/foot-agent-pad` and make it
executable:

```sh
#!/bin/bash
for arg in "$@"; do
  if [[ $arg == --app-id=org.omarchy.agent ]]; then
    exec /usr/bin/foot -o "main.pad=14x${CLAUDE_STRIP_TOP_PAD:-44}x14x14" "$@"
  fi
done
exec /usr/bin/foot "$@"
```

Then point the first `Exec=` line of `~/.local/share/applications/foot.desktop`
at it (full path), keeping the rest of the entry as it is. New agent windows
pick it up; open ones keep their old padding. Claude started by hand in a plain
terminal is not padded. To pad every foot window instead, set
`pad=14x44x14x14` in `foot.ini`.

## How it works

The mod writes `$XDG_RUNTIME_DIR/claude-strip/<claude-pid>.json` on prompt,
tool, permission and turn events. The file holds the working directory and the task
text, so it is written only there, in a directory private to you. If
`XDG_RUNTIME_DIR` is not set, nothing is written and the session has no strip; there
is no fallback to `/tmp`. Older versions did fall back (the session-strip mod
before 0.3.1, shipped with this plugin before 0.4.1): if you ever ran one without
`XDG_RUNTIME_DIR`, remove what it left with `rm -r /tmp/claude-strip`. The file includes the session's id (`sessionId`), which
is how roundhouse recognises the session; a `/clear` changes it, so it is read again on
every write. `scan.py` joins those files with
`hyprctl clients`, places each session relative to its monitor, and deletes
files whose process has died. `Service.qml` re-runs it on every Hyprland event
and once a second, and draws one layer-shell strip per session.

## Dependencies and privileges

Plugins run unsandboxed with your user permissions, so for transparency:

- **Runs:** `python3 -I omarchy-plugin/scan.py` once a second and on Hyprland
  events, which in turn runs `hyprctl clients -j` and `hyprctl monitors -j`.
  A long-lived `geometry.py` reads Hyprland's event and command sockets
  (read-only) and reports window positions, so strips follow resizes frame by
  frame. While you drag a strip, `follow.py` talks to Hyprland's socket to float, move
  and re-tile that one window. At load, `mod_setup.py check` runs
  `claude plugin list` and, only if the mod is missing, sends a notification; on
  your click it runs `claude plugin marketplace add <this repository's root, the parent of omarchy-plugin/>`
  and `claude plugin install session-strip@claude-strip`.
- **Optional, only if `roundhouse` is on your PATH:** clicking a strip's map icon runs
  `roundhouse toggle <session id>`, and when a session's id changes (a `/clear`) the strip runs
  `roundhouse rebind <old id> <new id>`. Nothing else is run. The id comes from the state
  file and must be 8-64 letters, digits, `-` or `_` to reach a command line at all, and the
  command is started with an argument list, never through a shell.
- **Reads:** `/proc/<pid>/stat` (to walk parent processes), the state files
  in `$XDG_RUNTIME_DIR/claude-strip/`, and, if roundhouse is installed,
  `$XDG_RUNTIME_DIR/lot-map/windows.json` (which sessions have a map open, to light the icon; `$LOT_MAP_DIR/windows.json` instead if that variable is set). The all-sessions map is a separate window and does not light any strip's icon.
- **Writes/deletes:** only state files in that directory, and only stale ones
  (dead process or ended session). The mod writes them; the plugin deletes them.
  A drag leaves a short-lived `drag-*.pending` marker there so a window is
  re-tiled if the drag is interrupted, and the install prompt touches
  `$XDG_STATE_HOME/claude-strip/mod-prompted` to ask at most weekly.
- **Network:** none from the plugin. The mod's Haiku call, off unless you turn it on, goes through
  Claude Code's own client, like any other turn.
- **No root, no installers, no second Quickshell process.**
- **Removal:** disable or remove the plugin and the strips disappear at once;
  `rm -r $XDG_RUNTIME_DIR/claude-strip` clears leftover state (it is also wiped
  on logout).

## Known limits

- **Waiting state clears late.** Claude Code has no event for the moment you
  approve a permission prompt, so the red "waiting for you" state clears when
  the approved tool finishes.
- **The strip takes the mouse.** It is not click-through (hover and drag need
  input); it only covers terminal rows you could not see anyway.
- **Hidden under floating windows.** The strip is a layer-shell surface, so it
  would draw over a floating window. Instead it hides while a floating window
  covers it and fades back in over 1.4 seconds once it is clear.
- **Hyprland only.** Window lookup uses `hyprctl`.
- **Window-per-session.** Tabs and multiplexers (tmux panes) share one window,
  so only one session per window is shown.

## Development

```sh
claude plugin test claude-mod                       # mod tests
(cd omarchy-plugin && python3 -m unittest -q test_scan test_follow test_mod_setup test_map)   # test_map needs qt6-declarative
claude plugin validate .                            # mod + marketplace
omarchy plugin validate .                           # Omarchy manifest
```

## License

MIT
