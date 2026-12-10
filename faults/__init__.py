"""Configurable, repeatable sensor fault injection for TrustDrive (Phase 6)."""

from faults.config import (
    DEFAULT_FAULT_CONFIG,
    TIME_EPSILON_S,
    VALID_MISSING_DATA_MODES,
    VALID_TRIGGER_TYPES,
    FaultDefaults,
)
from faults.injector import FaultEvent, FaultInjector, FaultStepReport
from faults.models import (
    FaultActivation,
    FaultInjectionConfig,
    FaultInput,
    FaultSpec,
    FaultType,
    MissingDataFault,
    SensorBiasFault,
    SignalDelayFault,
    fault_from_dict,
    normalize_fault_config,
)
from faults.sensor import FaultyLaneSensor

__all__ = [
    "DEFAULT_FAULT_CONFIG",
    "FaultDefaults",
    "TIME_EPSILON_S",
    "VALID_MISSING_DATA_MODES",
    "VALID_TRIGGER_TYPES",
    "FaultType",
    "FaultActivation",
    "SensorBiasFault",
    "MissingDataFault",
    "SignalDelayFault",
    "FaultSpec",
    "FaultInjectionConfig",
    "FaultInput",
    "fault_from_dict",
    "normalize_fault_config",
    "FaultEvent",
    "FaultStepReport",
    "FaultInjector",
    "FaultyLaneSensor",
]
