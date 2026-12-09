# Atajos del proyecto. Requiere: python3, terraform, aws cli configurado.
TF      := terraform -chdir=infra
PY      ?= python3
START   ?=
END     ?=

.PHONY: help install lint test fmt tf-init tf-plan deploy backfill run-pipeline status destroy

help:
	@grep -E '^[a-z-]+:' Makefile | cut -d: -f1

install:
	$(PY) -m pip install -r requirements-dev.txt

lint:
	ruff check src tests

test:
	$(PY) -m pytest -q

fmt:
	$(TF) fmt -recursive

tf-init:
	$(TF) init

tf-plan:
	$(TF) plan -out=tfplan

deploy:
	$(TF) apply tfplan

# Carga histórica: descarga a Bronze desde tu máquina y luego procesa Silver/Gold.
# Uso: make backfill START=2023-01-01 END=2024-12-31
backfill:
	@test -n "$(START)" -a -n "$(END)" || (echo "Uso: make backfill START=YYYY-MM-DD END=YYYY-MM-DD" && exit 1)
	$(PY) src/ingestion/xm_ingest.py --start $(START) --end $(END) --sink s3://$$($(TF) output -raw lake_bucket)
	aws stepfunctions start-execution \
	  --state-machine-arn $$($(TF) output -raw state_machine_arn) \
	  --input '{"skip_ingest": true, "start_date": "$(START)", "end_date": "$(END)"}'

# Ejecución manual equivalente a la diaria (últimos LOOKBACK días).
run-pipeline:
	aws stepfunctions start-execution \
	  --state-machine-arn $$($(TF) output -raw state_machine_arn) \
	  --input '{}'

status:
	aws stepfunctions list-executions --max-results 5 \
	  --state-machine-arn $$($(TF) output -raw state_machine_arn) \
	  --query 'executions[].{inicio:startDate,estado:status}' --output table

destroy:
	$(TF) destroy
