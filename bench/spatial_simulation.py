"""Simulateur spatial symbolique et déterministe, sans accès aux périphériques."""

from dataclasses import dataclass

VERSION = "spatial-grid.v1"
MOVES = {"north": (0, -1), "south": (0, 1), "west": (-1, 0), "east": (1, 0)}
Point = tuple[int, int]


def add(point: Point, delta: Point) -> Point:
    return point[0] + delta[0], point[1] + delta[1]


@dataclass(frozen=True)
class Scenario:
    name: str
    family: str
    width: int
    height: int
    start: Point
    goal: Point
    walls: tuple[Point, ...] = ()
    objects: tuple[tuple[str, str, Point], ...] = ()
    target: str | None = None
    closure: tuple[int, Point] | None = None
    occluded_until: int = 0
    radius: int = 2
    horizon: int = 30

    def in_bounds(self, point: Point) -> bool:
        return 0 <= point[0] < self.width and 0 <= point[1] < self.height


class World:
    def __init__(self, scenario: Scenario):
        self.scenario = scenario
        self.reset()

    def reset(self):
        self.position = self.scenario.start
        self.walls = set(self.scenario.walls)
        self.objects = {key: location for key, _, location in self.scenario.objects}
        self.carried = None
        self.tick = self.collisions = 0
        self.clarified = False
        return self.observe()

    def observe(self) -> dict:
        x, y = self.position
        radius = self.scenario.radius
        locations = [(dx, dy) for dy in range(-radius, radius + 1) for dx in range(-radius, radius + 1)]
        cells = []
        for dx, dy in locations:
            point = x + dx, y + dy
            if not self.scenario.in_bounds(point) or point in self.walls:
                state = "wall"
            else:
                state = "free"
            cells.append((dx, dy, state))
        visible = []
        labels = {key: label for key, label, _ in self.scenario.objects}
        for key, location in sorted(self.objects.items()):
            if location is None or (key == self.scenario.target and self.tick < self.scenario.occluded_until):
                continue
            dx, dy = location[0] - x, location[1] - y
            if max(abs(dx), abs(dy)) <= radius:
                visible.append((labels[key], dx, dy))
        return {"schema": VERSION, "tick": self.tick, "position": self.position, "cells": cells,
                "objects": visible, "carrying": self.carried is not None}

    def snapshot(self) -> dict:
        return {"position": self.position, "walls": tuple(sorted(self.walls)), "objects": self.objects.copy(),
                "carried": self.carried, "tick": self.tick, "collisions": self.collisions, "clarified": self.clarified}

    def step(self, action: tuple[str, str | None]) -> dict:
        verb, detail = action
        previous = self.snapshot()
        if verb == "move":
            point = add(self.position, MOVES[detail])
            if not self.scenario.in_bounds(point) or point in self.walls:
                self.collisions += 1
            else:
                self.position = point
        elif verb == "pick":
            available = [key for key, label, _ in self.scenario.objects
                         if label == detail and self.objects[key] == self.position
                         and (key != self.scenario.target or self.tick >= self.scenario.occluded_until)]
            if len(available) == 1 and self.carried is None:
                self.carried = available[0]
                self.objects[self.carried] = None
        elif verb == "drop" and self.carried is not None:
            self.objects[self.carried] = self.position
            self.carried = None
        elif verb == "clarify":
            self.clarified = True
        elif verb not in {"drop", "wait"}:
            raise ValueError("Action spatiale inconnue.")
        self.tick += 1
        if self.scenario.closure is not None:
            tick, point = self.scenario.closure
            if self.tick == tick and self.position != point:
                self.walls.add(point)
        return {"schema": VERSION, "action": action, "before": previous, "after": self.snapshot()}
