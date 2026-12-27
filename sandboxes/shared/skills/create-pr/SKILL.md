---
name: create-pr
description: Commit the changes in the current checkout and open a GitHub pull request whose description explains them with Mermaid diagrams. Use when the operator asks for a pull request, or another skill hands over a finished change.
---

# Create a Pull Request

Use this skill when the operator asks for a pull request, or another skill hands over a finished change.

## Steps

1. Check the repository's current branch and uncommitted changes so the pull request contains exactly the requested change.
2. Git commit the changes.
3. Look for the project's own pull request template or `pr` skill. When one is present, follow it for the description.
4. Create the pull request on GitHub. Its description contains Mermaid diagrams explaining the changes, unless the project's template or `pr` skill says this change needs none.
5. Report the pull request URL.

**Done when** the pull request is open on GitHub with the diagrams step 4 requires, and its URL is reported. This skill does not merge it.
