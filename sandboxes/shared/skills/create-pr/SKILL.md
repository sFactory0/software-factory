---
name: create-pr
description: Commit the changes in the current checkout and open a GitHub pull request whose description explains them with Mermaid diagrams. Use when the operator asks for a pull request, or another skill hands over a finished change.
---

# Create a Pull Request

**Instruction contract: 1.** Before opening the pull request, run `modal-sandbox projects status <repo> --dir .` and report any recorded, installed, or deployed fact that differs from the change you made.

Use this skill when the operator asks for a pull request, or another skill hands over a finished change.

## Steps

1. Run the status command above and note every fact that differs.
2. Git commit the changes.
3. Look for the project's own pull request template or `pr` skill. When one is present, follow it for the description.
4. Create the pull request on GitHub. Its description contains Mermaid diagrams explaining the changes.
5. Report the pull request URL and the differences from step 1.

**Done when** the pull request is open on GitHub with Mermaid diagrams in its description, and its URL and any status differences are reported. This skill does not merge it.
