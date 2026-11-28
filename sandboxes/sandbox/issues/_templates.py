"""Markdown and GitHub Issue Form templates, normalized to editorial instructions."""

import re

import yaml

FALLBACKS = {
    "bug": "## Describe the Bug\n\n## Reproduction Steps\n\n## Expected Behavior\n\n## Actual Behavior\n\n## Environment & Logs\n\n## Additional Context",
    "feature": "## Feature Description\n\n## Proposed Solution\n\n## Acceptance Criteria\n\n## Alternatives Considered\n\n## Additional Context",
}


def render_template(name: str, text: str) -> tuple[str, str]:
    """Return searchable metadata and a body without executing template content."""
    if name.endswith((".yml", ".yaml")):
        try:
            data = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError("Invalid Issue Form") from exc
        if not isinstance(data, dict) or not isinstance(data.get("body"), list):
            raise ValueError("Not an Issue Form")
        sections = []
        for field in data["body"]:
            if not isinstance(field, dict):
                continue
            attributes = field.get("attributes") or {}
            if not isinstance(attributes, dict):
                continue
            if field.get("type") == "markdown":
                sections.append(str(attributes.get("value", "")))
                continue
            label = attributes.get("label")
            if label:
                sections.append(f"## {label}\n{attributes.get('description', '')}\n"
                                f"{attributes.get('placeholder', '')}")
                options = attributes.get("options")
                if options:
                    sections.append("Available choices (do not assume an answer): " + str(options))
        body = "\n\n".join(sections)
        if data.get("title"):
            body = f"Title convention: {data['title']}\n\n{body}"
        return f"{name} {data.get('name', '')} {data.get('description', '')}", body
    metadata = name
    match = re.match(r"\A---\s*\n(.*?)\n---\s*\n", text, re.S)
    if match:
        metadata += " " + match[1]
        text = text[match.end():]
        try:
            frontmatter = yaml.safe_load(match[1])
        except yaml.YAMLError:
            frontmatter = None
        if isinstance(frontmatter, dict) and frontmatter.get("title"):
            text = f"Title convention: {frontmatter['title']}\n\n{text}"
    return metadata, text.strip()
