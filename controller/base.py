"""Controller interface for TrustDrive.

Every controller (the baseline and candidate LKA controllers of later phases)
implements this one interface, so the simulator can run any of them
interchangeably. Phase 2 contains NO real controller; only this interface.

Units: speed in m/s, steering angle in radians (positive = steer LEFT).
"""

from abc import ABC, abstractmethod

from utils.data_models import Observation


class Controller(ABC):
    """Abstract steering controller."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Short identifier used in telemetry and result files (e.g. "baseline")."""

    @abstractmethod
    def steer(self, observation: Observation, speed_mps: float) -> float:
        """Return the commanded front-wheel steering angle in radians.

        Args:
            observation: Lane-relative sensor view at the current time step.
            speed_mps: Current vehicle speed in m/s.
        """

    def reset(self) -> None:
        """Clear internal state before a new run. Stateless controllers can ignore this."""
