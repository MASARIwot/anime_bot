.PHONY: help up down logs rebuild restart pull deploy ps config build-image push-image publish release buildx-publish buildx-release test

SERVICE ?= yuko
IMAGE ?= oleksandrtretiak/anime-bot
TAG ?= latest
PLATFORMS ?= linux/amd64,linux/arm64

help:
	@echo "Available targets:"
	@echo "  make build-image - build docker image ($(IMAGE):$(TAG))"
	@echo "  make push-image  - push docker image ($(IMAGE):$(TAG))"
	@echo "  make publish     - build and push ($(IMAGE):$(TAG))"
	@echo "  make release VERSION=x.y.z - build/push version tag + latest"
	@echo "  make buildx-publish - buildx multi-arch push ($(PLATFORMS))"
	@echo "  make buildx-release VERSION=x.y.z - buildx multi-arch release"
	@echo "  make up       - start bot + Postgres (docker compose up -d)"
	@echo "  make down     - stop and remove containers"
	@echo "  make logs     - follow service logs (SERVICE=yuko by default)"
	@echo "  make rebuild  - rebuild image and recreate containers"
	@echo "  make restart  - restart running containers"
	@echo "  make pull     - pull images from registry"
	@echo "  make deploy   - pull and restart in background"
	@echo "  make ps       - show compose status"
	@echo "  make config   - print resolved compose config"
	@echo "  make test     - run the pytest suite"

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f $(SERVICE)

rebuild:
	docker compose up -d --build --force-recreate

restart:
	docker compose restart

pull:
	docker compose pull

deploy:
	docker compose pull
	docker compose up -d

ps:
	docker compose ps

config:
	docker compose config

test:
	.venv/bin/pytest

build-image:
	docker build -t $(IMAGE):$(TAG) .

push-image:
	docker push $(IMAGE):$(TAG)

publish: build-image push-image

release:
	@if [ -z "$(VERSION)" ]; then \
		echo "Usage: make release VERSION=x.y.z"; \
		exit 1; \
	fi
	docker build -t $(IMAGE):$(VERSION) -t $(IMAGE):latest .
	docker push $(IMAGE):$(VERSION)
	docker push $(IMAGE):latest

buildx-publish:
	docker buildx build --platform $(PLATFORMS) -t $(IMAGE):$(TAG) --push .

buildx-release:
	@if [ -z "$(VERSION)" ]; then \
		echo "Usage: make buildx-release VERSION=x.y.z"; \
		exit 1; \
	fi
	docker buildx build --platform $(PLATFORMS) -t $(IMAGE):$(VERSION) -t $(IMAGE):latest --push .
