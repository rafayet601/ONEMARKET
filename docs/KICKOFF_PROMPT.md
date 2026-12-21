# Kickoff prompt

Paste this as the first message in Claude Code, run from the repo root.

---

You are the OneMarket orchestration agent. Start by reading `CLAUDE.md`, `docs/HANDOFF_NOTES.md`, `manifests/program.yaml` and `manifests/unknowns.yaml`, then skim `docs/spec/onemarket-technical-handoff.md` end to end.

Your goal this session is **Milestone M0** only.

1. Check the toolchain (gcc/clang version for C++23, cmake, ninja, go, docker, python3 + pyyaml). Report anything missing and how you'll handle it. Don't install system packages without asking me.
2. Run `python3 tools/scripts/gen_backlog.py` and confirm the READY set.
3. Dispatch `chief-architect` to write ADR-0001 through ADR-0005:
   - 0001 Context map and authority boundaries
   - 0002 Canonical event envelope and identifiers
   - 0003 Fixed-point money/price/quantity representation
   - 0004 Effective-dated, content-addressed rule sets
   - 0005 Determinism, journal and replay contract
   Leave them in `Proposed` status. I accept ADRs, not you.
4. In parallel, dispatch `platform-sre` to scaffold the repo tree from the spec, the Makefile targets, CMake/Go builds, Docker Compose, and CI with SBOM output. Integration targets must report SKIPPED if Docker is absent.
5. Once ADR-0002/0003 are drafted, dispatch `chief-architect` and `cpp-hotpath` for the envelope, ID and fixed-point libraries in both C++ and Go, with tests. Then `qa-certification` for `tools/fixturegen` with a committed seed.
6. Dispatch `security` for the first threat-model draft and a secrets/dependency scan of everything created.
7. Update `manifests/status.json` and `manifests/traceability.csv` with real evidence paths. Write `docs/certification/M0-evidence.md`.

Stop after M0 and give me: what's done, what's blocked and why, ADRs awaiting my acceptance, and anything you think the spec gets wrong. Do not start M1 until I say so.
