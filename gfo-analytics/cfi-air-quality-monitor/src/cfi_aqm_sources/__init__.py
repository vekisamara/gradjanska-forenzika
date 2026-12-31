"""Isolated source adapters for CFI-AQM; no production integration is implied."""

from .adapter import AcquisitionPlan, SourceAdapter, SourceError, SourceResponse
from .metar import MetarAdapter, MetarObservation, MetarRequestGate, archive_response
from .purpleair import BudgetLedger, Observation, PurpleAirAdapter, SensorRecord
from .reference_store import ReferenceStore
from .rhmzrs import RHMZRSAdapter, RHMZRSObservation, RHMZRSRequestGate

__all__ = [
    "AcquisitionPlan",
    "BudgetLedger",
    "MetarAdapter",
    "MetarObservation",
    "MetarRequestGate",
    "Observation",
    "PurpleAirAdapter",
    "RHMZRSAdapter",
    "RHMZRSObservation",
    "RHMZRSRequestGate",
    "ReferenceStore",
    "SensorRecord",
    "SourceAdapter",
    "SourceError",
    "SourceResponse",
    "archive_response",
]
