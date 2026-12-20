---
name: Project Absorption Proposal
about: Propose that the factory adopt a better practice through Project Absorption found in a connected project (ADR 0142)
title: "[ABSORB]: "
labels: ["enhancement", "absorption-proposal"]
assignees: ""
---

> **No project name, no project code, no secrets.** A Project Absorption Proposal is public and is written only in the
> factory's own terms: a generic scenario, in your own words. It names no connected project and no organization that
> is not the factory's, quotes no line of a project's files and contains no credential. The factory's own tool checks
> and files these proposals (`modal-sandbox projects compare check` and `file`, see ADR 0142), so only use this form
> for a practice you found without it.

## Area

One of `web`, `db`, `auth`, `storage`, `styling`, `template`, `payload`, `skills`, `docs` or `tooling`, and what in
that area the practice concerns.

## Practice

The idea, architecture or convention, in one sentence, as the factory would adopt it.

## Criterion

Which one it meets: `removes-dependency`, `safer-default`, `tests` or `contracts` (ADR 0142 decision 3).

## Evidence

A generic scenario or a test that shows the better behavior. Invent the names; do not copy them.

## Why it applies to every project

Why it would help every project that adopts the feature, not only the project it was found in.
