## Summary

<!-- Explain what changed and why. -->

## Type

- [ ] Bug fix
- [ ] New feature
- [ ] Refactor (no functional changes)
- [ ] Documentation
- [ ] CI / Infrastructure
- [ ] Tooling / Dependencies
- [ ] Other (explain in Summary)

## Scope

- [ ] Web app (dashboard, ticket, staff, styling)
- [ ] FastAPI (observations, tickets, predictions, notifications)
- [ ] SQLite schema or data handling
- [ ] Arduino firmware
- [ ] Serial bridge
- [ ] Docker / CI / configuration
- [ ] Documentation

## Verification

<!-- List commands and manual flows actually run. Mark non-applicable or skipped items and explain why. Do not claim remote CI or real-device validation from local checks. -->

- [ ] Web type-check (`bun run typecheck` from the repository root)
- [ ] Web build (`bun run build` from the repository root)
- [ ] Backend Ruff check and format check
- [ ] Backend syntax and import checks
- [ ] Relevant ticket, sensor, prediction, or notification flow checked manually
- [ ] Docker image builds, when Docker or deployment configuration changed
- [ ] Real hardware, browser push, Pushover, or Arena validation, when relevant

**Checks not run or validation still needed:**

## Security and Privacy

<!-- Note changes to sensor/staff keys, SQLite data, network origins, notification subscriptions, or external services. Otherwise write "No impact." -->

No impact.

## Checklist

- [ ] The change is focused and repository content is in English.
- [ ] README or other documentation is updated when behavior or setup changes.
- [ ] No secrets, local SQLite data, or unrelated generated files are included.
- [ ] A migration is included if the SQLite schema changed.
- [ ] UI screenshots are included for visible changes, with demo or live data identified.

<!-- Uncomment only when applicable:

## Related issues

Closes #

## Breaking change

Describe affected API, stored data, or configuration and the migration path.

## Screenshots

Add before and after screenshots for UI changes.

-->
