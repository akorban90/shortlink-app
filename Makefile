.PHONY: up down smoke test lint scan

up:     ## Build and start the local stack (http://localhost:8080)
	docker compose up --build --detach --wait

down:   ## Stop the stack and delete its data
	docker compose down --volumes

smoke:  ## End-to-end smoke test against the running stack
	./scripts/smoke-test.sh

test:   ## Unit tests for each Python service
	cd services/api && python -m pytest -q
	cd services/worker && python -m pytest -q

lint:   ## Same linters as CI
	ruff check . && ruff format --check .
	for f in services/*/Dockerfile; do docker run --rm -i hadolint/hadolint:v2.16.1 < $$f; done
	docker run --rm -v "$$PWD:/mnt" koalaman/shellcheck:stable scripts/*.sh
	docker run --rm -v "$$PWD:/repo" -w /repo rhysd/actionlint:1.7.12

scan:   ## Trivy-scan the locally built images (same gate as CI)
	for s in api worker frontend; do \
	  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock aquasec/trivy:latest \
	    image --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 shortlink-$$s || exit 1; \
	done
