# herdr-display-panes

A [Herdr](https://herdr.dev) plugin that works like tmux `prefix + q` (`display-panes`): it numbers the panes of the current tab, and pressing a number moves focus to that pane.

Herdr plugins cannot draw on top of panes, so the plugin opens a full-screen popup and draws a scaled copy of the current tab's layout. Each box shows a dimmed preview of the pane's screen with a big number in the middle.

- Numbers go top to bottom, then left to right: `1`–`9`, `0`, then `a`–`z` (without `q`).
- The focused pane is red, the others are blue.
- `Esc`, `q`, or `Ctrl+C` closes the popup without moving focus.

## Requirements

- Herdr 0.9.5 or newer
- macOS or Linux
- `python3` 3.9 or newer (standard library only)

## Install

```bash
herdr plugin install iai6203/herdr-display-panes
```

The plugin has no default key. Bind one in Herdr's `config.toml`. Herdr uses `prefix+q` for detach by default, so to get the tmux keys, move detach to `prefix+d` (tmux's detach key) and give `prefix+q` to this plugin:

```toml
[keys]
detach = "prefix+d"

[[keys.command]]
key = "prefix+q"
type = "plugin_action"
command = "display-panes.show"
description = "display panes"
```

Then run `herdr server reload-config` or press `prefix+shift+r`.

To update or remove it:

```bash
herdr plugin update display-panes
herdr plugin uninstall display-panes
```

## Limitations

- Focus moves through the `pane.focus` socket method. It is in Herdr's API schema but not yet in the documentation or the CLI, so a future Herdr release could change it.
- The popup cannot open while another Herdr modal, such as Settings or copy mode, is open.
- Only the current tab's panes are shown. Up to 35 panes get a number.

## Development

```bash
git clone https://github.com/iai6203/herdr-display-panes
cd herdr-display-panes
herdr plugin link "$PWD"                   # use the working tree; no reinstall needed after edits

python3 -m unittest discover -s tests      # layout and drawing tests, no Herdr server needed
python3 display_panes.py --dump 120x40     # inside Herdr: print the screen without reading keys
herdr plugin action invoke display-panes.show
herdr plugin log list --plugin display-panes
```

Herdr refuses to install over a linked plugin with the same id. Run `herdr plugin unlink display-panes` before installing from GitHub.

## License

[MIT](LICENSE)
