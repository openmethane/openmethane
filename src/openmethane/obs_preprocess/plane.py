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
"""Routines for handling planes."""

import itertools

import numpy as np
from scipy.optimize import linprog
from scipy.spatial import ConvexHull, HalfspaceIntersection, QhullError

# Depths of the overlap of a beam and a cell, as a fraction of the cell's size,
# measured as the radius of the largest ball that fits in the overlap.
# Below FLAT_DEPTH the overlap is treated as empty: the beam only touches the
# cell along a face, edge or corner.
FLAT_DEPTH = 1e-9
# Below SLIVER_DEPTH, Qhull may fail for lack of precision, and the overlap is
# then too small to matter, so a failure counts as no overlap. A failure on a
# deeper overlap is an error.
SLIVER_DEPTH = 1e-6

# linprog status for a problem with no solution: the cell and beam don't meet
LINPROG_INFEASIBLE = 2


class IntersectionVolumeError(RuntimeError):
    """The volume of intersection between a beam and a cell couldn't be calculated."""


class Plane:
    """Planes are defined by a unit normal vector and an anchoring point."""

    def __init__(self, normal, anchor, orthogonalityTolerance=1e-6):
        """Initialise directly with defining attributes."""
        self.normal = np.array(
            normal
        ).squeeze()  # convert from sequence and remove irrelevant indices
        self.anchor = np.array(anchor).squeeze()  # and again
        assert self.normal.ndim == 1, "normal must be one dimensional"
        assert self.anchor.ndim == 1, "anchor must be one-dimensional"
        assert self.anchor.shape == self.normal.shape, "anchor and normal must be same dimension"
        self.orthogonalityTolerance = orthogonalityTolerance

    @classmethod
    def from_points(cls, pointsList):
        """Create a plane in R^3 from a list of 3 points."""
        vectors = np.array(pointsList).squeeze()
        assert vectors.shape == (3, 3), "only works for 3 points in R^3"
        normal = np.cross((vectors[1] - vectors[0]), (vectors[2] - vectors[0]))
        normal /= np.linalg.norm(normal)
        anchor = vectors[0]
        return cls(normal, anchor)

    def isUp(self, point):
        """Check if a point is on the "up" side of a plane.

        i.e in the direction of rather than opposed to the defined normal.

        Allow a slight user-defined tolerance for the common case
        where the point lies in the plane of self.
        """
        vector = np.array(point).squeeze()  # cannonicalise input
        assert vector.shape == self.normal.shape, "point and plane have incompatible dimensions"
        diff = vector - self.anchor
        dist = np.linalg.norm(diff)
        if dist < self.orthogonalityTolerance:  # point and self.anchor are probably the same
            return True
        else:
            isUp = np.dot(self.normal, diff) / dist
            return True if isUp > -self.orthogonalityTolerance else False


class Polyhedron:
    """Defined as a list of planes with no requirement that they form a closed shape.

    e.g. an open square tube is valid.
    """

    def __init__(self, faces):
        """Each face is a plane."""
        self.faces = list(faces)
        # for convex poly all points should be "up" from every face, let's see
        if not np.all([np.all([f1.isUp(f2.anchor) for f2 in self.faces]) for f1 in self.faces]):
            raise ValueError("polyhedron not convex")

    def isInside(self, point):
        """Check if a point is inside a polyhedron."""
        return np.all([face.isUp(point) for face in self.faces])

    def contains(self, vertices):
        """Check if a polyhedron defined by a set ov ertices is completely contained in self."""
        return np.all([self.isInside(v) for v in vertices])

    def intersectionPrismVolume(self, corners):
        """Volume of intersection between self and a prism defined by its corners."""
        vMin = np.array(corners[0]).squeeze()
        vMax = np.array(corners[1]).squeeze()
        # first check if the prism is contained in self,
        # generate vertices (trick from stackexchange)
        prismVertices = np.array(list(itertools.product(*zip(vMin, vMax))))
        # now if all prism vertices lie outside any face of self there is no intersection
        if np.any([np.all([not f.isUp(v) for v in prismVertices]) for f in self.faces]):
            return 0.0
        elif self.contains(prismVertices):
            return (vMax - vMin).prod()  # rectangular volume
        else:
            return self.exactIntersectionVolume(corners)

    def exactIntersectionVolume(self, corners):
        """Volume of intersection between self and a prism defined by its corners.

        Self and the prism are both convex, so their intersection is the convex
        polytope bounded by the faces of self and the six faces of the prism.
        Its volume is computed exactly, so the result is the same on every run.

        The calculation is done in coordinates scaled so that the prism is the
        unit cube, which keeps Qhull well conditioned whatever the cell size.
        """
        vMin = np.array(corners[0], dtype=float).squeeze()
        vMax = np.array(corners[1], dtype=float).squeeze()
        size = vMax - vMin
        prismVolume = size.prod()
        ndim = vMin.size

        # Halfspaces as rows [A, b] meaning A @ x + b <= 0, in scaled coordinates
        # x' = (x - vMin) / size. A face keeps the points with
        # normal . (x - anchor) >= 0, which becomes
        # -(normal * size) . x' + normal . (anchor - vMin) <= 0.
        rows = []
        for face in self.faces:
            a = -(face.normal * size)
            b = np.dot(face.normal, face.anchor - vMin)
            norm = np.linalg.norm(a)
            rows.append(np.append(a, b) / norm)
        for d in range(ndim):
            unit = np.zeros(ndim)
            unit[d] = 1.0
            rows.append(np.append(-unit, 0.0))  # x'_d >= 0
            rows.append(np.append(unit, -1.0))  # x'_d <= 1
        halfspaces = np.array(rows)

        # Find the point deepest inside the intersection (the Chebyshev centre)
        # to seed the halfspace intersection, and its depth to detect an
        # empty or flat intersection.
        A = halfspaces[:, :-1]
        b = halfspaces[:, -1]
        c = np.zeros(ndim + 1)
        c[-1] = -1.0
        bounds = [(None, None)] * ndim + [(0.0, None)]
        res = linprog(c, A_ub=np.hstack([A, np.ones((len(A), 1))]), b_ub=-b, bounds=bounds)
        if res.status == LINPROG_INFEASIBLE:
            # The cell isn't outside any single face, but the overlap is empty,
            # e.g. a cell beside a corner of the beam
            return 0.0
        if res.status != 0:
            raise IntersectionVolumeError(
                f"Couldn't find a point inside the overlap of the beam and the cell "
                f"with corners {vMin.tolist()}, {vMax.tolist()}: {res.message}"
            )
        depth = res.x[-1]
        if depth < FLAT_DEPTH:
            return 0.0
        interior = res.x[:-1]

        try:
            hull = ConvexHull(HalfspaceIntersection(halfspaces, interior).intersections)
        except QhullError as error:
            if depth < SLIVER_DEPTH:
                return 0.0
            raise IntersectionVolumeError(
                f"Couldn't calculate the overlap of the beam and the cell with corners "
                f"{vMin.tolist()}, {vMax.tolist()} (depth {depth:.3g} of the cell)"
            ) from error
        return prismVolume * hull.volume
