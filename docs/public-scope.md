# Public Scope

This repo exists to explain UpliftPal's architecture boundaries without giving away private implementation details.

## Safe To Publish

- Deployment topology, runtime boundaries, and infrastructure diagrams
- Environment variable categories with placeholder values
- Generic health, readiness, and audit logging examples
- Sanitized setup scripts and local verification commands
- Public-safe persistence patterns and migration plans

## Keep Private

- Product prompts, ranking logic, routing heuristics, and scoring formulas
- User journeys, premium logic, admin workflows, and growth experiments
- Vendor-specific fallback rules and implementation details that encode product behavior
- Real user data, logs, database snapshots, tokens, keys, and certificates
- Internal presentations, roadmaps, and assets that reveal unreleased features

## Copy-Forward Checklist

Before copying anything from the private repo into this one, confirm that:

- The file still makes sense if all product names are replaced with generic terms.
- The file does not reveal how UpliftPal differentiates or monetizes.
- The file contains no secrets, customer data, logs, generated artifacts, or certificates.
- The file can be explained as an infrastructure or reliability example on its own.
- The public version can survive if a competitor reads it end to end.

If the answer to any of those checks is "not really," the safer move is to rewrite the file as a diagram, interface, or generic example instead of copying it over directly.
