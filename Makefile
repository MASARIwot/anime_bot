.PHONY: help up down logs rebuild restart pull deploy ps config

SERVICE ?= hana

help:
	@echo "Available targets:"
	@echo "  make up       - start containers in background"
	@echo "  make down     - stop and remove containers"
	@echo "  make logs     - follow service logs (SERVICE=hana by default)"
	@echo "  make rebuild  - rebuild image and recreate containers"
	@echo "  make restart  - restart running containers"
	@echo "  make pull     - pull images from registry"
	@echo "  make deploy   - pull and restart in background"
	@echo "  make ps       - show compose status"
	@echo "  make config   - print resolved compose config"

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
