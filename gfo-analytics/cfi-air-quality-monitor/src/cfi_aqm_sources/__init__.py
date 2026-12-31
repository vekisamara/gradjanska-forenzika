"""Isolated source adapters for CFI-AQM; no production integration is implied."""

from .adapter import AcquisitionPlan, SourceAdapter, SourceError, SourceResponse
from .metar import MetarAdapter, MetarObservation, MetarRequestGate, archive_response
from .purpleair import BudgetLedger, Observation, PurpleAirAdapter, SensorRecord

__all__ = [
    "AcquisitionPlan",
    "BudgetLedger",
    "MetarAdapter",
    "MetarObservation",
    "MetarRequestGate",
    "Observation",
    "PurpleAirAdapter",
    "SensorRecord",
    "SourceAdapter",
    "SourceError",
    "SourceResponse",
    "archive_response",
]
