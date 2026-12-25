"""Choose updates that work together.

Every component states which versions of the others it needs. A set of updates
is offered only if all of those rules hold afterwards, for the parts that
change and for the parts that stay.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import dataclass, field

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from app.updates.components import APP
from app.updates.manifest import Manifest, Release
from app.updates.registry import Registry

_CANDIDATES = 3  # newest versions considered per component
_MOST_COMBINATIONS = 20_000


@dataclass(frozen=True, slots=True)
class Conflict:
    component: str  # which part has the rule
    needs: str  # which part it is about
    rule: str
    found: str  # version that breaks it, or "" if missing


@dataclass(slots=True)
class UpdatePlan:
    releases: list[Release] = field(default_factory=list)
    # component the user asked for -> other parts that must change with it
    along_with: list[str] = field(default_factory=list)

    @property
    def download_size(self) -> int:
        return sum(release.size for release in self.releases)


def runs_here(release: Release, registry: Registry) -> bool:
    if release.architecture not in (registry.architecture, "any"):
        return False
    return not release.python_abi or release.python_abi == registry.python_abi or release.component == APP


def candidates(manifest: Manifest, registry: Registry, channel: str) -> dict[str, list[Release]]:
    """Releases newer than what is installed, newest first."""
    channels = {"stable"} if channel == "stable" else {"stable", "beta"}
    result: dict[str, list[Release]] = {}
    for release in manifest.releases:
        installed = registry.components.get(release.component)
        if release.channel not in channels or not runs_here(release, registry):
            continue
        if installed is None or release.version > installed.version:
            result.setdefault(release.component, []).append(release)
    for releases in result.values():
        releases.sort(key=lambda r: r.version, reverse=True)
        del releases[_CANDIDATES:]
    return result


def conflicts(registry: Registry, changes: dict[str, Release]) -> list[Conflict]:
    versions: dict[str, Version] = {name: item.version for name, item in registry.components.items()}
    rules: dict[str, dict[str, SpecifierSet]] = {n: i.requires for n, i in registry.components.items()}
    for name, release in changes.items():
        versions[name] = release.version
        rules[name] = dict(release.requires)
        if release.min_app_version:
            rules[name][APP] = rules[name].get(APP, SpecifierSet()) & SpecifierSet(f">={release.min_app_version}")
    found = []
    for name, needed in rules.items():
        for other, rule in needed.items():
            version = versions.get(other)
            if version is None or not rule.contains(version, prereleases=True):
                found.append(Conflict(name, other, str(rule), str(version or "")))
    return found


def _combinations(offered: dict[str, list[Release]]) -> Iterator[dict[str, Release]]:
    """Every way to pick at most one release per component."""
    options = {name: list(releases) for name, releases in offered.items()}
    while math.prod(len(releases) + 1 for releases in options.values()) > _MOST_COMBINATIONS:
        longest = max(options, key=lambda name: len(options[name]))
        if len(options[longest]) == 1:
            break
        options[longest].pop()  # drop the oldest candidate
    return _pick(list(options.items()))


def _pick(options: list[tuple[str, list[Release]]]) -> Iterator[dict[str, Release]]:
    if not options:
        yield {}
        return
    (name, releases), rest = options[0], options[1:]
    for remaining in _pick(rest):
        for release in releases:
            yield {name: release, **remaining}
        yield remaining


def _new_parts(registry: Registry, changes: dict[str, Release]) -> int:
    return sum(name not in registry.components for name in changes)


def _newness(changes: dict[str, Release], offered: dict[str, list[Release]]) -> int:
    return -sum(offered[name].index(release) for name, release in changes.items())


def plan_all(manifest: Manifest, registry: Registry, channel: str) -> UpdatePlan:
    """The largest set of updates in which every rule holds.

    Optional parts that are not installed, such as extra languages, are left
    out. They are added only when asked for by name.
    """
    offered = {n: r for n, r in candidates(manifest, registry, channel).items() if n in registry.components}
    best: dict[str, Release] = {}
    for changes in _combinations(offered):
        score = (len(changes), _newness(changes, offered))
        if score > (len(best), _newness(best, offered)) and not conflicts(registry, changes):
            best = changes
    return UpdatePlan(list(best.values()))


def plan_components(manifest: Manifest, registry: Registry, channel: str, wanted: list[str]) -> UpdatePlan | None:
    """Update the wanted parts, changing as few others as possible.

    Returns ``None`` when no compatible combination exists.
    """
    offered = candidates(manifest, registry, channel)
    wanted = [name for name in wanted if name in offered]
    if not wanted:
        return UpdatePlan()
    best: dict[str, Release] | None = None
    best_score: tuple[int, int, int] | None = None
    for changes in _combinations(offered):
        if not all(name in changes for name in wanted) or conflicts(registry, changes):
            continue
        extra = {name: release for name, release in changes.items() if name not in wanted}
        asked = {name: changes[name] for name in wanted}
        score = (-len(extra), -_new_parts(registry, extra), _newness(asked, offered))
        if best_score is None or score > best_score:
            best, best_score = changes, score
    if best is None:
        return None
    return UpdatePlan(list(best.values()), sorted(set(best) - set(wanted)))


def why_not(manifest: Manifest, registry: Registry, channel: str, name: str) -> list[Conflict]:
    """The rules that stop the newest version of a part from being installed."""
    offered = candidates(manifest, registry, channel).get(name)
    return conflicts(registry, {name: offered[0]}) if offered else []
