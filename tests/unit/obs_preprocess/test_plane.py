#
# Copyright 2016 University of Melbourne.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
import itertools

import numpy as np
import pytest
from scipy.optimize import OptimizeResult
from scipy.spatial import QhullError

from openmethane.obs_preprocess import plane
from openmethane.obs_preprocess.plane import IntersectionVolumeError, Plane, Polyhedron


def test_plane():
    poly_corners = [[0.0, 0.0, -3.0], [1.0, 1.0, 3.0]]
    poly_vertices = np.array(list(itertools.product(*zip(poly_corners[0], poly_corners[1]))))
    faces = [
        Plane.from_points(poly_vertices[face])
        for face in [[0, 2, 1], [4, 0, 5], [6, 4, 7], [2, 6, 3]]
    ]
    poly = Polyhedron(faces)

    assert poly.isInside([0.5, 0.5, 0.5])
    assert not poly.isInside([0.5, 1.5, 0.5])
    assert not poly.isInside([0.5, 1.5, 3.5])

    # Prism entirely inside the tube
    assert np.isclose(poly.intersectionPrismVolume([[0.1, 0.1, 0.1], [0.5, 0.5, 0.5]]), 0.064)
    # Prism overlapping two faces of the tube: [0, 0.5] x [0, 0.5] x [-0.1, 0.5]
    assert np.isclose(poly.intersectionPrismVolume([[-0.1, -0.1, -0.1], [0.5, 0.5, 0.5]]), 0.15)
    # Prism entirely outside the tube
    assert poly.intersectionPrismVolume([[2.0, 2.0, 0.0], [3.0, 3.0, 1.0]]) == 0.0


def test_slanted_face_overlap_is_exact():
    """A cell cut diagonally by a beam face gets exactly its covered volume."""
    # Keep the points with x + y <= 1
    poly = Polyhedron([Plane(np.array([-1.0, -1.0, 0.0]) / np.sqrt(2.0), [1.0, 0.0, 0.0])])

    assert np.isclose(poly.intersectionPrismVolume([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]]), 0.5)
    # Same geometry at grid scale (metres), so 10 km x 10 km x 500 m
    scale = np.array([1e4, 1e4, 5e2])
    poly_m = Polyhedron([Plane(np.array([-1.0, -1.0, 0.0]) / np.sqrt(2.0), [1e4, 0.0, 0.0])])
    volume = poly_m.intersectionPrismVolume([[0.0, 0.0, 0.0], scale])
    assert np.isclose(volume, 0.5 * scale.prod(), rtol=1e-9)
    # Only a corner of the cell is covered: x + y <= 1 over [0.4, 0.8]^2 is
    # a triangle with legs 0.2
    corner = poly.intersectionPrismVolume([[0.4, 0.4, 0.0], [0.8, 0.8, 1.0]])
    assert np.isclose(corner, 0.2**2 / 2)


def test_overlap_is_reproducible():
    """Repeated calls give identical volumes (issue #341)."""
    poly = Polyhedron([Plane(np.array([-1.0, -2.0, 0.3]) / np.sqrt(5.09), [1.0, 0.2, 0.0])])
    corners = [[0.1, 0.0, 0.0], [0.9, 0.7, 0.5]]

    volumes = {poly.intersectionPrismVolume(corners) for _ in range(5)}
    assert len(volumes) == 1


def wedge():
    """The wedge y - x >= 1, -y - x >= 1, which lies at x <= -1."""
    return Polyhedron(
        [
            Plane(np.array([-1.0, 1.0, 0.0]) / np.sqrt(2.0), [-2.0, -1.0, 0.0]),
            Plane(np.array([-1.0, -1.0, 0.0]) / np.sqrt(2.0), [-2.0, 1.0, 0.0]),
        ]
    )


def test_cell_beside_a_corner_has_no_overlap():
    """A cell partly inside each face, but not inside both at once, gets 0."""
    # Corners of the cell are inside each face separately, so the cell isn't
    # skipped before the exact calculation, which then finds no overlap
    assert wedge().intersectionPrismVolume([[-0.8, -0.8, 0.0], [0.8, 0.8, 1.0]]) == 0.0


def test_qhull_failure_on_a_sliver_counts_as_no_overlap(monkeypatch):
    def fail(*args, **kwargs):
        raise QhullError("precision")

    monkeypatch.setattr(plane, "HalfspaceIntersection", fail)
    # x + y <= 1 cuts a corner 1e-7 deep (relative to the cell) off the cell
    poly = Polyhedron([Plane(np.array([-1.0, -1.0, 0.0]) / np.sqrt(2.0), [1.0, 0.0, 0.0])])
    corners = [[0.5 - 1e-7, 0.5 - 1e-7, 0.0], [1.5, 1.5, 1.0]]

    assert poly.intersectionPrismVolume(corners) == 0.0


def test_qhull_failure_on_a_real_overlap_raises(monkeypatch):
    def fail(*args, **kwargs):
        raise QhullError("precision")

    monkeypatch.setattr(plane, "HalfspaceIntersection", fail)
    poly = Polyhedron([Plane(np.array([-1.0, -1.0, 0.0]) / np.sqrt(2.0), [1.0, 0.0, 0.0])])

    with pytest.raises(IntersectionVolumeError, match="depth"):
        poly.intersectionPrismVolume([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])


def test_linprog_failure_raises(monkeypatch):
    monkeypatch.setattr(
        plane,
        "linprog",
        lambda *args, **kwargs: OptimizeResult(status=4, message="Numerical difficulties"),
    )
    poly = Polyhedron([Plane(np.array([-1.0, -1.0, 0.0]) / np.sqrt(2.0), [1.0, 0.0, 0.0])])

    with pytest.raises(IntersectionVolumeError, match="Numerical difficulties"):
        poly.intersectionPrismVolume([[0.0, 0.0, 0.0], [1.0, 1.0, 1.0]])
