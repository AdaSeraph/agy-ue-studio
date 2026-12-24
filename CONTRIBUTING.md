# Contributing to AGY UE Studio

Thanks for contributing!

## Development Workflow

1. Fork and clone the repository.
2. Make changes to agents, skills, rules, hooks, CLI, MCP server, or scripts.
3. If you added or renamed skills, regenerate catalogs:
   ```bash
   npm run catalogs
   ```
4. Verify everything passes locally:
   ```bash
   npm run doctor
   npm test
   ```
5. Ensure no binary UE packages (`.uasset`, `.umap`, `Binaries/`, `Intermediate/`, `Saved/`), `node_modules/`, or secrets are staged.
6. Open a pull request against `main` — CI runs on both Ubuntu and Windows.

## Shipping a Release

Maintainers can use the automated ship pipeline:

```bash
npm run ship -- --bump patch --dry-run
npm run ship -- --bump patch
```

Or push a commit containing `[release]` to trigger `.github/workflows/auto-package.yml`.
