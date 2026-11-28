"""Navigation engine package.
Provides grid environment, pathfinding algorithms, selection, execution and verification.
Phase 1 implements the core GridEnvironment and Cell models.
"""

from .grid import GridEnvironment, Cell, MovementMode

__all__ = ["GridEnvironment", "Cell", "MovementMode"]
