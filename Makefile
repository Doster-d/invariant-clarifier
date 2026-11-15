.DEFAULT_GOAL := help
ifeq ($(OS),Windows_NT)
# Select Git Bash explicitly: Windows also provides a WSL command named bash.
BASH ?= "$(subst \,/,$(shell git --exec-path))/../../../bin/bash.exe"
else
BASH ?= bash
endif

.PHONY: help install hooks lint format typecheck test check-local check audit doctor

help install hooks lint format typecheck test check-local check audit doctor:
	$(BASH) scripts/project.sh $@
