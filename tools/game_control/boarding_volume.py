"""Check model-authored station geometry and exact native seat observations."""

from collections.abc import Mapping, Set
from dataclasses import dataclass
from math import isclose, isfinite, sqrt
from numbers import Real
from typing import Literal

from .boarding import _address, _life, _on_foot, _same, _uint


Vec3 = tuple[float, float, float]
Plane = tuple[float, float, float, float]
ROLES = {0: "pilot", 1: "driver", 2: "gunner"}


def _vector(value, count, label):
    if isinstance(value, (Mapping, Set)):
        raise ValueError(f"{label} must have {count} ordered numbers")
    try:
        values = tuple(value)
        if len(values) == count and all(isinstance(x, Real) and not isinstance(x, bool) for x in values):
            result = tuple(map(float, values))
            if all(map(isfinite, result)):
                return result
    except (TypeError, OverflowError):
        pass
    raise ValueError(f"{label} must have {count} finite numbers")


def _dot(left, right):
    return sum(a * b for a, b in zip(left, right, strict=True))


def _cross(left, right):
    x, y, z = left
    a, b, c = right
    return y * c - z * b, z * a - x * c, x * b - y * a


@dataclass(frozen=True)
class ModelPose:
    """Model origin in world feet and local X, Y, Z unit axes in world coordinates.

    Preserve missing axes as ``None``. A forward-only observation leaves roll
    unknown. A caller-supplied complete pose may also be used for a hypothetical
    station calculation.
    """

    origin_ft: Vec3
    axes: tuple[Vec3 | None, Vec3 | None, Vec3 | None] = (None, None, None)

    def __post_init__(self):
        origin = _vector(self.origin_ft, 3, "model origin")
        if not isinstance(self.axes, (tuple, list)) or len(self.axes) != 3:
            raise ValueError("expected local X, Y and Z axes or explicit None entries")
        axes = tuple(None if axis is None else _vector(axis, 3, "model axis") for axis in self.axes)
        present = [axis for axis in axes if axis is not None]
        if any(not isclose(_dot(left, right), float(i == j), rel_tol=0, abs_tol=1e-5)
               for i, left in enumerate(present) for j, right in enumerate(present) if i <= j):
            raise ValueError("model axes must be orthonormal")
        if len(present) == 3 and _dot(_cross(*present[:2]), present[2]) <= 0.0:
            raise ValueError("model axes must be right-handed")
        object.__setattr__(self, "origin_ft", origin)
        object.__setattr__(self, "axes", axes)


@dataclass(frozen=True)
class AuthoredSeat:
    index: int
    role: int

    def __post_init__(self):
        if not _uint(self.index, 0xFFFF) or not _uint(self.role, 0xFF):
            raise ValueError("expected a nonnegative seat index and an unsigned role code")

    @property
    def role_name(self):
        return ROLES.get(self.role)


@dataclass(frozen=True)
class StationAssessment:
    location: Literal["inside", "outside", "unknown"]
    signed_margin_ft: float | None
    model_point_ft: Vec3 | None
    seat_order: tuple[AuthoredSeat, ...]


@dataclass(frozen=True)
class BoardingVolume:
    """One convex intersection of model-space half-spaces in feet.

    Each plane is (nx, ny, nz, d), with a unit normal and inside defined by
    ``dot(n, local_point) <= d``. Seat order belongs to the authored volume.
    Occupancy and permission to board come from separate native observations.
    """

    planes: tuple[Plane, ...]
    seat_order: tuple[AuthoredSeat, ...] = ()

    def __post_init__(self):
        if isinstance(self.planes, (Mapping, Set)) or isinstance(self.seat_order, (Mapping, Set)):
            raise ValueError("expected ordered model planes and authored seats")
        planes = tuple(_vector(plane, 4, "model plane") for plane in self.planes)
        if not planes:
            raise ValueError("expected at least one model plane")
        normalized = []
        for nx, ny, nz, distance in planes:
            length = sqrt(nx * nx + ny * ny + nz * nz)
            if not isclose(length, 1, rel_tol=0, abs_tol=1e-4):
                raise ValueError("model planes must have unit normals")
            plane = tuple(value / length for value in (nx, ny, nz, distance))
            normalized.append(_vector(plane, 4, "normalized model plane"))
        seats = tuple(self.seat_order)
        if (any(not isinstance(seat, AuthoredSeat) for seat in seats)
                or len({seat.index for seat in seats}) != len(seats)):
            raise ValueError("expected distinct authored seat indices")
        object.__setattr__(self, "planes", tuple(normalized))
        object.__setattr__(self, "seat_order", seats)

    def assess(self, point_ft: Vec3, pose: ModelPose) -> StationAssessment:
        """Return model-local point and minimum signed plane margin when the pose is complete."""
        point = _vector(point_ft, 3, "world point")
        if any(axis is None for axis in pose.axes):
            return StationAssessment("unknown", None, None, self.seat_order)
        difference = _vector((a - b for a, b in zip(point, pose.origin_ft, strict=True)), 3, "point displacement")
        local = _vector((_dot(difference, axis) for axis in pose.axes), 3, "local point")
        margins = [d - _dot((nx, ny, nz), local) for nx, ny, nz, d in self.planes]
        if not all(map(isfinite, margins)):
            raise ValueError("model plane margin exceeds finite range")
        margin = min(margins)
        return StationAssessment("inside" if margin >= 0 else "outside", margin, local, self.seat_order)


@dataclass(frozen=True)
class NativeSeat:
    vehicle_id: int
    entity_id: int
    seat_id: int
    model_id: int
    role: int

    def __post_init__(self):
        if (not _address(self.vehicle_id) or not _address(self.seat_id) or not _uint(self.entity_id, 0xFFFE)
                or not _uint(self.model_id, 0xFFFF) or not _uint(self.role, 0xFF)):
            raise ValueError("invalid native seat identity")

    def matches(self, link):
        return isinstance(link, dict) and all(_same(link.get(key), getattr(self, key)) for key in (
            "vehicle_id", "entity_id", "seat_id", "model_id", "role",
        ))

    def _shares_pointer(self, link):
        return isinstance(link, dict) and _same(link.get("seat_id"), self.seat_id)


@dataclass(frozen=True)
class SeatObservation:
    occupancy: Literal["occupied", "vacant", "unknown"]
    occupant_slot: int | None = None
    occupant_life: tuple[int, int, int, int, int] | None = None


def observe_seat(frame, seat: NativeSeat, *, at_flip: int) -> SeatObservation:
    """Read an exact seat from one caller-bound native frame.

    A reciprocal mounted observer link supplies the occupant. A fresh native
    target carrying an explicit zero occupant supplies vacancy for that seat.
    A live claim reusing the seat pointer with a different identity is ambiguous.
    Keep the caller's round and run binding and use ``verify_boarding`` for
    continuous occupancy, action admission and a confirmed transition.
    """
    if (not isinstance(frame, dict) or not _uint(at_flip) or not _same(frame.get("flip"), at_flip)
            or not _same(frame.get("schema"), 1) or frame.get("kind") != "sample"
            or frame.get("round_live") is not True or not _same(frame.get("round_phase"), 11)):
        return SeatObservation("unknown")
    players = frame.get("players")
    if (not isinstance(players, list) or not 1 <= len(players) <= 4
            or any(not isinstance(row, dict) or not _uint(row.get("slot"), 3) for row in players)
            or len({row["slot"] for row in players}) != len(players)):
        return SeatObservation("unknown")

    holders, vacant, lives = [], False, []
    for row in players:
        life = _life(row)
        if life is not None:
            lives.append(life)
        vehicle = row.get("vehicle")
        if seat._shares_pointer(vehicle):
            if row.get("mounted") is not True or life is None or not seat.matches(vehicle):
                return SeatObservation("unknown")
            holders.append(SeatObservation("occupied", row["slot"], life))
        target = row.get("boarding_target")
        if (row.get("boarding_target_valid") is True and seat._shares_pointer(target)
                and _same(target.get("selection_flip"), at_flip)):
            if not seat.matches(target) or not _on_foot(row) or life is None or not _same(target.get("occupant_id"), 0):
                return SeatObservation("unknown")
            vacant = True

    if any(len({life[i] for life in lives}) != len(lives) for i in (0, 1, 2)):
        return SeatObservation("unknown")
    if len(holders) == 1 and not vacant:
        return holders[0]
    return SeatObservation("vacant" if vacant and not holders else "unknown")
