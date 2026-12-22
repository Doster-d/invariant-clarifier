.DEFAULT_GOAL := help
ifeq ($(OS),Windows_NT)
# Select Git Bash explicitly: Windows also provides a WSL command named bash.
BASH ?= "$(subst \,/,$(shell git --exec-path))/../../../bin/bash.exe"
else
BASH ?= bash
endif

TASKS := help setup install hooks extensions lint format typecheck test check-local check spec-check spec-completeness \
         docs-api docs-nav docs-nav-check docs-diagrams docs-diagrams-check \
         presentation ppp epp srs plan sync-gitlab docs-check zotero-sync editor-document doctor
.PHONY: $(TASKS)

$(TASKS):
	$(BASH) scripts/project.sh $@
