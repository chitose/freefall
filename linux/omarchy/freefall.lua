-- Freefall hotkeys and autostart for Omarchy (Hyprland Lua config).
-- Load it from ~/.config/hypr/bindings.lua with:
--   dofile(os.getenv("HOME") .. "/Projects/freefall/linux/omarchy/freefall.lua")
-- (or copy the lines). Needs `freefall` on PATH: make linux-install.

-- Start the desktop daemon with the session. The model comes from ~/.config/freefall/config.toml
-- (see the README: openai-compatible or anthropic-compatible, any base URL), keys from
-- `freefall key set <vendor>` (login keyring) or the environment.
o.launch_on_start("freefall desktop")

-- Push to talk: hold to speak, let go to send (dry run; add --live to act for real).
o.bind_hold("SUPER + CTRL + G", "Freefall: talk", "freefall ctl ptt-start",
  "Freefall: send", "freefall ctl ptt-stop")

-- Stop whatever Freefall is doing (Esc twice works too).
o.bind("SUPER + CTRL + ESCAPE", "Freefall: stop", "freefall ctl stop")
