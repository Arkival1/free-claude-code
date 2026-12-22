"""Add from link: tools and knowledge for JARVIS from a GitHub, Hugging Face, npm or PyPI link.

check(url) looks at the link (read-only) and says what it is and exactly what installing would do:
- an MCP server (tools): run with npx / uvx when it is published, else built in its own folder; added
  to LM Studio's mcp.json (with a backup) so LM Studio and the orb can use it;
- a knowledge archive (docs, guides, awesome lists): its text goes into JARVIS's Knowledge Inbox and is
  imported as notes he searches;
- a skill pack (SKILL.md files): its skills go to the owner's own Skills folder, beside the ones he adds in
  JARVIS Custom Files (JARVIS before 3.13 gets them as notes);
- a Hugging Face dataset: its first rows go into the Knowledge Inbox the same way;
- a program that is not a tool: saved in the tools folder for you, its README becomes knowledge;
- a remote MCP server (https://.../mcp or /sse): added to LM Studio (the orb uses local ones only).
install(plan_id) does it, but only from the orb window with the owner's token: JARVIS can never install
anything by himself. Downloads come only from GitHub, Hugging Face, npm and PyPI.
"""

import io
import json
import re
import secrets
import shutil
import subprocess
import threading
import time
import unicodedata
import zipfile
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

ALLOWED_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "codeload.github.com",
        "raw.githubusercontent.com",
        "huggingface.co",
        "datasets-server.huggingface.co",
        "registry.npmjs.org",
        "www.npmjs.com",
        "npmjs.com",
        "pypi.org",
    }
)
TEXT_TYPES = (
    ".md",
    ".mdx",
    ".txt",
    ".rst",
    ".html",
    ".htm",
    ".json",
    ".csv",
    ".yaml",
    ".yml",
)
CODE_TYPES = (
    ".py",
    ".js",
    ".ts",
    ".mjs",
    ".go",
    ".rs",
    ".java",
    ".cs",
    ".cpp",
    ".c",
    ".gd",
)
MAX_ZIP_BYTES = 200 * 1024 * 1024
MAX_UNZIPPED_BYTES = 500 * 1024 * 1024
MAX_KNOWLEDGE_FILES = 400
MAX_TEXT_FILE = 5 * 1024 * 1024
DATASET_ROWS = (
    20_000  # every row of a dataset, up to this many (owner: "read all rows")
)
ROWS_PER_NOTE = 100
SAFE_KINDS = frozenset(
    {"knowledge", "dataset"}
)  # only information: these may install by themselves. JARVIS does what a skill says, so that waits.
# A skill, by the same rules as JARVIS Custom Files (JARVIS's my_skills.py)
MANY_SKILLS, MAX_SKILLS = 10, 60
MAX_SKILL_FILES, MAX_SKILL_BYTES = 500, 50 * 1024 * 1024
NOT_IN_A_SKILL = frozenset({"node_modules", "__pycache__", "__macosx", "venv"})
PROGRAMS = frozenset(
    [
        ".exe",
        ".msi",
        ".msix",
        ".appx",
        ".dll",
        ".sys",
        ".com",
        ".scr",
        ".pif",
        ".cpl",
        ".lnk",
        ".url",
        ".jar",
        ".hta",
        ".reg",
        ".iso",
        ".img",
        ".vhd",
        ".chm",
        ".apk",
        ".dmg",
        ".pkg",
        ".deb",
        ".rpm",
        ".so",
        ".dylib",
        ".wsf",
    ]
)
_NAME = re.compile(r"[^a-z0-9_-]+")


def slug(text: str) -> str:
    return _NAME.sub("-", str(text).casefold()).strip("-")[:48] or "addon"


def _note_name(addon: str, rel: str) -> str:
    """A note name that keeps the file's own name: the add-on, then the last folder and the file,
    so two guides deep in the same long folder do not end up with the same cut-off name."""
    parts = [
        _NAME.sub("-", p.casefold()).strip("-")
        for p in rel.rsplit(".", 1)[0].split("/")
    ]
    parts = [p for p in parts if p]
    head = slug(addon)[:16].rstrip("-")
    room = 56 - len(
        head
    )  # JARVIS keeps 60 characters of a note's name; leave room for "-2"
    tail = parts[-1] if parts else ""
    if len(tail) > room:  # cut from the front, at a word break
        tail = tail[-room:]
        tail = tail.split("-", 1)[1] if "-" in tail else tail
    if parts[:-1] and len(tail) + len(parts[-2]) + 1 <= room:
        tail = f"{parts[-2]}-{tail}"
    return f"{head}-{tail}" if tail else head


def skill_folders(paths: Iterable[str]) -> list[str]:
    """The folders with a SKILL.md in them ("" is the top); one inside another skill belongs to that skill."""
    found = {
        p.rpartition("/")[0]
        for p in paths
        if p.rpartition("/")[2].casefold() == "skill.md"
    }
    return sorted(
        f
        for f in found
        if not any(f != o and (not o or f.startswith(o + "/")) for o in found)
    )


def skill_name(text: str, folder: str) -> str:
    """The name JARVIS and Pi know a skill by: the one in its SKILL.md, else its folder's."""
    top = re.match(r"\ufeff?---\s*\n(.*?)\n---", text, re.S)
    said = re.search(r"^name:(.*)$", top[1], re.M) if top else None
    plain = (
        unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().casefold()
        for n in (said[1] if said else "", folder)
    )
    names = (re.sub(r"[^a-z0-9]+", "-", n).strip("-")[:64].strip("-") for n in plain)
    name = next(filter(None, names), "")
    # Windows keeps these names for devices: no folder can have one.
    device = re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d", name)
    return f"{name}-skill" if device else name


def _in_a_skill(path: Path) -> bool:
    """Does this file of a skill go along? Hidden files, add-on folders and programs stay behind."""
    return path.suffix.casefold() not in PROGRAMS and not any(
        p.startswith(".") or p.casefold() in NOT_IN_A_SKILL for p in path.parts
    )


def _some(names: list[str], most: int = 12) -> str:
    more = len(names) - most
    return ", ".join(names[:most]) + (f" and {more} more" if more > 0 else "")


@dataclass(slots=True)
class Link:
    kind: str  # github | hf_dataset | npm | pypi | remote_mcp
    url: str
    owner: str = ""
    name: str = ""
    branch: str = ""
    subpath: str = ""


# Owner, repository, dataset and package names as GitHub, Hugging Face, npm and PyPI allow them.
# They go straight into api.github.com / codeload / raw addresses, so ".." or "x y" must never pass.
_SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


def _checked(*names: str) -> None:
    for name in names:
        if not _SAFE_NAME.fullmatch(name) or set(name) == {"."}:
            raise ValueError(f"{name[:60]!r} is not a valid name in that link.")


def parse_link(url: str) -> Link:
    url = str(url or "").strip()
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError(
            "Paste an https:// link (GitHub, Hugging Face, npm, PyPI or a remote MCP server)."
        )
    host = parts.hostname.casefold()
    path = [p for p in parts.path.split("/") if p]
    if host in ("github.com", "www.github.com") and len(path) >= 2:
        owner, repo = path[0], path[1].removesuffix(".git")
        _checked(owner, repo)
        branch = path[3] if len(path) >= 4 and path[2] == "tree" else ""
        sub = "/".join(path[4:]) if branch else ""
        return Link("github", url, owner, repo, branch, sub)
    if host == "huggingface.co" and len(path) >= 3 and path[0] == "datasets":
        _checked(path[1], path[2])
        return Link("hf_dataset", url, path[1], path[2])
    if (
        host in ("www.npmjs.com", "npmjs.com")
        and len(path) >= 2
        and path[0] == "package"
    ):
        scoped = path[1].startswith("@") and len(path) >= 3
        _checked(*([path[1][1:], path[2]] if scoped else [path[1]]))
        return Link("npm", url, name="/".join(path[1:3]) if scoped else path[1])
    if host == "pypi.org" and len(path) >= 2 and path[0] == "project":
        _checked(path[1])
        return Link("pypi", url, name=path[1])
    if parts.path.rstrip("/").endswith(("/mcp", "/sse")):
        return Link("remote_mcp", url, name=host.split(".")[0])
    raise ValueError(
        "That link is not something I know how to add. Use a GitHub repository, a Hugging Face "
        "dataset, an npm or PyPI package page, or a remote MCP server address ending in /mcp or /sse."
    )


@dataclass
class Plan:
    id: str
    kind: str  # mcp | knowledge | skills | dataset | program | remote_mcp
    name: str
    title: str
    about: str
    source: str
    steps: list[str]
    runs: dict[str, Any] | None = None  # the mcp.json entry for an MCP server
    build: list[list[str]] = field(default_factory=list)  # commands run in its folder
    needs: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    link: Link | None = None

    def public(self) -> dict[str, Any]:
        return {
            "plan_id": self.id,
            "kind": self.kind,
            "name": self.name,
            "title": self.title,
            "about": self.about,
            "source": self.source,
            "steps": self.steps,
            "runs": self.runs,
            "needs": self.needs,
            "warnings": self.warnings,
            "facts": self.facts,
            # Guides and datasets are only information: the orb installs these as soon as they are pasted.
            "auto": self.kind in SAFE_KINDS and not self.needs,
            "next": "Nothing is installed yet. The owner presses Install in the orb window (Settings > Add from link).",
        }


class AddonInstaller:
    def __init__(
        self,
        home: Path,
        mcp_paths: list[Path],
        *,
        http: httpx.Client | None = None,
        which: Callable[[str], str | None] = shutil.which,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        jarvis: Callable[[str, Mapping[str, Any]], str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        on_change: Callable[[], None] | None = None,
        note: Callable[[str], None] | None = None,
        fcc_mcp: Path | None = None,
    ) -> None:
        self.home = Path(home)
        self.mcp_paths = list(mcp_paths)
        self.fcc_mcp = fcc_mcp  # the Orb's own list (None: ~/.fcc/mcp.json)
        self.http = http or httpx.Client(
            timeout=httpx.Timeout(60.0, connect=10.0),
            follow_redirects=True,
            headers={"User-Agent": "FCC-JARVIS-addons/1.0"},
        )
        self.which, self.run = which, run
        self.jarvis = jarvis  # call a JARVIS tool: (name, args) -> text
        self.sleep = sleep
        self.on_change = on_change  # reload the orb's tools after an MCP install
        self.note = note or (lambda text: None)
        self._plans: dict[str, Plan] = {}
        self._lock = threading.Lock()
        self.installing: dict[str, str] = {}  # plan_id -> what is happening

    # ---------- network (allowed hosts only) ----------
    def _get(self, url: str, **kw: Any) -> httpx.Response:
        host = (urlsplit(url).hostname or "").casefold()
        if host not in ALLOWED_HOSTS:
            raise ValueError(
                f"Not downloading from {host}: only GitHub, Hugging Face, npm and PyPI."
            )
        response = self.http.get(url, **kw)
        final = (urlsplit(str(response.url)).hostname or "").casefold()
        if final not in ALLOWED_HOSTS and not final.endswith(
            (".githubusercontent.com", ".hf.co", ".huggingface.co")
        ):
            raise ValueError(f"The download moved to {final}, which is not allowed.")
        return response

    def _json(self, url: str) -> Any:
        r = self._get(url)
        r.raise_for_status()
        return r.json()

    def _exists(self, url: str) -> bool:
        try:
            return self._get(url).status_code == 200
        except httpx.HTTPError, ValueError:
            return False

    # ---------- check ----------
    def check(self, url: str) -> dict[str, Any]:
        link = parse_link(url)
        plan = {
            "github": self._check_github,
            "hf_dataset": self._check_dataset,
            "npm": self._check_npm,
            "pypi": self._check_pypi,
            "remote_mcp": self._check_remote,
        }[link.kind](link)
        plan.link = link
        plan.name = self._unique_name(plan.name, plan.source)
        with self._lock:
            self._plans[plan.id] = plan
        return plan.public()

    def _new(
        self,
        kind: str,
        name: str,
        title: str,
        about: str,
        source: str,
        steps: list[str],
        **kw: Any,
    ) -> Plan:
        return Plan(
            secrets.token_hex(6),
            kind,
            slug(name),
            title,
            about[:400],
            source,
            steps,
            **kw,
        )

    def _check_github(self, link: Link) -> Plan:
        repo = self._json(f"https://api.github.com/repos/{link.owner}/{link.name}")
        branch = link.branch or str(repo.get("default_branch") or "main")
        tree = self._json(
            f"https://api.github.com/repos/{link.owner}/{link.name}/git/trees/{quote(branch)}?recursive=1"
        ).get("tree", [])
        paths = [
            t["path"]
            for t in tree
            if t.get("type") == "blob" and isinstance(t.get("path"), str)
        ]
        if link.subpath:
            paths = [p for p in paths if p.startswith(link.subpath.rstrip("/") + "/")]
        raw = f"https://raw.githubusercontent.com/{link.owner}/{link.name}/{quote(branch)}/"
        facts = {
            "stars": repo.get("stargazers_count"),
            "license": (repo.get("license") or {}).get("spdx_id") or "none stated",
            "updated": str(repo.get("pushed_at") or "")[:10],
            "files": len(paths),
            "subpath": link.subpath.rstrip("/"),
        }
        title = "/".join(filter(None, (link.owner, link.name, facts["subpath"])))
        about = str(repo.get("description") or "")
        base = link.subpath.rstrip("/") + "/" if link.subpath else ""
        pkg = (
            self._text(raw + base + "package.json")
            if base + "package.json" in paths
            else ""
        )
        pyproject = (
            self._text(raw + base + "pyproject.toml")
            if base + "pyproject.toml" in paths
            else ""
        )
        warnings = (
            []
            if (facts["stars"] or 0) >= 20
            else [
                "Few people use this repository (under 20 stars): check it is what you expect."
            ]
        )
        if pkg and re.search(
            r'"@modelcontextprotocol/sdk"|"fastmcp"|"mcp-framework"', pkg
        ):
            return self._node_mcp(
                link, branch, base, pkg, title, about, facts, warnings
            )
        if pyproject and re.search(r'["\'](mcp|fastmcp)\b', pyproject):
            return self._python_mcp(
                link, branch, base, pyproject, title, about, facts, warnings
            )
        skills = [f.rpartition("/")[2] or link.name for f in skill_folders(paths)]
        texts = [p for p in paths if p.casefold().endswith(TEXT_TYPES)]
        code = [p for p in paths if p.casefold().endswith(CODE_TYPES)]
        zip_url = f"https://codeload.github.com/{link.owner}/{link.name}/zip/refs/heads/{quote(branch)}"
        if skills:
            one = "To add just one skill, open its folder on GitHub and paste that address."
            warnings.append(
                "JARVIS does what a skill says: only add skills from people you trust."
            )
            if len(skills) > MANY_SKILLS:
                warnings.append(
                    f"{len(skills)} is a lot of skills: JARVIS picks the right one more often when he has a few. {one}"
                )
            return self._new(
                "skills",
                link.name,
                title,
                about,
                link.url,
                [
                    f"Download it ({facts['files']} files) from GitHub",
                    f"Give JARVIS {'this skill' if len(skills) == 1 else f'these {len(skills)} skills'}: {_some(skills)}",
                    "Leave out programs, and leave the skills you already have as they are",
                ],
                facts={**facts, "skills": len(skills), "zip": zip_url},
                needs=[f"{len(skills)} skills are too many at once. {one}"]
                if len(skills) > MAX_SKILLS
                else [],
                warnings=warnings,
            )
        if texts and len(texts) >= len(code):
            keep = min(len(texts), MAX_KNOWLEDGE_FILES)
            return self._new(
                "knowledge",
                link.name,
                title,
                about,
                link.url,
                [
                    f"Download the repository ({facts['files']} files) from GitHub",
                    f"Copy {keep} of its {len(texts)} text files (guides, docs, lists) into JARVIS's Knowledge Inbox",
                    "Import them as notes JARVIS searches (knowledge_search)",
                ],
                facts={**facts, "text_files": len(texts), "zip": zip_url},
                warnings=warnings,
            )
        return self._new(
            "program",
            link.name,
            title,
            about,
            link.url,
            [
                "Download it into the FCC tools folder for you (it is a program, not a tool JARVIS can call)",
                "Put its README and docs into JARVIS's Knowledge, so he knows what it does",
            ],
            facts={**facts, "zip": zip_url},
            warnings=[*warnings, "Nothing is run: programs are not started by JARVIS."],
        )

    def _text(self, url: str) -> str:
        try:
            r = self._get(url)
            return r.text[:200_000] if r.status_code == 200 else ""
        except httpx.HTTPError, ValueError:
            return ""

    def _node_mcp(self, link, branch, base, pkg, title, about, facts, warnings) -> Plan:
        try:
            data = json.loads(pkg)
        except ValueError:
            data = {}
        name = str(data.get("name") or link.name)
        npx = self.which("npx")
        needs = (
            []
            if npx
            else [
                "Node.js (gives npx): install it from nodejs.org, then press Check again"
            ]
        )
        if self._exists(f"https://registry.npmjs.org/{quote(name, safe='@')}"):
            return self._new(
                "mcp",
                name,
                title,
                about or str(data.get("description") or ""),
                link.url,
                [
                    f'Add the MCP server "{name}" to LM Studio: it runs with npx (Node.js downloads it from npm on first use)',
                    "Reload the orb's tools so JARVIS can use it",
                ],
                runs={"command": npx or "npx", "args": ["-y", name]},
                needs=needs,
                facts={**facts, "npm": name},
                warnings=warnings,
            )
        scripts = data.get("scripts") or {}
        entry = data.get("bin")
        entry = (
            next(iter(entry.values()))
            if isinstance(entry, dict) and entry
            else entry or data.get("main") or "build/index.js"
        )
        build = [["npm", "install"]] + (
            [["npm", "run", "build"]] if "build" in scripts else []
        )
        return self._new(
            "mcp",
            name,
            title,
            about,
            link.url,
            [
                "Download the repository into the FCC tools folder",
                "Run npm install"
                + (" and npm run build" if "build" in scripts else "")
                + " there (this runs its install scripts)",
                f"Add it to LM Studio: node {entry}",
                "Reload the orb's tools so JARVIS can use it",
            ],
            runs={"command": "node", "args": [str(entry)], "local": True},
            build=build,
            needs=[]
            if self.which("node") and self.which("npm")
            else [
                "Node.js (node and npm): install it from nodejs.org, then press Check again"
            ],
            facts={
                **facts,
                "zip": f"https://codeload.github.com/{link.owner}/{link.name}/zip/refs/heads/{quote(branch)}",
            },
            warnings=[
                *warnings,
                "Building runs the repository's own install scripts on your PC.",
            ],
        )

    def _python_mcp(
        self, link, branch, base, pyproject, title, about, facts, warnings
    ) -> Plan:
        name_match = re.search(r'(?m)^\s*name\s*=\s*["\']([^"\']+)', pyproject)
        name = name_match.group(1) if name_match else link.name
        script = re.search(
            r'(?ms)^\[project\.scripts\]\s*\n\s*["\']?([A-Za-z0-9_.-]+)["\']?\s*=',
            pyproject,
        )
        uvx = self.which("uvx")
        needs = (
            []
            if uvx
            else [
                "uv (gives uvx): FCC's installer normally has it; reinstall FCC or get uv from astral.sh"
            ]
        )
        if self._exists(f"https://pypi.org/pypi/{quote(name)}/json"):
            command = script.group(1) if script else name
            args = [name] if command == name else ["--from", name, command]
            return self._new(
                "mcp",
                name,
                title,
                about,
                link.url,
                [
                    f'Add the MCP server "{name}" to LM Studio: it runs with uvx (downloads it from PyPI on first use)',
                    "Reload the orb's tools so JARVIS can use it",
                ],
                runs={"command": uvx or "uvx", "args": args},
                needs=needs,
                facts={**facts, "pypi": name},
                warnings=warnings,
            )
        command = script.group(1) if script else name
        return self._new(
            "mcp",
            name,
            title,
            about,
            link.url,
            [
                "Download the repository into the FCC tools folder",
                "Make a Python environment there and install it (uv venv + uv pip install .)",
                f"Add it to LM Studio: {command}",
                "Reload the orb's tools so JARVIS can use it",
            ],
            runs={"command": command, "args": [], "local": True, "venv": True},
            build=[
                ["uv", "venv", ".venv"],
                ["uv", "pip", "install", "--python", ".venv", "."],
            ],
            needs=needs if not self.which("uv") else [],
            facts={
                **facts,
                "zip": f"https://codeload.github.com/{link.owner}/{link.name}/zip/refs/heads/{quote(branch)}",
            },
            warnings=[
                *warnings,
                "Installing runs the package's own build steps on your PC.",
            ],
        )

    def _check_dataset(self, link: Link) -> Plan:
        dataset = f"{link.owner}/{link.name}"
        splits = self._json(
            f"https://datasets-server.huggingface.co/splits?dataset={quote(dataset, safe='')}"
        ).get("splits", [])
        if not splits:
            raise ValueError(
                "Hugging Face has no readable rows for this dataset (it may be gated or private)."
            )
        first = splits[0]
        total = 0
        try:  # how many rows the dataset has, so the plan can say "all 5,000 rows"
            size = self._json(
                f"https://datasets-server.huggingface.co/size?dataset={quote(dataset, safe='')}"
            ).get("size", {})
            for s in size.get("splits", []):
                if (
                    s.get("config") == first["config"]
                    and s.get("split") == first["split"]
                ):
                    total = int(s.get("num_rows") or 0)
        except httpx.HTTPError, ValueError, TypeError:
            total = 0
        if 0 < total <= DATASET_ROWS:
            reading = f"Read all {total:,} rows"
        elif total:
            reading = f"Read the first {DATASET_ROWS:,} of {total:,} rows"
        else:
            reading = f"Read every row (up to {DATASET_ROWS:,})"
        try:
            info = self._json(f"https://huggingface.co/api/datasets/{dataset}")
        except httpx.HTTPError, ValueError:
            info = {}
        about = str(
            (info.get("cardData") or {}).get("pretty_name")
            or info.get("description")
            or ""
        )
        return self._new(
            "dataset",
            link.name,
            dataset,
            about,
            link.url,
            [
                f"{reading} of {first['config']}/{first['split']} from Hugging Face",
                "Write them as notes into JARVIS's Knowledge Inbox and import them (knowledge_search)",
            ],
            facts={
                "config": first["config"],
                "split": first["split"],
                "dataset": dataset,
                "rows": total,
                "license": (info.get("cardData") or {}).get(
                    "license", "see the dataset page"
                ),
            },
            warnings=[
                "Check the dataset's licence if you use it beyond your own learning."
            ],
        )

    def _check_npm(self, link: Link) -> Plan:
        data = self._json(f"https://registry.npmjs.org/{quote(link.name, safe='@')}")
        latest = (data.get("versions") or {}).get(
            (data.get("dist-tags") or {}).get("latest", ""), {}
        )
        deps = json.dumps(latest.get("dependencies") or {})
        if (
            "@modelcontextprotocol/sdk" not in deps
            and "mcp" not in " ".join(data.get("keywords") or []).casefold()
        ):
            raise ValueError(
                f'"{link.name}" does not look like an MCP server, so JARVIS could not use it as a tool.'
            )
        npx = self.which("npx")
        return self._new(
            "mcp",
            link.name,
            link.name,
            str(data.get("description") or ""),
            link.url,
            [
                f'Add the MCP server "{link.name}" to LM Studio: it runs with npx',
                "Reload the orb's tools so JARVIS can use it",
            ],
            runs={"command": npx or "npx", "args": ["-y", link.name]},
            needs=[] if npx else ["Node.js (gives npx) from nodejs.org"],
            facts={"npm": link.name},
        )

    def _check_pypi(self, link: Link) -> Plan:
        data = self._json(f"https://pypi.org/pypi/{quote(link.name)}/json").get(
            "info", {}
        )
        requires = " ".join(data.get("requires_dist") or []).casefold()
        if not re.search(
            r"\b(mcp|fastmcp)\b",
            requires + " " + str(data.get("keywords") or "").casefold(),
        ):
            raise ValueError(
                f'"{link.name}" does not look like an MCP server, so JARVIS could not use it as a tool.'
            )
        uvx = self.which("uvx")
        return self._new(
            "mcp",
            link.name,
            link.name,
            str(data.get("summary") or ""),
            link.url,
            [
                f'Add the MCP server "{link.name}" to LM Studio: it runs with uvx',
                "Reload the orb's tools so JARVIS can use it",
            ],
            runs={"command": uvx or "uvx", "args": [link.name]},
            needs=[] if uvx else ["uv (gives uvx) from astral.sh"],
            facts={"pypi": link.name},
        )

    def _check_remote(self, link: Link) -> Plan:
        return self._new(
            "remote_mcp",
            link.name,
            link.url,
            "A remote MCP server (it runs on another computer).",
            link.url,
            [
                "Add it to LM Studio's tools (LM Studio connects to it over the internet)"
            ],
            runs={"url": link.url},
            warnings=[
                "What you ask this tool goes to that server. Only add servers you trust.",
                "The orb uses local tools only, so this one works in LM Studio's chat.",
            ],
        )

    # ---------- install ----------
    def install(self, plan_id: str) -> dict[str, Any]:
        with self._lock:
            plan = self._plans.get(plan_id)
        if plan is None:
            raise ValueError("That check is too old. Press Check again, then Install.")
        if plan.needs:
            raise ValueError("First: " + "; ".join(plan.needs))
        self.installing[plan_id] = "starting"
        try:
            self.note(f"Installing {plan.title} ({plan.kind})")
            result = getattr(self, f"_install_{plan.kind}")(plan)
            self._record(plan, result)
            self.note(f"Installed {plan.title}")
            return {"installed": plan.name, "kind": plan.kind, **result}
        finally:
            self.installing.pop(plan_id, None)

    def _install_mcp(self, plan: Plan) -> dict[str, Any]:
        runs = dict(plan.runs or {})
        folder = None
        if runs.pop("local", False):
            folder = self._download_repo(plan)
            for command in plan.build:
                self.installing[plan.id] = " ".join(command)
                done = self.run(
                    command,
                    cwd=str(folder),
                    capture_output=True,
                    text=True,
                    timeout=900,
                )
                if done.returncode:
                    raise RuntimeError(
                        f"{' '.join(command)} failed: {(done.stderr or done.stdout or '')[-300:]}"
                    )
            if runs.pop("venv", False):
                exe = (
                    folder
                    / ".venv"
                    / ("Scripts" if (folder / ".venv" / "Scripts").exists() else "bin")
                    / runs["command"]
                )
                exe = (
                    exe.with_suffix(".exe") if exe.with_suffix(".exe").exists() else exe
                )
                runs["command"] = str(exe)
            else:
                runs["args"] = [
                    str(folder / a) if not Path(a).is_absolute() else a
                    for a in runs.get("args", [])
                ]
            runs["cwd"] = str(folder)
        path = self._add_to_mcp_json(plan.name, runs)
        if self.on_change is not None:
            self.on_change()
        return {
            "mcp_json": str(path),
            "server": plan.name,
            "folder": str(folder or ""),
            "next": f'JARVIS can now use the "{plan.name}" tools (restart LM Studio for its own chat).',
        }

    def _install_remote_mcp(self, plan: Plan) -> dict[str, Any]:
        path = self._add_to_mcp_json(plan.name, dict(plan.runs or {}))
        return {
            "mcp_json": str(path),
            "server": plan.name,
            "next": "Restart LM Studio to use it in LM Studio's chat (the orb uses local tools only).",
        }

    def _install_knowledge(
        self, plan: Plan, only_skills: bool = False
    ) -> dict[str, Any]:
        folder = self._download_repo(plan)
        inbox = self._inbox()
        copied = 0
        files = sorted(
            p
            for p in folder.rglob("*")
            if p.is_file() and p.suffix.casefold() in TEXT_TYPES
        )
        if only_skills:
            skill_dirs = {p.parent for p in files if p.name == "SKILL.md"}
            files = [
                p
                for p in files
                if p.parent in skill_dirs and p.suffix.casefold() in (".md", ".txt")
            ]
        files.sort(
            key=lambda p: (
                p.name.casefold() != "readme.md",
                "doc" not in str(p).casefold(),
                len(p.parts),
            )
        )
        for path in files[:MAX_KNOWLEDGE_FILES]:
            if path.stat().st_size > MAX_TEXT_FILE:
                continue
            rel = path.relative_to(folder).as_posix()
            name = _note_name(plan.name, rel)
            prefix = "Skill - " if only_skills else ""
            suffix = (
                path.suffix.casefold()
                if path.suffix.casefold() in (".md", ".txt", ".html", ".htm")
                else ".txt"
            )
            target = inbox / f"{prefix}{name}{suffix}"
            n = 2
            while target.exists():  # two files with the same name: keep both
                target = inbox / f"{prefix}{name}-{n}{suffix}"
                n += 1
            target.write_text(
                f"Source: {plan.source} ({rel})\n\n"
                + path.read_text(encoding="utf-8", errors="replace"),
                encoding="utf-8",
            )
            copied += 1
        imported = self._import_knowledge()
        shutil.rmtree(folder, ignore_errors=True)  # the text now lives in Obsidian
        return {
            "files_copied": copied,
            "notes_imported": imported,
            "next": "JARVIS finds it with knowledge_search (and every search checks it first).",
        }

    def _install_skills(self, plan: Plan) -> dict[str, Any]:
        said = self._jarvis_says("skills_list")
        if "skills" not in said:
            raise ValueError(
                "JARVIS did not answer, so his skills cannot be found. Try again in a moment."
            )
        if not said.get("folder"):  # JARVIS before 3.13: notes he searches
            return self._install_knowledge(plan, only_skills=True)
        mine, repo = Path(said["folder"]), self._download_repo(plan)
        added: list[str] = []
        had: list[str] = []
        too_big: list[str] = []
        try:
            every = [p for p in repo.rglob("*") if p.is_file()]
            for folder in skill_folders(p.relative_to(repo).as_posix() for p in every):
                source = repo / folder
                files = [p for p in every if p.is_relative_to(source)]
                main = next(
                    p
                    for p in files
                    if p.parent == source and p.name.casefold() == "skill.md"
                )
                name = skill_name(
                    main.read_text(encoding="utf-8", errors="replace"),
                    source.name if folder else plan.title.rpartition("/")[2],
                )
                files = [p for p in files if _in_a_skill(p.relative_to(source))]
                if name in added:  # the same skill twice in one pack
                    continue
                if not name or (mine / name).exists():
                    had.append(name or folder)
                elif (
                    len(files) > MAX_SKILL_FILES
                    or sum(p.stat().st_size for p in files) > MAX_SKILL_BYTES
                ):
                    too_big.append(name)
                else:
                    self._copy_skill(source, files, mine / name)
                    added.append(name)
        finally:
            shutil.rmtree(repo, ignore_errors=True)
        lines = []
        if added:
            lines.append(
                f"JARVIS has {len(added)} new skill{'s' * (len(added) > 1)}: {_some(sorted(added))}."
            )
        if had:
            lines.append(f"You already have {_some(had)}, so nothing changed there.")
        if too_big:
            lines.append(f"Too big for a skill, so left out: {_some(too_big)}.")
        if not added and not had:
            raise ValueError(" ".join(lines) or "There is no skill in it any more.")
        lines.append(
            "See them, try them or switch them off in JARVIS Custom Files > Skills."
        )
        return {"skills_added": sorted(added), "next": " ".join(lines)}

    @staticmethod
    def _copy_skill(source: Path, files: list[Path], target: Path) -> None:
        try:
            for path in files:
                to = target / path.relative_to(source)
                to.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, to)
        except OSError:
            shutil.rmtree(target, ignore_errors=True)  # whole, or not at all
            raise

    def _install_program(self, plan: Plan) -> dict[str, Any]:
        folder = self._download_repo(plan)
        inbox = self._inbox()
        docs = [
            p
            for p in folder.rglob("*")
            if p.is_file() and p.name.casefold().startswith("readme")
        ][:3]
        for p in docs:
            (inbox / f"{plan.name} - {p.stem}.md").write_text(
                f"Source: {plan.source}\nSaved program folder: {folder}\n\n"
                + p.read_text(encoding="utf-8", errors="replace"),
                encoding="utf-8",
            )
        return {
            "folder": str(folder),
            "notes_imported": self._import_knowledge(),
            "next": f"Saved in {folder}. It is not started; JARVIS knows what it does from its README.",
        }

    def _install_dataset(self, plan: Plan) -> dict[str, Any]:
        inbox = self._inbox()
        facts = plan.facts
        rows: list[dict[str, Any]] = []
        for offset in range(0, DATASET_ROWS, 100):
            self.installing[plan.id] = f"reading rows {offset + 1:,}+"
            url = (
                "https://datasets-server.huggingface.co/rows?dataset="
                f"{quote(facts['dataset'], safe='')}&config={quote(facts['config'])}&split={quote(facts['split'])}"
                f"&offset={offset}&length=100"
            )
            r = self._get(url)
            for attempt in range(
                2
            ):  # Hugging Face asks big readers to slow down now and then
                if r.status_code != 429:
                    break
                self.sleep(2 * (attempt + 1))
                r = self._get(url)
            r.raise_for_status()
            got = [x.get("row", {}) for x in r.json().get("rows", [])]
            rows += got
            if len(got) < 100:
                break
        files = 0
        for start in range(0, len(rows), ROWS_PER_NOTE):
            part = rows[start : start + ROWS_PER_NOTE]
            lines = [
                f"# {facts['dataset']} rows {start + 1}-{start + len(part)}",
                f"Source: {plan.source}",
                "",
            ]
            for n, row in enumerate(part, start + 1):
                text = " | ".join(
                    f"{k}: {v}"
                    for k, v in row.items()
                    if isinstance(v, str | int | float) and str(v).strip()
                )
                lines.append(f"{n}. {text[:4000]}")
            (inbox / f"{plan.name} rows {start + 1}.md").write_text(
                "\n".join(lines), encoding="utf-8"
            )
            files += 1
        return {
            "rows": len(rows),
            "files_copied": files,
            "notes_imported": self._import_knowledge(),
            "next": "JARVIS finds it with knowledge_search.",
        }

    # ---------- helpers ----------
    def _download_repo(self, plan: Plan) -> Path:
        url = plan.facts.get("zip")
        if not url:
            raise ValueError("Nothing to download for this link.")
        self.installing[plan.id] = "downloading"
        r = self._get(url)
        r.raise_for_status()
        if len(r.content) > MAX_ZIP_BYTES:
            raise ValueError("That repository is too big to download (over 200 MB).")
        target = self.home / "tools" / plan.name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        root = target.resolve()
        total = 0
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            members = z.infolist()
            if len(members) > 20000:
                raise ValueError("That repository has too many files.")
            for m in members:
                if m.is_dir():
                    continue
                inner = Path(
                    *Path(m.filename).parts[1:]
                )  # drop the "<repo>-<branch>/" top folder
                sub = plan.facts.get("subpath") or ""
                if sub:
                    if not inner.as_posix().startswith(sub + "/"):
                        continue
                    inner = Path(inner.as_posix()[len(sub) + 1 :])
                dest = (target / inner).resolve()
                if inner.is_absolute() or dest == root or not dest.is_relative_to(root):
                    continue  # a path that escapes the folder (or is the folder): never written
                total += m.file_size
                if total > MAX_UNZIPPED_BYTES:
                    raise ValueError("That repository unpacks to over 500 MB.")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(m))
        return target

    def _mcp_json(self) -> Path | None:
        """LM Studio's mcp.json, made empty when LM Studio is installed without one; None when
        LM Studio is not installed (its folder is not there)."""
        for path in self.mcp_paths:
            if path.is_file():
                return path
        for path in self.mcp_paths:
            if path.parent.is_dir():
                path.write_text('{"mcpServers": {}}', encoding="utf-8")
                return path
        return None

    def _add_to_mcp_json(self, name: str, entry: dict[str, Any]) -> Path:
        """Add a tool server to the Orb's own list, and to LM Studio's while it is installed."""
        from .toolbox import fcc_mcp_path, sync_mcp_lists, write_mcp_list

        own = self.fcc_mcp or fcc_mcp_path()
        path = self._mcp_json()
        if path is None:
            sync_mcp_lists(own, self.mcp_paths)
            servers = (
                json.loads(own.read_text(encoding="utf-8-sig"))["mcpServers"]
                if own.is_file()
                else {}
            )
            if (
                name in servers
                and servers[name] != entry
                and name in ("jarvis-clean-v3",)
            ):
                raise ValueError("That name is taken by JARVIS himself.")
            write_mcp_list(own, {**servers, name: entry})
            return own
        data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
        if not isinstance(data, dict):
            data = {}
        servers = data.setdefault("mcpServers", {})
        if not isinstance(servers, dict):
            raise ValueError(
                f"LM Studio's tool list ({path}) has a broken mcpServers section. "
                "Fix it in LM Studio (Program > Edit mcp.json) first; nothing was changed."
            )
        backup = path.with_name(f"mcp.backup-{time.strftime('%Y%m%d-%H%M%S')}.json")
        shutil.copy2(path, backup)
        if name in servers and servers[name] != entry and name in ("jarvis-clean-v3",):
            raise ValueError("That name is taken by JARVIS himself.")
        servers[name] = entry
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
        sync_mcp_lists(own, [path])  # the Orb's own list gets it too
        return path

    def _drop_from_mcp_lists(self, server: str) -> None:
        """Take a tool server out of LM Studio's list (while installed, with a backup) and the
        Orb's own list, so the next sync does not bring it back."""
        from .toolbox import fcc_mcp_path, write_mcp_list

        path = self._mcp_json()
        if path is not None:
            try:
                data = json.loads(path.read_text(encoding="utf-8-sig") or "{}")
            except ValueError:
                data = None
            servers = data.get("mcpServers") if isinstance(data, dict) else None
            if isinstance(servers, dict) and server in servers:
                shutil.copy2(
                    path,
                    path.with_name(f"mcp.backup-{time.strftime('%Y%m%d-%H%M%S')}.json"),
                )
                servers.pop(server, None)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
                tmp.replace(path)
        own = self.fcc_mcp or fcc_mcp_path()
        try:
            mine = json.loads(own.read_text(encoding="utf-8-sig"))["mcpServers"]
        except OSError, ValueError, KeyError, TypeError:
            return
        if isinstance(mine, dict) and server in mine:
            write_mcp_list(own, {k: v for k, v in mine.items() if k != server})

    def _jarvis_says(self, tool: str) -> dict[str, Any]:
        """What one of JARVIS's tools answers; empty when he gave no answer."""
        if self.jarvis is None:
            raise ValueError(
                "JARVIS is not connected, so his Knowledge Inbox and Skills folder cannot be found."
            )
        try:
            said = json.loads(self.jarvis(tool, {})).get("result")
        except ValueError, AttributeError:
            said = None
        return said if isinstance(said, dict) else {}

    def _inbox(self) -> Path:
        folder = self._jarvis_says("knowledge_inbox_folder").get("folder")
        if not folder:
            raise ValueError(
                "JARVIS did not say where his Knowledge Inbox is (update JARVIS to 3.9)."
            )
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _import_knowledge(self) -> int:
        total = 0
        for _ in range(
            DATASET_ROWS // ROWS_PER_NOTE // 25 + MAX_KNOWLEDGE_FILES // 25 + 2
        ):  # JARVIS imports 25 files per call: go round until nothing waits
            raw = self.jarvis("knowledge_import", {}) if self.jarvis else "{}"
            try:
                out = json.loads(raw).get("result", {})
            except ValueError, AttributeError:
                break
            total += sum(len(d.get("notes", [])) for d in out.get("imported", []))
            if not out.get("still_waiting"):
                break
        return total

    @property
    def _records_path(self) -> Path:
        return self.home / "addons.json"

    def installed(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self._records_path.read_text(encoding="utf-8-sig"))
        except OSError, ValueError:
            return []
        return (
            [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
        )

    def _unique_name(self, name: str, source: str) -> str:
        """Two different links with the same name (two "awesome-gamedev" repos) each keep their own entry."""
        taken = {r.get("name") for r in self.installed() if r.get("source") != source}
        unique, n = name, 2
        while unique in taken:
            unique = f"{name}-{n}"
            n += 1
        return unique

    def _record(self, plan: Plan, result: dict[str, Any]) -> None:
        records = [
            r
            for r in self.installed()
            if r.get("name") != plan.name and r.get("source") != plan.source
        ]
        records.append(
            {
                "name": plan.name,
                "kind": plan.kind,
                "title": plan.title,
                "source": plan.source,
                "installed": time.strftime("%Y-%m-%d %H:%M"),
                "server": result.get("server", ""),
                "folder": result.get("folder", ""),
            }
        )
        self.home.mkdir(parents=True, exist_ok=True)
        self._records_path.write_text(json.dumps(records, indent=1), encoding="utf-8")

    def install_many(self, plan_ids: list[str]) -> list[dict[str, Any]]:
        """Install several, one after another; one failing does not stop the rest."""
        out = []
        for plan_id in plan_ids:
            plan = self._plans.get(plan_id)
            try:
                out.append({"plan_id": plan_id, "ok": True, **self.install(plan_id)})
            except Exception as exc:
                out.append(
                    {
                        "plan_id": plan_id,
                        "ok": False,
                        "title": plan.title if plan else plan_id,
                        "error": str(exc)[:300],
                    }
                )
        return out

    def update_all(self) -> list[dict[str, Any]]:
        """Fetch every link added before again, so JARVIS has the newest version of each."""
        out = []
        for record in self.installed():
            if record.get("kind") == "skills":
                continue  # his own by now: he may have changed one, or deleted it
            try:
                plan = self.check(record["source"])
                out.append(
                    {
                        "title": record.get("title", ""),
                        "ok": True,
                        **self.install(plan["plan_id"]),
                    }
                )
            except Exception as exc:
                out.append(
                    {
                        "title": record.get("title", ""),
                        "ok": False,
                        "error": str(exc)[:300],
                    }
                )
        return out

    def remove(self, name: str) -> dict[str, Any]:
        records = self.installed()
        record = next((r for r in records if r.get("name") == name), None)
        if record is None:
            raise ValueError(f"Nothing called {name!r} was added from a link.")
        if record.get("server"):
            self._drop_from_mcp_lists(str(record["server"]))
            if self.on_change is not None:
                self.on_change()
        folder = record.get("folder")
        if folder and Path(folder).resolve().is_relative_to(
            (self.home / "tools").resolve()
        ):
            shutil.rmtree(folder, ignore_errors=True)
        self._records_path.write_text(
            json.dumps([r for r in records if r is not record], indent=1),
            encoding="utf-8",
        )
        return {
            "removed": name,
            "note": "Its skills stay. Delete the ones you don't want in JARVIS Custom Files > Skills."
            if record.get("kind") == "skills"
            else "Notes it added to JARVIS's Knowledge stay in Obsidian (delete them there if you like).",
        }
