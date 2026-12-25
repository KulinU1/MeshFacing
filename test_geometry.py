"""Check the compiled ray caster and a representative local scale rule."""
import numpy as np
from engine import ray
from size_model import match, recommend

if __name__ == "__main__":
    points = np.array([[0, -.3, -.3], [0, .3, -.3], [0, 0, .3]], np.float32)
    faces = np.array([[0, 1, 2]], np.int32)
    depth, ids, _ = ray(points, faces, 0, w=31)
    assert ids[15, 15] == 0 and ids[0, 0] == -1
    assert np.isclose(depth[15, 15], 0)
    chair = match("chair")
    assert recommend([50, 50, 85], chair)[0] == 1
    assert recommend([500, 500, 850], chair)[0] == .1
    print("PASS ray hit, miss and scale")
