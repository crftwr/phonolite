# Phonolite Makefile (macOS / Linux)

.PHONY: help venv clean-venv check-venv install-puikit engine run run-null test test-engine test-ui wav clean \
	android android-apk android-aab android-emulator android-run clean-android

# Python interpreter selection
# All Python is run through the project virtual environment (.venv). There is no
# fallback to a system python3 - run 'make venv' first to create the environment.
# An absolute path is used so targets that change directories still resolve the
# same interpreter.
PYTHON := $(abspath .venv/bin/python)
PIP := $(PYTHON) -m pip

UNAME_S := $(shell uname -s 2>/dev/null)
ifeq ($(UNAME_S),Darwin)
ENGINE_LIB := engine/libphono.dylib
else
ENGINE_LIB := engine/libphono.so
endif

# --- PuiKit source: PyPI by default, local editable checkout on opt-in ---------
# PuiKit is released on PyPI, so `make venv` installs it from there by default.
# To develop against a local PuiKit checkout, set PUIKIT_DIR to its path — PuiKit
# is then installed *editable* from there (live edits, no reinstall). Declare it
# once, persistently, without editing this file, in either way:
#   * Makefile.local (gitignored):   PUIKIT_DIR = ../puikit
#   * or your environment:           export PUIKIT_DIR=../puikit
# On demand, `make install-puikit` (re)installs PuiKit into an existing .venv
# from whichever source PUIKIT_DIR selects right now.
-include Makefile.local
PUIKIT_DIR ?=

# Options passed to the app, e.g. `make run ARGS="--period 64 --fps 60"`.
SONG ?=
ARGS ?=

help:
	@echo "Phonolite - a two-screen tracker for the Retroid Pocket Duo, on PuiKit"
	@echo ""
	@echo "Using Python: $(PYTHON)"
	@echo "(run 'make venv' first if .venv does not exist)"
	@echo ""
	@echo "Available commands:"
	@echo "  venv           - Create .venv on the latest python3 in PATH (free-threaded when there is one; FREE_THREADED=0 for the regular build), with PuiKit"
	@echo "  clean-venv     - Remove the .venv directory"
	@echo "  install-puikit - (Re)install PuiKit: editable if PUIKIT_DIR set, else from PyPI"
	@echo "  engine         - Build the audio engine ($(ENGINE_LIB))"
	@echo "  run            - Run the tracker (two windows, real audio); SONG=file.json, ARGS=..."
	@echo "  run-null       - The same with a silent real-time audio clock (no sound)"
	@echo "  test           - Run the engine and UI tests"
	@echo "  wav            - Render the demo song to demo.wav (offline, no device)"
	@echo "  android        - Build the Android APK (android_app/README.md)"
	@echo "  android-apk    - Build the signed APK a release attaches"
	@echo "  android-aab    - The same build as the bundle Google Play takes"
	@echo "  android-emulator - Boot the two-screen emulator"
	@echo "  android-run    - Install the APK on it (or a device) and start it; SONG=file.json picks a sample song"
	@echo "  clean-android  - Remove the Android build output"
	@echo "  clean          - Remove the engine build, demo.wav and caches (keeps .venv)"

# Latest python3 in PATH, preferring a free-threaded build of the same version
# (the engine never calls Python from the audio thread, so either works).
# FREE_THREADED=0 picks the regular build. Between two of the same kind, a
# framework build (python.org) wins.
FREE_THREADED ?= 1

venv:
	@if [ -d .venv ]; then \
		echo ".venv already exists. Run 'make clean-venv' first to recreate it."; \
		exit 1; \
	fi
	@echo "Searching for the latest python3 in PATH..."
	@best=""; best_key=0; \
	for dir in $$(echo "$$PATH" | tr ':' '\n'); do \
		for py in "$$dir"/python3.[0-9] "$$dir"/python3.[0-9][0-9] "$$dir"/python3.[0-9]t "$$dir"/python3.[0-9][0-9]t; do \
			[ -x "$$py" ] || continue; \
			key=$$("$$py" -c 'import sys, sysconfig; ft = bool(sysconfig.get_config_var("Py_GIL_DISABLED")); print(((sys.version_info[0]*100 + sys.version_info[1]) * 2 + (ft if "$(FREE_THREADED)" != "0" else 1 - ft)) * 2 + bool(sysconfig.get_config_var("PYTHONFRAMEWORK")))' 2>/dev/null) || continue; \
			if [ -n "$$key" ] && [ "$$key" -gt "$$best_key" ]; then \
				best_key=$$key; best="$$py"; \
			fi; \
		done; \
	done; \
	if [ -z "$$best" ]; then \
		if command -v python3 >/dev/null 2>&1; then \
			best=$$(command -v python3); \
			echo "No versioned python3.x found; falling back to python3"; \
		else \
			echo "Error: no python3 interpreter found in PATH"; \
			exit 1; \
		fi; \
	fi; \
	echo "Using $$best ($$($$best --version 2>&1)) to create .venv..."; \
	"$$best" -m venv .venv
	@echo "Upgrading pip..."
	@$(PIP) install --quiet --upgrade pip
	@$(MAKE) install-puikit
	@echo "Installing phonolite (editable)..."
	@$(PIP) install --quiet --no-deps -e .
	@$(MAKE) engine
	@echo ""
	@echo ".venv created successfully with $$($(PYTHON) --version 2>&1)"
	@echo "Run 'make run' to launch the tracker."

install-puikit: check-venv
	@info=$$($(PIP) show puikit 2>/dev/null); \
	editloc=$$(echo "$$info" | sed -n 's/^Editable project location: //p'); \
	if [ -n "$(PUIKIT_DIR)" ]; then \
		if [ ! -d "$(PUIKIT_DIR)" ]; then \
			echo "Error: PuiKit not found at '$(PUIKIT_DIR)'. Set PUIKIT_DIR to your checkout."; \
			exit 1; \
		fi; \
		want=$$(cd "$(PUIKIT_DIR)" && pwd -P); \
		have=""; \
		[ -n "$$editloc" ] && [ -d "$$editloc" ] && have=$$(cd "$$editloc" && pwd -P); \
		if [ -n "$$have" ] && [ "$$have" = "$$want" ]; then \
			echo "PuiKit already editable from $$want; skipping."; \
		else \
			echo "Installing PuiKit (editable) from $(PUIKIT_DIR)..."; \
			$(PIP) install -e "$(PUIKIT_DIR)"; \
		fi; \
	else \
		if [ -n "$$info" ] && [ -z "$$editloc" ]; then \
			echo "PuiKit already installed from PyPI; skipping."; \
		else \
			echo "Installing PuiKit from PyPI..."; \
			$(PIP) install --force-reinstall "$$(sed -n 's/.*"\(puikit[^"]*\)".*/\1/p' pyproject.toml)"; \
		fi; \
	fi

clean-venv:
	@echo "Removing .venv..."
	@rm -rf .venv

check-venv:
	@if [ ! -x .venv/bin/python ]; then \
		echo "Error: .venv not found. Run 'make venv' to create it first."; \
		exit 1; \
	fi

# The engine is a plain C library, built by phonolite/engine.py (the same
# command the app runs when the library is missing or older than its source).
engine: $(ENGINE_LIB)

$(ENGINE_LIB): engine/phono_engine.c engine/phono_engine.h engine/miniaudio.h | check-venv
	@echo "Building the audio engine..."
	@$(PYTHON) -m phonolite.engine

run: check-venv $(ENGINE_LIB)
	@echo "Running Phonolite..."
	@$(PYTHON) -m phonolite $(SONG) $(ARGS)

run-null: check-venv $(ENGINE_LIB)
	@echo "Running Phonolite (null audio)..."
	@$(PYTHON) -m phonolite --null-audio $(SONG) $(ARGS)

test: test-engine test-ui

test-engine: check-venv $(ENGINE_LIB)
	@$(PYTHON) tests/test_engine.py demo.wav

test-ui: check-venv $(ENGINE_LIB)
	@$(PYTHON) tests/test_ui.py

wav: check-venv $(ENGINE_LIB)
	@$(PYTHON) -c "from pathlib import Path; import sys; sys.path.insert(0, 'tests'); \
		from test_engine import write_demo_wav; write_demo_wav(Path('demo.wav'))"

# Android (android_app/README.md): needs android_app/install_toolchain.sh once,
# and make_avd.sh for the emulator.
android: check-venv
	@bash android_app/build.sh

# The signed APK of a GitHub Release, with PuiKit from PyPI.
android-apk: check-venv
	@bash android_app/release_apk.sh

android-aab: check-venv
	@bash android_app/release_apk.sh aab

android-emulator:
	@bash android_app/run_emulator.sh

android-run:
	@bash android_app/run_app.sh $(SONG)

clean-android:
	@rm -rf android_app/build android_app/.gradle android_app/.kotlin

clean:
	@echo "Removing build artifacts..."
	@rm -f engine/libphono.so engine/libphono.dylib demo.wav
	@find . -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
	@rm -rf *.egg-info build
