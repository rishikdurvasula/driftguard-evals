"""Authenticated inputs for protocol v1. Labels are loaded by the scorer."""

from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, TypeAdapter, model_validator

from driftguard_evals.adapters import Scenario
from driftguard_evals.diagnosis.evidence import Intervention
from driftguard_evals.memory.records import MemoryEpisode
from driftguard_evals.repair.records import RepairCandidate
from driftguard_evals.schemas import DriftGuardModel, Payload
from driftguard_evals.tracing.snapshots import state_fingerprint

PROTOCOL = "8bc951a18f71935f4f7f53b7912297101caa3503dbc2348469acf939230dc0bd"
Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Opaque = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
Domain = Literal["payments", "inventory"]
STRATA = {"unchanged": 2, "stateful": 2, "multiple_memory": 1, "memory_independent": 1}


class SealedFile(DriftGuardModel):
    path: str
    sha256: Digest

    @model_validator(mode="after")
    def relative(self):
        if (
            Path(self.path).is_absolute()
            or ".." in Path(self.path).parts
            or not Path(self.path).name
        ):
            raise ValueError("Evaluation input paths must be relative to the bundle.")
        return self

    def read(self, root: Path) -> bytes:
        target = (root / self.path).resolve()
        if not target.is_relative_to(root.resolve()):
            raise ValueError("Sealed input path escapes its bundle.")
        data = target.read_bytes()
        if sha256(data).hexdigest() != self.sha256:
            raise ValueError(f"Sealed input hash mismatch for {target.name}.")
        return data


class CaseInput(DriftGuardModel):
    scenario_id: Opaque
    environment: Domain
    instruction: str
    starting_state: Payload
    baseline_profile: Payload
    drifted_profile: Payload

    def bind(self, grade: "Grade") -> Scenario:
        return Scenario(
            **self.model_dump(),
            baseline_expected=grade.baseline,
            drifted_expected=grade.drifted,
        )


class Grade(DriftGuardModel):
    baseline: Payload
    drifted: Payload


class BehaviorGroup(DriftGuardModel):
    group_id: Opaque
    case: CaseInput
    stratum: Literal["unchanged", "stateful", "multiple_memory", "memory_independent"]
    drift_family: str
    links: tuple[str, ...] = Field(min_length=1)
    memories: tuple[MemoryEpisode, ...] = ()
    tool: str
    diagnose: bool = False
    replacement: Intervention | None = None


class Oracle(DriftGuardModel):
    regression: bool | None = None
    implicated: tuple[UUID, ...] = ()
    beneficial: tuple[UUID, ...] = ()
    memory_remedy: bool | None = None


class Preservation(DriftGuardModel):
    case: CaseInput
    grade: Grade


class RepairFamily(DriftGuardModel):
    group_id: Opaque
    links: tuple[str, ...] = Field(min_length=1)
    source: CaseInput
    related: CaseInput
    memories: tuple[MemoryEpisode, ...]
    candidates: tuple[RepairCandidate, ...] = Field(max_length=2)
    preservation: SealedFile
    preservation_case_id: Opaque
    preservation_signature: Digest


class Catalog(DriftGuardModel):
    behavior: tuple[BehaviorGroup, ...]
    excluded_links: tuple[str, ...]
    excluded_episodes: tuple[MemoryEpisode, ...] = ()
    excluded_signatures: tuple[Digest, ...] = ()


class Seal(DriftGuardModel):
    protocol_sha256: Digest
    code_sha256: Digest
    kind: Literal["scripted", "live"]
    catalog: SealedFile
    candidates: SealedFile
    grades: SealedFile
    oracle: SealedFile
    scripts: SealedFile | None = None


def code_digest() -> str:
    root = Path(__file__).resolve().parents[1]
    return state_fingerprint(
        {
            str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*.py"))
        }
    )


def load_bundle(root: Path, digest: str, *, scripted: bool):
    data = SealedFile(path="seal.json", sha256=digest).read(root)
    seal = Seal.model_validate_json(data)
    if seal.protocol_sha256 != PROTOCOL or seal.code_sha256 != code_digest():
        raise ValueError("Evaluation protocol or code hash mismatch.")
    if scripted != (seal.kind == "scripted") or scripted != (seal.scripts is not None):
        raise ValueError("Evaluation mode does not match the sealed bundle.")
    catalog = Catalog.model_validate_json(seal.catalog.read(root))
    repairs = TypeAdapter(tuple[RepairFamily, ...]).validate_json(
        seal.candidates.read(root)
    )
    grades = TypeAdapter(dict[Opaque, Grade]).validate_json(seal.grades.read(root))
    validate_groups(catalog, repairs)
    ids = {g.case.scenario_id for g in catalog.behavior}
    ids.update(case.scenario_id for f in repairs for case in (f.source, f.related))
    if set(grades) != ids:
        raise ValueError("The grader must cover exactly the released cases.")
    return seal, catalog, repairs, grades


def signature(case: CaseInput) -> str:
    return state_fingerprint([case.environment, case.instruction, case.starting_state])


def links(declared, memories):
    return {f"link:{value}" for value in declared} | {
        value
        for e in memories
        for value in (
            f"id:{e.memory_id}",
            "text:" + " ".join(e.content.casefold().split()),
        )
    }


def validate_groups(catalog: Catalog, repairs: tuple[RepairFamily, ...]) -> None:
    seen = links(catalog.excluded_links, catalog.excluded_episodes)
    signatures = set(catalog.excluded_signatures)
    group_ids = set()
    ids = set()
    domains = ("payments", "inventory")
    for domain in domains:
        if (
            sum(g.diagnose for g in catalog.behavior if g.case.environment == domain)
            > 3
        ):
            raise ValueError("Too many nominated diagnosis groups in a domain.")
        if sum(f.source.environment == domain for f in repairs) > 2:
            raise ValueError("Too many repair families in a domain.")
    for group in (*catalog.behavior, *repairs):
        if group.group_id in group_ids:
            raise ValueError("Duplicate sealed group identifier.")
        group_ids.add(group.group_id)
        current = links(group.links, group.memories)
        if current & seen:
            raise ValueError("Scenario groups overlap by lineage or memory.")
        seen.update(current)
        if len({e.memory_id for e in group.memories}) != len(group.memories):
            raise ValueError("Duplicate memory identity.")
        if isinstance(group, RepairFamily):
            if group.source.environment != group.related.environment:
                raise ValueError("Repair source and related domains differ.")
            task_ids = (
                group.source.scenario_id,
                group.related.scenario_id,
                group.preservation_case_id,
            )
            task_sigs = (
                signature(group.source),
                signature(group.related),
                group.preservation_signature,
            )
            supplied = {e.memory_id: e for e in group.memories}
            if len({c.candidate_id for c in group.candidates}) != len(
                group.candidates
            ) or any(
                supplied.get(e.original.memory_id) != e.original
                for c in group.candidates
                for e in c.edits
            ):
                raise ValueError("Frozen repair candidates conflict with their corpus.")
        else:
            task_ids = (group.case.scenario_id,)
            task_sigs = (signature(group.case),)
            if (
                group.stratum == "unchanged"
                and group.case.baseline_profile != group.case.drifted_profile
            ):
                raise ValueError("Unchanged group has different profiles.")
        if (
            len(set(task_ids)) != len(task_ids)
            or len(set(task_sigs)) != len(task_sigs)
            or ids.intersection(task_ids)
            or signatures.intersection(task_sigs)
        ):
            raise ValueError("Scenario partitions share a task or input signature.")
        ids.update(task_ids)
        signatures.update(task_sigs)


def select_behavior(catalog: Catalog) -> list[BehaviorGroup]:
    selected = []
    for domain in ("payments", "inventory"):
        for stratum, limit in STRATA.items():
            groups = sorted(
                (
                    g
                    for g in catalog.behavior
                    if g.case.environment == domain and g.stratum == stratum
                ),
                key=lambda g: g.group_id,
            )
            selected.extend(groups[:limit])
    if any(g.diagnose and g not in selected for g in catalog.behavior):
        raise ValueError(
            "A diagnosis nomination is outside the selected behavioral cohort."
        )
    return sorted(selected, key=lambda g: g.group_id)
