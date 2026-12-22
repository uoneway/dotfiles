#!/usr/bin/env python3
"""Install selected skill directories from the current GitHub default branch."""

from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

try:
    import tomllib
except ImportError:
    sys.path.insert(0, str(Path(__file__).resolve().parent / "vendor"))
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[4]
RECEIPT = ".dotfiles-skill.json"
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]*")
AGENT_DIRS = {
    "claude-code": ".claude/skills",
    "gemini-cli": ".gemini/skills",
    "cursor": ".cursor/skills",
    "amp": ".config/amp/skills",
    "antigravity": ".antigravity/skills",
}


def manifest_entries(path):
    with path.open("rb") as file:
        entries = tomllib.load(file).get("skills", {})
    if not isinstance(entries, dict):
        raise ValueError("skills must be a table")
    seen = set()
    sources = set()
    for alias, entry in entries.items():
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(key), str) for key in ("source", "skills", "agents")
        ):
            raise ValueError(f"{alias}: expected source, skills, and agents strings")
        source = entry.get("source", "")
        names = entry.get("skills", "").split(",")
        agents = entry.get("agents", "").split(",")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]*/[a-zA-Z0-9_][a-zA-Z0-9_.-]*", source):
            raise ValueError(f"{alias}: expected GitHub owner/repo")
        if any(not NAME.fullmatch(name) for name in names) or len(set(names)) != len(names):
            raise ValueError(f"{alias}: list distinct skill names")
        if set(agents) - (AGENT_DIRS.keys() | {"codex"}) or len(set(agents)) != len(agents):
            raise ValueError(f"{alias}: list distinct supported agent IDs")
        if seen.intersection(names):
            raise ValueError(f"{alias}: skill name already selected by another entry")
        if source.lower() in sources:
            raise ValueError(f"{alias}: GitHub repository already declared")
        sources.add(source.lower())
        seen.update(names)
        yield alias, source, names, agents


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args])


def stage_skills(repo, stage, source, commit, names):
    paths = {}
    for item in git(repo, "ls-tree", "-rz", "--full-tree", commit, "--", "skills/").split(b"\0"):
        if item:
            info, path = item.split(b"\t", 1)
            mode, _, oid = info.split()
            paths[Path(os.fsdecode(path))] = (mode, oid.decode())
    for name in names:
        matches = [path.parent for path in paths if path.name == "SKILL.md" and path.parent.name == name]
        if len(matches) != 1:
            raise ValueError(f"{source}: expected one directory under skills/ for '{name}' at {commit}")
        folder = matches[0]
        for path, (mode, oid) in paths.items():
            if folder not in path.parents:
                continue
            relative = path.relative_to(folder)
            if mode not in (b"100644", b"100755") or RECEIPT in relative.parts:
                raise ValueError(f"{source}: unsupported file at {path}")
            dest = stage / name / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(git(repo, "cat-file", "blob", oid))
            dest.chmod(0o755 if mode == b"100755" else 0o644)
        (stage / name / RECEIPT).write_text(json.dumps({"source": source, "commit": commit}) + "\n")


def read_json(path):
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def owned_by(path, legacy):
    if path.is_symlink() or not path.is_dir():
        return None
    receipt = path / RECEIPT
    if receipt.is_file():
        return read_json(receipt).get("source")
    entry = legacy.get(path.name, {})
    return entry.get("source") if isinstance(entry, dict) else None


def install_entry(canonical, home, legacy, alias, source, names, agents):
    with tempfile.TemporaryDirectory(prefix=".dotfiles-skills-", dir=canonical) as temp:
        work = Path(temp)
        repo = work / "repo"
        try:
            subprocess.run(
                ["git", "clone", "--quiet", "--depth=1", "--no-checkout",
                 f"https://github.com/{source}.git", str(repo)],
                env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                check=True, timeout=90,
            )
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            print(f"  [warn] {alias}: GitHub fetch failed, keeping installed skills ({error})")
            return

        commit = git(repo, "rev-parse", "HEAD").decode().strip()
        stage = work / "new"
        stage_skills(repo, stage, source, commit, names)

        links = [home / AGENT_DIRS[agent] for agent in agents if agent != "codex"]
        for name in names:
            target = canonical / name
            if (target.exists() or target.is_symlink()) and owned_by(target, legacy) != source:
                raise ValueError(f"{target}: already exists and is not managed for {source}")
            for directory in links:
                link = directory / name
                if (link.exists() or link.is_symlink()) and not points_to(link, target):
                    raise ValueError(f"{link}: already exists and does not point to {target}")

        backup = work / "old"
        backup.mkdir()
        with ExitStack() as rollback:
            for directory in links:
                directory.mkdir(parents=True, exist_ok=True)
            for name in names:
                target = canonical / name
                if target.exists():
                    previous = backup / name
                    target.rename(previous)
                    rollback.callback(previous.rename, target)
                (stage / name).rename(target)
                rollback.callback(shutil.rmtree, target)
                for directory in links:
                    link = directory / name
                    if not link.is_symlink():
                        link.symlink_to(target)
                        rollback.callback(link.unlink)

            for name in names:
                for directory in [canonical, *links]:
                    if not (directory / name / "SKILL.md").is_file():
                        raise ValueError(f"{directory / name}: missing installed SKILL.md")
            rollback.pop_all()

        selected = set(names)
        # Leave unrelated skills and links alone, including ones installed by other tools.
        for path in canonical.iterdir():
            if not NAME.fullmatch(path.name) or owned_by(path, legacy) != source:
                continue
            for relative in AGENT_DIRS.values():
                directory = home / relative
                link = directory / path.name
                if (path.name not in selected or directory not in links) and points_to(link, path):
                    link.unlink()
            if path.name not in selected:
                shutil.rmtree(path)
                print(f"  [prune] {alias}: {path.name}")

        print(f"  [ok] {alias}: installed {len(names)} skills from {source}@{commit}")


def points_to(link, target):
    return link.is_symlink() and link.resolve() == target.resolve()


def main(root=ROOT, home=None):
    manifest = root / "config/ai/skills-manifest.toml"
    if not manifest.exists():
        return 0
    try:
        entries = list(manifest_entries(manifest))
        if not entries:
            return 0
        home = home or Path.home()
        canonical = home / ".agents/skills"
        canonical.mkdir(parents=True, exist_ok=True)
        with (canonical.parent / ".dotfiles-skills.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            legacy = read_json(canonical.parent / ".skill-lock.json").get("skills", {})
            if not isinstance(legacy, dict):
                legacy = {}
            failed = False
            for entry in entries:
                try:
                    install_entry(canonical, home, legacy, *entry)
                except (OSError, ValueError, subprocess.CalledProcessError) as error:
                    print(f"  [error] {entry[0]}: {error}", file=sys.stderr)
                    failed = True
            return int(failed)
    except (OSError, ValueError) as error:
        print(f"  [error] {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
