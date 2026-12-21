"""Cross-check the local inventory, human register and simulator task evidence."""
from pathlib import Path
import re

import yaml

STATES = {"BACKLOG", "READY", "IN_PROGRESS", "BLOCKED", "BLOCKED-STAKEHOLDER",
          "REVIEW", "DONE", "STOP-LINE"}


def require(value, message):
    if not value:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"duplicate key {key}")
        result[key] = value
    return result


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        return unique(self.construct_pairs(node, deep=deep))


def read_yaml(path):
    return yaml.load(path.read_text(), Loader=StrictLoader)


def rows(text, prefix):
    for line in text.splitlines():
        if line.startswith("| " + prefix):
            yield [field.strip() for field in line.strip("|").split("|")]


def interfaces(text, width, blockers):
    pairs = []
    for row in rows(text, "EXT-"):
        require(len(row) == width and all(row), f"incomplete interface {row[0]}")
        for name in row[0].split(", "):
            pairs.append((name, frozenset(row[blockers].split(", "))))
    return unique(pairs)


def check_register(root, prog, unknowns, plan):
    require((prog["current_phase"], prog["environment_ceiling"]) == ("SIMULATOR_ONLY", "SIM"),
            "unexpected simulator phase or environment ceiling")
    projects = prog["projects"]
    epics = {f"{pid}-E{i:02d}" for pid, project in projects.items()
             for i in range(1, len(project["epics"]) + 1)}
    known = unique((item["id"], item) for item in unknowns)
    require({f"U-{i:03d}" for i in range(1, 11)} <= known.keys(), "missing stakeholder gate")
    for gate, item in known.items():
        require(re.fullmatch(r"U-[0-9]{3}", gate) and item["status"] in ("OPEN", "RECEIVED", "CLEARED"),
                f"{gate}: invalid stakeholder gate")
        for field in ("owner", "missing", "default_behavior"):
            require(isinstance(item.get(field), str) and item[field].strip(), f"{gate}: missing {field}")
        require(isinstance(item["blocks"], list) and item["blocks"], f"{gate}: no blocked work")
        for target in item["blocks"]:
            require(target in projects or target.removesuffix("-production") in epics,
                    f"{gate}: unknown project or epic {target}")
            # U-001 covers the licensed native feed. M3 uses only simulator events.
            if target in epics and (gate, target) != ("U-001", "P04-E01"):
                require(target in plan and gate in plan[target][2], f"{target}: missing {gate} in plan")
    for epic, (_, _, blockers, _) in plan.items():
        require(epic in epics and set(blockers) <= known.keys(), f"{epic}: unknown epic or gate")

    docs = root / "docs/architecture"
    context = (docs / "context-map.md").read_text()
    gaps = unique((row[0], row) for row in rows(context, "GAP-"))
    mapping = interfaces(context, 7, 5)
    require(mapping and mapping == interfaces((docs / "baseline-inventory.md").read_text(), 3, 2),
            "inventory and context map disagree on interfaces or blockers")
    for name, blockers in mapping.items():
        require(re.fullmatch(r"EXT-[0-9]{2}", name) and blockers <= known.keys() | gaps.keys(),
                f"{name}: unknown interface or blocker")


def check_ledger(root, tasks, recorded, expected):
    require(recorded == expected, "missing tasks or incorrect phase or ceiling in status.json")
    for task in tasks:
        key = task["task_id"]
        record = recorded["tasks"][key]
        status, evidence = record["status"], record["evidence"]
        require(status in STATES and isinstance(evidence, list), f"{key}: malformed task record")
        if task["unknowns"]:
            require(status in ("BLOCKED-STAKEHOLDER", "STOP-LINE"), f"{key}: unresolved stakeholder hold")
        if status in ("REVIEW", "DONE", "STOP-LINE"):
            require(evidence, f"{key}: evidence required")
        for entry in evidence:
            path = Path(entry)
            target = root.joinpath(path).resolve()
            require(not path.is_absolute() and root in target.parents and target.exists()
                    and (target.relative_to(root).parts[0] not in {"build", ".git"}),
                    f"{key}: invalid evidence {entry}")
