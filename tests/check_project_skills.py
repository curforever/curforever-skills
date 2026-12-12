"""Offline contract checks. Does not invoke a client or change installed skills."""
from pathlib import Path
import re
root = Path(__file__).resolve().parents[1]
packages = root / "skills" / "project-management"
protocols = []
for task in ["init", "resume", "refactor", "close"]:
    package = packages / ("project-" + task)
    instructions = (package / "SKILL.md").read_text(encoding="utf-8")
    assert instructions.startswith("---\nname: project-" + task + "\n")
    assert "references/protocol.md" in instructions
    config = (package / "agents" / "openai.yaml").read_text(encoding="utf-8")
    assert ("allow_implicit_invocation: false" in config) == (task in {"init", "refactor"})
    protocols.append((package / "references" / "protocol.md").read_bytes())
assert len(set(protocols)) == 1
for term in ["README.md is optional", "latest three substantive updates", "PROGRESS.md"]:
    assert term in protocols[0].decode("utf-8")
for path in [root / "README.md", root / "README.en.md", root / "docs" / "project-workflows.md"]:
    for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
        if "://" not in link:
            assert (path.parent / link.split("#")[0]).exists(), link
print("OK: four project skills, trigger policies, shared protocol and documentation links")
