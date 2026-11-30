from copy import deepcopy

from bench.run_spatial_simulation import load_cases, replay
from bench.spatial_oracle import verify
from bench.spatial_simulation import World


def test_spatial_reset_and_oracle_rejects_tampered_transition():
    case = load_cases()["development"][0]
    verdict, trace = replay(case, "predictor")
    assert verdict["verified"] and not verdict["collisions"]
    tampered = deepcopy(trace)
    tampered[-1]["after"]["position"] = (1, 1)
    assert not verify(case, tampered)["verified"]
    world = World(case)
    original = world.observe()
    world.step(("move", "east"))
    assert world.reset() == original
