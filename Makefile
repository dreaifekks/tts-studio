SHELL := /usr/bin/env bash
PYTHON ?= python3
NPM ?= npm

.PHONY: check check-privacy check-test-health check-attribution check-shells check-api-sync \
	gen-api test-core test-web build-web mac-project test-mac

check: check-privacy check-test-health check-shells check-api-sync test-core test-web build-web

check-privacy:
	bash scripts/check-privacy.sh

check-test-health:
	bash scripts/check-test-health.sh

check-attribution:
	$(PYTHON) scripts/check-attribution.py "$${BASE:-origin/master}" "$${TIP:-HEAD}"

check-shells:
	@set -euo pipefail; \
	for s in scripts/*.sh docker/entrypoint.sh core/scripts/*.sh core/scripts/device/*.sh core/scripts/macos/*.sh mac/script/*.sh; do \
		bash -n "$$s"; \
	done; \
	echo "check-shells: OK"

check-api-sync:
	PYTHON="$(PYTHON)" bash scripts/check-api-sync.sh

gen-api:
	PYTHON="$(PYTHON)" bash scripts/gen-api.sh

test-core:
	cd core && PYTHONDONTWRITEBYTECODE=1 $(PYTHON) -m pytest -p no:cacheprovider -o tmp_path_retention_policy=none tests/unit tests/colab_sim

test-web:
	$(NPM) --prefix web run typecheck
	$(NPM) --prefix web run lint
	$(NPM) --prefix web test
	@set -euo pipefail; \
	for f in web/e2e/*.mjs web/e2e/live/*.mjs web/e2e/support/*.mjs; do \
		[ -f "$$f" ] && node --check "$$f"; \
	done

build-web:
	$(NPM) --prefix web run build

mac-project:
	ruby mac/script/generate_project.rb

test-mac:
	xcodebuild -project mac/TTSStudio.xcodeproj -scheme TTSStudio -configuration Debug \
		-derivedDataPath "$${DERIVED_DATA_PATH:-$$HOME/Library/Caches/TTSStudio/Tests.noindex}" \
		-destination "platform=macOS" test
