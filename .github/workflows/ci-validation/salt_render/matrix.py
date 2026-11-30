"""Combinations of product version, role and OS rendered by the Salt render diff.

They are defined in matrix.yaml next to this file.
"""
from collections import namedtuple
from pathlib import Path

import yaml

MATRIX_FILE = Path(__file__).resolve().parent / "matrix.yaml"

REQUIRED_OS_KEYS = ("os", "os_family", "osfullname", "osrelease", "oscodename")
OPTIONAL_OS_KEYS = {"cpuarch": "x86_64", "transactional": False, "selinux": False, "osfinger": None}


def _os_profile(name, profile):
    """Complete an OS profile with the defaults and the grains derived from osrelease."""
    missing = [key for key in REQUIRED_OS_KEYS if key not in profile]
    if missing:
        raise ValueError(f"OS profile {name}: missing {', '.join(missing)}")
    unknown = set(profile) - set(REQUIRED_OS_KEYS) - set(OPTIONAL_OS_KEYS)
    if unknown:
        raise ValueError(f"OS profile {name}: unknown keys {', '.join(sorted(unknown))}")
    if not isinstance(profile["osrelease"], str):
        # YAML reads 15.7 as a number, and 16.0 as 16
        raise ValueError(f"OS profile {name}: osrelease must be a string, quote it")

    complete = {**OPTIONAL_OS_KEYS, **profile}
    parts = [int(part) for part in complete["osrelease"].split(".")]
    complete["osmajorrelease"] = parts[0]
    complete["osrelease_info"] = parts
    complete["osarch"] = "amd64" if complete["os_family"] == "Debian" else complete["cpuarch"]
    # Like Salt: the full release on Ubuntu, the major release elsewhere
    if not complete["osfinger"]:
        release = complete["osrelease"] if complete["os"] == "Ubuntu" else complete["osmajorrelease"]
        complete["osfinger"] = f"{complete['osfullname']}-{release}"
    complete["selinux"] = ({"enabled": True, "enforced": "Enforcing"} if complete["selinux"]
                           else {"enabled": False, "enforced": "Disabled"})
    return complete


def load(path=MATRIX_FILE):
    """Read and validate a matrix file, return its content with the OS profiles completed."""
    data = yaml.safe_load(Path(path).read_text())
    os_profiles = {name: _os_profile(name, profile) for name, profile in data["os_profiles"].items()}
    roles = {}
    for role, os_names in data["roles"].items():
        roles[role] = list(os_profiles) if os_names == "all" else list(os_names)
        unknown = [os_name for os_name in roles[role] if os_name not in os_profiles]
        if unknown:
            raise ValueError(f"Role {role}: unknown OS profiles {', '.join(unknown)}")
        if role not in data["role_grains"]:
            raise ValueError(f"Role {role}: missing in role_grains")
    return {**data, "os_profiles": os_profiles, "roles": roles}


_MATRIX = load()
PRODUCT_VERSIONS = _MATRIX["product_versions"]
OS_PROFILES = _MATRIX["os_profiles"]
ROLES = _MATRIX["roles"]
COMMON_GRAINS = _MATRIX["common_grains"]
ROLE_GRAINS = _MATRIX["role_grains"]


class Combination(namedtuple("Combination", ["product_version", "role", "os"])):
    __slots__ = ()

    @property
    def path(self):
        return f"{self.product_version}/{self.role}/{self.os}"


def combinations():
    return [
        Combination(pv, role, os_name)
        for pv in PRODUCT_VERSIONS
        for role, os_names in ROLES.items()
        for os_name in os_names
    ]


def grains_for(combo):
    return {
        **COMMON_GRAINS,
        **ROLE_GRAINS[combo.role],
        **OS_PROFILES[combo.os],
        "hostname": f"sumaform-test-{combo.role.replace('_', '-')}",
        # Salt computes it from the system rendering the states otherwise
        "fqdn": f"sumaform-test-{combo.role.replace('_', '-')}.{COMMON_GRAINS['domain']}",
        "product_version": combo.product_version,
        # A matrix role is a Salt role, unless its grains set "roles" (e.g. evil_minion)
        "roles": ROLE_GRAINS[combo.role].get("roles", [combo.role]),
    }
