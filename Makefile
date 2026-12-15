# Freefall: one-word entry points. Everything stays inside this folder (.venv, app/build).
PY := .venv/bin/python
CLI := $(PY) -m freefall.cli

.PHONY: app app-debug brain-only open brain doctor demo test test-python test-swift clean help linux-install

help:
	@echo "make app         Python brain + Freefall.app in one go (scripts/install.sh)"
	@echo "make app-debug   same, with a faster debug build of the app"
	@echo "make open        open app/build/Freefall.app"
	@echo "make doctor      check permissions, keys and models, with fixes in plain words"
	@echo "make demo        safe dry run in the terminal with the scripted demo model (no key)"
	@echo "make brain       run the brain on ws://127.0.0.1:8765 (the app starts one by itself)"
	@echo "make test        Python tests and Swift tests"
	@echo "make clean       remove .venv and build output"
	@echo "make linux-install  Linux (Omarchy): freefall on PATH and the bar plugin, both as symlinks"

app:
	scripts/install.sh

app-debug:
	scripts/install.sh --debug

brain-only:
	scripts/install.sh --brain

open:
	open app/build/Freefall.app

$(PY):
	scripts/install.sh --brain

brain: $(PY)
	$(CLI) serve

doctor: $(PY)
	$(CLI) doctor

demo: $(PY)
	$(CLI) run --provider fake:demo --decider local --text "show me a dry run"

test: test-python test-swift

test-python: $(PY)
	$(PY) -m pip install --quiet --disable-pip-version-check -e '.[dev]' 2>/dev/null || uv pip install --quiet --python $(PY) -e '.[dev]'
	$(PY) -m pytest -p no:cacheprovider

test-swift:
	app/scripts/test.sh

clean:
	rm -rf .venv app/build app/.build

# Linux (Omarchy): link the CLI into ~/.local/bin and the bar plugin into the shell's plugin folder.
linux-install: $(PY)
	mkdir -p $(HOME)/.local/bin $(HOME)/.config/omarchy/plugins
	ln -sfn $(CURDIR)/.venv/bin/freefall $(HOME)/.local/bin/freefall
	ln -sfn $(CURDIR)/linux/omarchy/freefall.bar $(HOME)/.config/omarchy/plugins/freefall.bar
	ln -sfn $(CURDIR)/linux/omarchy/freefall.companion $(HOME)/.config/omarchy/plugins/freefall.companion
	@echo "Put it on the bar:  omarchy plugin enable freefall.bar && omarchy bar put freefall.bar --section right"
	@echo "Companion overlay:  omarchy plugin enable freefall.companion"
	@echo "Hotkeys + autostart: see linux/omarchy/freefall.lua"
