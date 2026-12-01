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


def test_exploration_looks_around_a_wall_beyond_the_view_radius():
    case = next(case for case in load_cases()["reserved"] if case.name == "wall-bend")
    previous, _ = replay(case, "predictor")
    improved, trace = replay(case, "exploration")

    assert not previous["verified"]
    assert improved["verified"] and improved["collisions"] == 0
    assert previous["reset_verified"] and improved["reset_verified"]
    assert trace[-1]["after"]["position"] == case.goal
    assert len(trace) < case.horizon
