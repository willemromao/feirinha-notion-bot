# Repository Guidelines

## Project Structure & Module Organization
- `src/` contains the Lambda application code.
- `src/lambda_handler.py` is the AWS Lambda entrypoint.
- `src/domain/` contains validated domain models.
- `src/services/` orchestrates the receipt-processing workflow.
- `src/telegram/`, `src/processing/`, `src/notion/`, and `src/storage/` hold integration modules (Telegram I/O, receipt parsing/OpenAI, Notion writes, DynamoDB deduplication).
- `scripts/` contains operational helpers (`webhook.py`, `validate-credentials.py`, `put-parameter-store-config.py`).
- `tests/` contains the automated test suite, organized to mirror `src/`.
- `infra/` defines the shared Terraform module and the DEV and PROD configurations.

## Build, Test, and Development Commands
- `python3.12 -m venv .venv && source .venv/bin/activate` creates a local environment.
- `pip install -r requirements.txt` installs the pinned runtime dependencies and local AWS authentication support.
- `scripts/package-lambda.sh` builds the Python 3.12/x86_64 Lambda ZIP from `src/requirements.txt`.
- See `infra/README.md` for Terraform initialization, infrastructure changes, and code deploys.
- `python scripts/validate-credentials.py dev` checks Telegram, OpenAI, and Notion credentials before deploy.
- `python scripts/webhook.py dev status` checks the DEV Telegram webhook.
- Use `aws logs tail` with the Lambda log group for the target environment.

## Coding Style & Naming Conventions
- Use Python 3.12 style with 4-space indentation.
- Follow existing naming: modules/functions in `snake_case`, classes in `PascalCase`, constants in `UPPER_SNAKE_CASE`.
- Keep functions focused and log key operational events with `logging`.
- Prefer type hints in public methods and data-shaping code (see `src/telegram/handler.py`).

## Testing Guidelines
- Run automated tests with `python3 -m unittest discover -s tests -p 'test*.py'`.
- Validate integration changes with:
  - an AWS DEV invocation with a test event
  - credential validation script
  - targeted webhook/manual flow checks
- For new parsing/business logic, add unit tests under `tests/` mirroring `src/` paths (example: `tests/processing/test_receipt_parser.py`).

## Commit & Pull Request Guidelines
- Use Conventional Commit prefixes seen in history: `feat:`, `fix:` (imperative, concise summary).
- Keep commits focused by concern (infrastructure, parser logic, integrations).
- PRs should include:
  - what changed and why
  - deployment/config impact (Terraform, env vars, secrets)
  - evidence of validation (DEV invocation output, logs, or webhook test result).

## Security & Configuration Tips
- Use the Terraform input examples under `infra/` as templates. Store credentials in the environment's AWS Systems Manager Parameter Store entry.
- Treat webhook tokens, API keys, and Notion IDs as sensitive.
- Store environment inputs in ignored local files and restrict access to the Terraform state.
