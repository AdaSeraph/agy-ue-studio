# Security Policy

## Reporting a Vulnerability

Please report security issues privately via GitHub Security Advisories at `https://github.com/AdaSeraph/agy-ue-studio/security/advisories/new`. Do not open public issues with exploit details or credentials.

## Built-in Security Guardrails

- `hooks/lib/guards.mjs` blocks direct edits to binary `.uasset`/`.umap` packages, mutations to `~/.gemini/config/config.json`, accidental hardcoded API keys/tokens/private keys, broad `UnrealEditor` kills, and unguarded AnimLoco port/build mutations.
- `scripts/hot-update.mjs` and `scripts/install.{ps1,sh}` verify archive SHA-256 digests before applying updates, run `doctor --strict`, and roll back automatically on validation failure.
- No secrets, `.env` files, or machine-specific credentials are committed or bundled into release archives.
