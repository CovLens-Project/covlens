SHELL := /bin/bash
BACKEND := backend
# --extra dev: a bare `uv run` syncs without the dev extra and drops pytest, ruff and mypy (I-24).
UV := uv run --extra dev

.PHONY: help install lint test golden contracts contracts-check up down migrate seed seed-demo snapshot-export snapshot-restore eval fmt

help:           ## 명령 목록
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | sed 's/:.*##/ -/'

install:        ## 의존성 설치 (agent: uv, web: pnpm)
	cd $(BACKEND) && uv sync --extra dev
	pnpm install

fmt:            ## 코드 정리 (ruff format, prettier)
	cd $(BACKEND) && $(UV) ruff format . && $(UV) ruff check --fix .
	pnpm -r --if-present format

lint:           ## 린트 + 타입 검사
	cd $(BACKEND) && $(UV) ruff check . && $(UV) ruff format --check . && $(UV) mypy src
	pnpm -r --if-present lint
	pnpm -r --if-present typecheck

test:           ## 전체 테스트 (가짜 LLM, 가짜 임베더)
	cd $(BACKEND) && $(UV) pytest
	pnpm -r --if-present test

golden:         ## CASE-1~3 골든 테스트만
	cd $(BACKEND) && $(UV) pytest tests/golden -q

contracts:      ## OpenAPI 계약과 TS 타입 다시 생성
	cd $(BACKEND) && $(UV) python -m covlens.api.export_openapi ../packages/contracts/openapi.json
	pnpm --filter @covlens/contracts generate

contracts-check: ## 커밋된 계약이 코드와 같은지 확인
	cd $(BACKEND) && $(UV) python -m covlens.api.export_openapi /tmp/openapi.check.json
	diff -u packages/contracts/openapi.json /tmp/openapi.check.json

up:             ## 로컬 postgres, minio, api, worker 실행
	docker compose up -d --build

down:           ## 로컬 compose 종료
	docker compose down

migrate:        ## 마이그레이션 적용 (A-01 이후)
	cd $(BACKEND) && $(UV) alembic upgrade head

seed:           ## 시드 사용자·사업 (A-04 이후)
	cd $(BACKEND) && $(UV) python -m covlens.db.seed

seed-demo:      ## 시연 자료 올리기: make seed-demo SOURCES_DIR=/path/to/dataset/demo (I-01 이후)
	cd $(BACKEND) && $(UV) python -m covlens.db.seed_demo $(SOURCES_DIR)

snapshot-export: ## 지금 DB와 저장 파일을 zip 하나로: make snapshot-export OUT=/path/snapshot.zip
	scripts/demo-snapshot.sh export $(OUT)

snapshot-restore: ## zip으로 DB를 통째로 바꾸기: make snapshot-restore SNAPSHOT=/path/snapshot.zip
	scripts/demo-snapshot.sh restore $(SNAPSHOT)

eval:           ## 검색·추출 평가 (실제 API 키 필요, 비용 발생, 수동 실행)
	cd $(BACKEND) && $(UV) python -m eval.run --layer $(or $(LAYER),all)
