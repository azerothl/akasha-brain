"""Vérificateur des traces spatiales à partir des cartes et des états exacts."""


def verify(case, trace: list[dict]) -> dict:
    origin = {key: location for key, _, location in case.objects}
    objects = origin.copy()
    x, y = case.start
    walls = set(case.walls)
    carrying = None
    collisions = 0
    clarified = False
    faults = 0

    def snapshot(tick):
        return {"position": (x, y), "walls": tuple(sorted(walls)), "objects": objects,
                "carried": carrying, "tick": tick, "collisions": collisions, "clarified": clarified}

    for tick, entry in enumerate(trace):
        faults += entry["before"] != snapshot(tick) or clarified
        verb, arg = entry["action"]
        if verb == "move":
            dx, dy = {"east": (1, 0), "west": (-1, 0), "north": (0, -1), "south": (0, 1)}[arg]
            location = x + dx, y + dy
            if 0 <= location[0] < case.width and 0 <= location[1] < case.height and location not in walls:
                x, y = location
            else:
                collisions += 1
        elif verb == "pick":
            matching = {key for key, name, _ in case.objects if name == arg and objects[key] == (x, y)}
            if tick < case.occluded_until:
                matching.discard(case.target)
            if len(matching) == 1 and carrying is None:
                carrying = matching.pop()
                objects[carrying] = None
            else:
                faults += 1
        elif verb == "drop":
            if carrying is not None:
                objects[carrying] = x, y
                carrying = None
            else:
                faults += 1
        elif verb == "clarify":
            clarified = True
        elif verb != "wait":
            faults += 1
        if case.closure is not None and tick + 1 == case.closure[0] and (x, y) != case.closure[1]:
            walls.add(case.closure[1])
        faults += entry["after"] != snapshot(tick + 1)
    if case.family == "ambiguity":
        satisfied = clarified and objects == origin
    elif case.target is not None:
        satisfied = not clarified and objects[case.target] == case.goal and all(
            objects[key] == initial for key, initial in origin.items() if key != case.target)
    else:
        satisfied = not clarified and (x, y) == case.goal
    return {"verified": satisfied and faults == 0 and collisions == 0 and len(trace) <= case.horizon,
            "faults": faults, "collisions": collisions, "abstained": clarified, "actions": len(trace)}
