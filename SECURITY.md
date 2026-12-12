# Security Policy

## Supported versions

| version | supported |
|---|---|
| 1.0.x | yes |

## Reporting a vulnerability

Please report vulnerabilities by opening a GitHub security advisory
("Security" tab -> "Report a vulnerability") on this repository, or
contact the maintainer through GitHub. Include a reproducer (input
matrix, expected vs actual behaviour) when possible.

Do not open public issues for vulnerabilities. Please allow up to
14 days for a response before following up.

## What counts as a vulnerability

- Any network transmission or credential leakage from the engine.
- Any way for input content (test ids, failure messages, XML
  structure) to change a verdict, escape a report, or write outside
  `--out`.
- Bypass of the XXE guard, size caps, or symlink rejection.
- Command or path injection through quarantine artifacts.

## Hardening posture

The complete threat model, guarantees and residual risks are
documented in [references/security-model.md](references/security-model.md).
The adversarial test suite (tests/test_security.py) and the
selfcheck source-hygiene scans are the executable version of this
document; a PR that weakens them will not be merged.
