"""
FleetGuard — Copilot Tools & Entity Resolution Engine
Defines operational read tools, controlled write tools, and entity resolution
strictly scoped to the authenticated user's fleet.
"""

import re
import difflib
import json
import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List, Optional, Tuple, Sequence, Literal, Union
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select, func, desc, or_

from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus, DutyStatus
from models.trip_domain import Trip, TripStatus
from models.fuel_domain import FuelState
from models.location_tracking import DriverLocation, LocationSource, VehicleCurrentLocation
from models.asset_domain import Asset, AssetType
from models.operational_event import EntityType, OperationalEvent
from models.operational_memory import FindingResolution
from models.maintenance_domain import MaintenanceRecord, MaintenanceStatus
from models.ticket import Ticket
from models.expense_domain import Expense, ExpenseCategory, ExpenseStatus
from models.ulip import FastagTollTransaction, ULIPVerificationRecord
from services.copilot_proposal import TripProposalManager

logger = logging.getLogger("fleetguard.copilot.tools")

# GPS Freshness Thresholds (Standard: 15 minutes fresh, 24-hour historical window)
GPS_FRESH_THRESHOLD_SECONDS = 900.0  # 15 minutes
GPS_STALE_MAX_WINDOW_SECONDS = 86400.0  # 24 hours


# ==============================================================================
# ENTITY RESOLVER
# ==============================================================================

class CopilotEntityResolver:
    """
    Intelligently resolves informal names, partial plates, ordinals,
    and fuzzy search queries into database entities for a specific fleet.
    """

    VEHICLE_STOP_WORDS = {
        "my", "the", "a", "an", "this", "that", "truck", "trucks",
        "lorry", "lorries", "vehicle", "vehicles", "car", "cars", "van", "vans"
    }

    DRIVER_STOP_WORDS = {
        "my", "the", "a", "an", "this", "that", "driver", "drivers",
        "pilot", "pilots", "operator", "operators", "chauffeur"
    }

    ORDINALS = {
        "first": 1, "1st": 1,
        "second": 2, "2nd": 2,
        "third": 3, "3rd": 3,
        "fourth": 4, "4th": 4,
        "fifth": 5, "5th": 5,
        "sixth": 6, "6th": 6,
        "seventh": 7, "7th": 7,
        "eighth": 8, "8th": 8,
        "ninth": 9, "9th": 9,
        "tenth": 10, "10th": 10,
    }

    @staticmethod
    def _normalize(text: Optional[str]) -> str:
        if not text:
            return ""
        return re.sub(r"[^a-zA-Z0-9]", "", text).lower()

    @classmethod
    def _clean_words(cls, text: str, stop_words: set) -> str:
        words = re.findall(r"[a-zA-Z0-9]+", text.lower())
        filtered = [w for w in words if w not in stop_words]
        return "".join(filtered) if filtered else "".join(words)

    @classmethod
    def resolve_vehicle(
        cls,
        vehicles: Sequence[Vehicle],
        query: str
    ) -> Dict[str, Any]:
        """
        Resolves query to a vehicle:
        Returns:
            {"status": "EXACT", "vehicle": Vehicle}
            {"status": "AMBIGUOUS", "candidates": [Vehicle, ...]}
            {"status": "NOT_FOUND", "available": [Vehicle, ...]}
        """
        if not vehicles:
            return {"status": "NOT_FOUND", "message": "No vehicles found in fleet.", "available": []}

        norm_query = cls._normalize(query)
        cleaned = cls._clean_words(query, cls.VEHICLE_STOP_WORDS)
        if not norm_query:
            return {"status": "AMBIGUOUS", "candidates": list(vehicles)}

        # 1. Exact registration match (e.g. "RJ14UF0089" or "RJ 14 UF 0089")
        for v in vehicles:
            v_norm = cls._normalize(v.registration_number)
            if v_norm == norm_query or (cleaned and v_norm == cleaned):
                return {"status": "EXACT", "vehicle": v}

        # 2. Database ID match
        try:
            val_id = int(query.strip())
            for v in vehicles:
                if v.id == val_id:
                    return {"status": "EXACT", "vehicle": v}
        except ValueError:
            pass

        # 3. Ordinal / Truck index matching (e.g. "Truck 1", "Truck 01", "Truck 2", "Truck 02")
        sorted_by_id = sorted(vehicles, key=lambda x: x.id)

        # Word ordinals: "first truck", "second truck", etc.
        for word in query.lower().split():
            if word in cls.ORDINALS:
                idx = cls.ORDINALS[word] - 1
                if 0 <= idx < len(sorted_by_id):
                    return {"status": "EXACT", "vehicle": sorted_by_id[idx]}

        ordinal_pattern = re.search(r"(?:truck|vehicle|lorry)\s*(?:no\.?|#)?\s*0*([1-9]\d*)", query, re.IGNORECASE)
        if ordinal_pattern:
            idx = int(ordinal_pattern.group(1)) - 1
            if 0 <= idx < len(sorted_by_id):
                return {"status": "EXACT", "vehicle": sorted_by_id[idx]}

        # Check for standalone numbers like "02" or "2" if only a few trucks exist
        if re.match(r"^0*([1-9]\d*)$", query.strip()):
            idx = int(query.strip()) - 1
            if 0 <= idx < len(sorted_by_id):
                return {"status": "EXACT", "vehicle": sorted_by_id[idx]}

        # 4. Suffix or Substring match on registration number (e.g., "0089", "UF0089", "RJ14") or make/model
        sub_matches: List[Vehicle] = []
        for v in vehicles:
            v_norm = cls._normalize(v.registration_number)
            v_make = cls._normalize(v.make)
            v_model = cls._normalize(v.model)
            v_full = f"{v_make}{v_model}"

            matched = False
            # Check registration suffix/substring
            if norm_query in v_norm or (cleaned and cleaned in v_norm):
                matched = True
            elif len(v_norm) >= 4 and (v_norm in norm_query or (cleaned and v_norm in cleaned)):
                matched = True
            # Check make and model
            elif cleaned:
                if cleaned == v_make or (len(cleaned) >= 3 and cleaned in v_make) or (len(v_make) >= 3 and v_make in cleaned):
                    matched = True
                elif cleaned == v_model or (len(cleaned) >= 3 and cleaned in v_model) or (len(v_model) >= 3 and v_model in cleaned):
                    matched = True
                elif cleaned in v_full or (len(v_full) >= 3 and v_full in cleaned):
                    matched = True
            elif norm_query:
                if (len(norm_query) >= 3 and norm_query in v_full) or (len(v_full) >= 3 and v_full in norm_query):
                    matched = True

            if matched and v not in sub_matches:
                sub_matches.append(v)

        if len(sub_matches) == 1:
            return {"status": "EXACT", "vehicle": sub_matches[0]}
        elif len(sub_matches) > 1:
            return {"status": "AMBIGUOUS", "candidates": sub_matches}

        # 5. Fuzzy string matching
        scored: List[Tuple[float, Vehicle]] = []
        for v in vehicles:
            candidates_strings = [
                v.registration_number.lower(),
                cls._normalize(v.registration_number),
                f"{v.make or ''} {v.model or ''}".strip().lower(),
            ]
            best_score = max(
                difflib.SequenceMatcher(None, (cleaned or query).lower(), s).ratio()
                for s in candidates_strings if s
            )
            if best_score >= 0.55:
                scored.append((best_score, v))

        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            if len(scored) == 1 or (scored[0][0] - scored[1][0] >= 0.2 and scored[0][0] >= 0.7):
                return {"status": "EXACT", "vehicle": scored[0][1]}
            else:
                return {
                    "status": "AMBIGUOUS",
                    "candidates": [item[1] for item in scored[:4]]
                }

        return {
            "status": "NOT_FOUND",
            "message": f"Could not find any vehicle matching '{query}'.",
            "available": list(vehicles)
        }

    @classmethod
    def resolve_driver(
        cls,
        drivers: Sequence[Driver],
        query: str
    ) -> Dict[str, Any]:
        """
        Resolves query to a driver record in the fleet.
        """
        if not drivers:
            return {"status": "NOT_FOUND", "message": "No drivers found in fleet.", "available": []}

        norm_query = cls._normalize(query)
        cleaned = cls._clean_words(query, cls.DRIVER_STOP_WORDS)
        if not norm_query:
            return {"status": "AMBIGUOUS", "candidates": list(drivers)}

        # Exact Name or Phone or Employee ID
        for d in drivers:
            d_norm = cls._normalize(d.name)
            if d_norm == norm_query or (cleaned and d_norm == cleaned):
                return {"status": "EXACT", "driver": d}
            if d.phone_number and (cls._normalize(d.phone_number) == norm_query or (cleaned and cls._normalize(d.phone_number) == cleaned)):
                return {"status": "EXACT", "driver": d}
            if d.employee_id and (cls._normalize(d.employee_id) == norm_query or (cleaned and cls._normalize(d.employee_id) == cleaned)):
                return {"status": "EXACT", "driver": d}

        # Substring in name
        sub_matches: List[Driver] = []
        for d in drivers:
            d_norm = cls._normalize(d.name)
            matched = False
            if cleaned and (cleaned in d_norm or d_norm in cleaned):
                matched = True
            elif norm_query and (norm_query in d_norm or d_norm in norm_query):
                matched = True

            if matched and d not in sub_matches:
                sub_matches.append(d)

        if len(sub_matches) == 1:
            return {"status": "EXACT", "driver": sub_matches[0]}
        elif len(sub_matches) > 1:
            return {"status": "AMBIGUOUS", "candidates": sub_matches}

        # Fuzzy name matching
        scored: List[Tuple[float, Driver]] = []
        for d in drivers:
            score = difflib.SequenceMatcher(None, (cleaned or query).lower(), d.name.lower()).ratio()
            if score >= 0.6:
                scored.append((score, d))

        if scored:
            scored.sort(key=lambda x: x[0], reverse=True)
            if len(scored) == 1 or (scored[0][0] - scored[1][0] >= 0.2 and scored[0][0] >= 0.75):
                return {"status": "EXACT", "driver": scored[0][1]}
            else:
                return {"status": "AMBIGUOUS", "candidates": [item[1] for item in scored[:4]]}

        return {
            "status": "NOT_FOUND",
            "message": f"Could not find any driver matching '{query}'.",
            "available": list(drivers)
        }


# ==============================================================================
# TOOL SCHEMAS FOR OPENAI / GEMINI FUNCTION CALLING
# ==============================================================================

COPILOT_TOOLS_DEFINITION = [
    {
        "type": "function",
        "function": {
            "name": "get_fleet_summary",
            "description": "Returns operational statistics for the authenticated user's fleet: counts of active, inactive, and maintenance vehicles, active trips, and active drivers.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_vehicles",
            "description": "Retrieves the user's fleet vehicles with IDs, registration numbers, make/model specs, and current operational status. Supports filtering by status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": ["string", "null"],
                        "enum": ["ACTIVE", "INACTIVE", "MAINTENANCE", "ALL", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Optional operational status filter: 'ACTIVE', 'INACTIVE', 'MAINTENANCE', 'ALL', or null for all."
                    },
                    "search": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Optional text search for registration or make/model (or null/empty for no filter)."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 20,
                        "description": "Maximum number of vehicles to retrieve (default 20, max 100)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_vehicle_details",
            "description": "Retrieves comprehensive information for a specific vehicle by database ID or informal registration/name query. Includes assigned driver and maintenance status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_id": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Exact database ID of the vehicle (if known, or null)."
                    },
                    "query": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Informal vehicle name, label, or partial registration number (e.g. 'Truck 02', 'RJ14UF0089') (or null)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_vehicle_location",
            "description": "Retrieves the latest available GPS location coordinates, update timestamp, source (phone/hardware), and staleness status for a vehicle or the entire fleet. Pass query='all' or query='both' to inspect all vehicles' locations.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_id": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Exact database ID of the vehicle (if known, or null)."
                    },
                    "query": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Informal vehicle name, label, partial registration (e.g. 'Truck 02', '0089'), or 'all'/'both' for all fleet vehicles (or null)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_drivers",
            "description": "Retrieves the list of drivers registered to the fleet, their duty status, active trip status, and current availability.",
            "parameters": {
                "type": "object",
                "properties": {
                    "is_active": {
                        "type": ["boolean", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Filter by active status in fleet (true for active only, false for inactive, or null/omitted for all/no status restriction)."
                    },
                    "available_only": {
                        "type": ["boolean", "null"],
                        "nullable": True,
                        "default": False,
                        "description": "Filter to only drivers who are ACTIVE and NOT currently on an in-progress trip (default false)."
                    },
                    "search": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Optional name, phone, or employee ID search (or null/empty for no search restriction)."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 20,
                        "description": "Maximum drivers to return (default 20, bounded between 1 and 100)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_trips",
            "description": "Retrieves trip records for the fleet with status, origin, destination, vehicle, driver, and dates.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": ["string", "null"],
                        "enum": ["CREATED", "IN_PROGRESS", "COMPLETED", "CANCELLED", "ALL", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Filter trips by operational status (or null/omitted for all)."
                    },
                    "search": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Search by city, trip ID, or location (or null/empty for no search restriction)."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 20,
                        "description": "Maximum trips to return (default 20, bounded between 1 and 100)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_trip_details",
            "description": "Retrieves complete details for a specific trip by database ID or business ID (e.g. TRP-101).",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Primary key ID of the trip (or null)."
                    },
                    "trip_business_id": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Trip business ID (e.g., 'TRP-101', 'TRP-A1B2C3D4') (or null)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_fleet_health",
            "description": "Retrieves the overall health overview of the fleet, including active/maintenance vehicle counts, live/stale/unavailable GPS telemetry status, overdue/upcoming maintenance, delayed trips, and top priority findings.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_fleet_anomalies",
            "description": "Retrieves ranked operational anomalies and threshold violations across fuel, maintenance, trips, and telemetry with supporting evidence and recommended next steps.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": ["string", "null"],
                        "enum": ["ALL", "FLEET_HEALTH", "FUEL_EFFICIENCY", "MAINTENANCE", "TRIP_OPERATIONS", "DATA_QUALITY", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Optional anomaly category filter (or null/ALL for all categories)."
                    },
                    "min_severity": {
                        "type": ["string", "null"],
                        "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW", "ALL", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Minimum severity threshold (e.g. 'HIGH' returns CRITICAL and HIGH, or null/ALL for all)."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 10,
                        "description": "Maximum number of anomalies to return (default 10, max 50)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_fuel_efficiency",
            "description": "Analyzes fleet and vehicle fuel expenditure and consumption (km/L and L/100km). Compares period-over-period spend and detects unusual consumption spikes against baselines without double-counting expenses.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_id": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional specific vehicle database ID (or null for fleet-wide)."
                    },
                    "query": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": "",
                        "description": "Optional vehicle registration or informal name (e.g. 'Truck 02', 'RJ14UF0089') (or null)."
                    },
                    "period_days": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 30,
                        "description": "Analysis observation period in days (default 30, max 90)."
                    },
                    "compare_previous": {
                        "type": ["boolean", "null"],
                        "nullable": True,
                        "default": True,
                        "description": "Whether to compare against the equivalent preceding period (default true)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_maintenance_priorities",
            "description": "Identifies vehicles with overdue or upcoming maintenance, chronic repeated maintenance issues, and odometer discrepancies with actionable next steps.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status_filter": {
                        "type": ["string", "null"],
                        "enum": ["ALL", "OVERDUE", "DUE_SOON", "REPEAT", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Optional filter: 'OVERDUE', 'DUE_SOON', 'REPEAT', or null/ALL for all priorities."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 10,
                        "description": "Maximum priorities to return (default 10, max 30)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "analyze_trip_performance",
            "description": "Audits operational trip records for departure delays, en-route delivery delays, route distance deviations (>15%), and unclosed trips.",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional specific trip database ID (or null for fleet-wide)."
                    },
                    "status": {
                        "type": ["string", "null"],
                        "enum": ["ALL", "CREATED", "IN_PROGRESS", "COMPLETED", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Optional trip operational status filter."
                    },
                    "days": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 30,
                        "description": "Analysis window in days (default 30, max 90)."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 10,
                        "description": "Maximum trip findings to return (default 10, max 30)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_data_quality_findings",
            "description": "Audits fleet data completeness and instrumentation issues: missing GPS tracking, stale telemetry, missing/zero odometers, and unlogged trip mileage. Clearly distinguishes data gaps from vehicle mechanical defects.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 15,
                        "description": "Maximum data quality findings to return (default 15, max 50)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_trip_intelligence",
            "description": "Retrieves comprehensive deterministic trip intelligence for a given trip ID, including profitability, anomalies, efficiency scores, and cost breakdowns.",
            "parameters": {
                "type": "object",
                "properties": {
                    "trip_id": {
                        "type": "integer",
                        "description": "The unique ID of the trip to investigate."
                    }
                },
                "required": ["trip_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_vehicle_summary",
            "description": "Retrieves a controlled summary of a specific vehicle, including its recent trips and status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_id": {
                        "type": "integer",
                        "description": "The unique ID of the vehicle."
                    }
                },
                "required": ["vehicle_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_related_evidence",
            "description": "Retrieves evidence records associated with a specific entity (like a vehicle or trip) to support investigations.",
            "parameters": {
                "type": "object",
                "properties": {
                    "entity_type": {
                        "type": "string",
                        "enum": ["TRIP", "VEHICLE", "DRIVER", "EXPENSE", "FUEL"],
                        "description": "The domain category of the entity."
                    },
                    "entity_id": {
                        "type": "string",
                        "description": "The identifier of the specific entity instance."
                    }
                },
                "required": ["entity_type", "entity_id"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_expiring_documents",
            "description": "Retrieves a list of documents (e.g., driver licenses, vehicle permits) that are expiring within the next 30 days or have already expired.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_expense_analytics",
            "description": "Retrieves analytics and aggregations of fleet expenses grouped by category and time period.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "list_expenses",
            "description": "Retrieves the company's real financial expense records (e.g. FUEL, MAINTENANCE, TOLL) with timestamps, amounts, vehicles, and status. Use this to answer queries about recent or latest fuel expenses.",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": ["string", "null"],
                        "enum": ["FUEL", "MAINTENANCE", "TYRE", "TOLL", "PARKING", "SALARY", "ALLOWANCE", "PENALTY", "ALL", None],
                        "nullable": True,
                        "default": "ALL",
                        "description": "Optional category filter: 'FUEL', 'MAINTENANCE', 'TYRE', 'TOLL', etc. (or null for all)."
                    },
                    "vehicle_id": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional vehicle ID filter (or null)."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 10,
                        "description": "Maximum number of expense records to retrieve (default 10, max 100)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "investigate_vehicle_issue",
            "description": "Synthesizes fuel spend/efficiency, trips, maintenance, live GPS/odometer telemetry, and manager operational memory for a single vehicle into one evidence-grounded root-cause summary with cross-domain correlation hints and verified citations. Prefer this tool first whenever asked 'why' about a specific vehicle.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_identifier": {
                        "type": ["string", "integer"],
                        "description": "Numeric vehicle.id or registration plate (e.g. 'UP-16-AB-1234')."
                    },
                    "period_days": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 30,
                        "description": "Lookback period in days (1-90, default 30)."
                    },
                    "focus": {
                        "type": ["string", "null"],
                        "enum": ["all", "fuel", "maintenance", "trips", "telemetry", None],
                        "nullable": True,
                        "default": "all",
                        "description": "Optional domain focus ('all', 'fuel', 'maintenance', 'trips', 'telemetry')."
                    }
                },
                "required": ["vehicle_identifier"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "draft_fuel_expense",
            "description": "Read-only helper that prepares an editable Fuel Receipt Draft confirmation card from dictated Hinglish or English details without writing to the database. The manager must review and click 'Log Fuel Expense' in the UI to save.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_identifier": {
                        "type": ["string", "integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional vehicle.id or registration plate/last 4 digits (e.g. 'UP-16-AB-1234' or '1234')."
                    },
                    "amount_inr": {
                        "type": "number",
                        "description": "Total fuel cost in INR (must be > 0 and < 500000)."
                    },
                    "liters": {
                        "type": ["number", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional fuel quantity in liters."
                    },
                    "pump_name": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional fuel station/pump name."
                    },
                    "odometer_km": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional odometer reading in km."
                    }
                },
                "required": ["amount_inr"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_ulip_compliance_and_tolls",
            "description": "Read-only lookup of locally stored ULIP VAHAN compliance status and FASTag toll reconciliation history (including ghost/unassigned tolls and verified citations) for a single vehicle.",
            "parameters": {
                "type": "object",
                "properties": {
                    "vehicle_identifier": {
                        "type": ["string", "integer"],
                        "description": "Numeric vehicle.id or registration plate (e.g. 'UP-16-AB-1234')."
                    },
                    "period_days": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 30,
                        "description": "Lookback period in days for FASTag tolls (1-90, default 30)."
                    }
                },
                "required": ["vehicle_identifier"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_live_pulse",
            "description": "Lightweight read-only live operational pulse for greetings or quick check-ins. Returns top overdue trips, missing GPS/receipt gaps, expiring compliance, pending approvals, and one-click owner actions.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 5,
                        "description": "Maximum urgent exceptions to return (1-10, default 5)."
                    }
                },
                "required": []
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_dispatch_assignment",
            "description": "Read-only dispatch recommender that scores and ranks compliant truck + driver pairings for a route using local ULIP VAHAN/SARATHI snapshots, GPS proximity, completed trip margins, and reliability signals without mutating the database.",
            "parameters": {
                "type": "object",
                "properties": {
                    "origin_city": {
                        "type": "string",
                        "description": "Origin city name (e.g. 'Delhi')."
                    },
                    "destination_city": {
                        "type": "string",
                        "description": "Destination city name (e.g. 'Mumbai')."
                    },
                    "origin_lat": {
                        "type": ["number", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional origin latitude (-90 to 90) for GPS deadhead distance calculation."
                    },
                    "origin_lng": {
                        "type": ["number", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional origin longitude (-180 to 180) for GPS deadhead distance calculation."
                    },
                    "required_vehicle_class": {
                        "type": ["string", "null"],
                        "nullable": True,
                        "default": None,
                        "description": "Optional vehicle class requirement (e.g. 'HMV', 'TRANS', 'HEAVY_DUTY', 'TRAILER', 'TANKER')."
                    },
                    "limit": {
                        "type": ["integer", "null"],
                        "nullable": True,
                        "default": 3,
                        "description": "Maximum ranked pairings to return (1-5, default 3)."
                    }
                },
                "required": ["origin_city", "destination_city"]
            }
        }
    }
]


# ==============================================================================
# STRICT PYDANTIC TOOL SCHEMAS & SENSITIVE FIELD REDACTION (READ-ONLY)
# ==============================================================================

_SENSITIVE_FIELD_NAMES = frozenset({
    "password", "password_hash", "token", "access_token", "refresh_token",
    "invite_token", "tracking_share_token", "secret", "api_key", "webhook_secret",
    "storage_path", "storage_reference", "raw_storage_path", "receipt_reference",
    "receipt_url", "aadhaar_number", "license_number", "phone_number",
    "mobile_number", "email", "otp", "jti", "salt",
})
_SENSITIVE_FIELD_SUFFIXES = ("_token", "_secret", "_password", "_hash")
_INLINE_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")


def _clean_opt_str(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, str):
        s = v.strip()
        return s if s else None
    return str(v).strip() or None


def _redact_sensitive_payload(data: Any) -> Any:
    """Recursively strip sensitive PII, credentials, tokens, and internal storage keys."""
    if isinstance(data, dict):
        cleaned: Dict[str, Any] = {}
        for k, v in data.items():
            key_lower = str(k).strip().lower()
            if key_lower in _SENSITIVE_FIELD_NAMES or key_lower.endswith(_SENSITIVE_FIELD_SUFFIXES):
                continue
            cleaned[k] = _redact_sensitive_payload(v)
        return cleaned
    if isinstance(data, list):
        return [_redact_sensitive_payload(item) for item in data]
    if isinstance(data, str):
        return _INLINE_JWT_RE.sub("[REDACTED_JWT]", data)
    return data


def redact_tool_result_json(raw_json: str) -> str:
    """Parse JSON tool result, apply recursive sensitive-field redaction, and re-serialize."""
    try:
        parsed = json.loads(raw_json)
        return json.dumps(_redact_sensitive_payload(parsed))
    except Exception:
        return _INLINE_JWT_RE.sub("[REDACTED_JWT]", str(raw_json))


class _StrictToolArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _NoArgsSchema(_StrictToolArgs):
    pass


class _ListVehiclesArgs(_StrictToolArgs):
    status: Optional[Literal["ACTIVE", "INACTIVE", "MAINTENANCE", "ALL"]] = None
    search: Optional[str] = Field(None, max_length=120)
    limit: Optional[int] = Field(20, ge=1, le=100)

    @field_validator("status", mode="before")
    @classmethod
    def _norm_status(cls, v: Any) -> Optional[str]:
        s = _clean_opt_str(v)
        return s.upper() if s else None


class _VehicleLookupArgs(_StrictToolArgs):
    vehicle_id: Optional[int] = Field(None, ge=1)
    query: Optional[str] = Field(None, max_length=120)


class _ListDriversArgs(_StrictToolArgs):
    is_active: Optional[bool] = None
    available_only: Optional[bool] = False
    search: Optional[str] = Field(None, max_length=120)
    limit: Optional[int] = Field(20, ge=1, le=100)


class _ListTripsArgs(_StrictToolArgs):
    status: Optional[Literal["CREATED", "IN_PROGRESS", "COMPLETED", "CANCELLED", "ALL"]] = None
    search: Optional[str] = Field(None, max_length=120)
    limit: Optional[int] = Field(20, ge=1, le=100)

    @field_validator("status", mode="before")
    @classmethod
    def _norm_status(cls, v: Any) -> Optional[str]:
        s = _clean_opt_str(v)
        return s.upper() if s else None


class _GetTripDetailsArgs(_StrictToolArgs):
    trip_id: Optional[int] = Field(None, ge=1)
    trip_business_id: Optional[str] = Field(None, max_length=64)


class _GetFleetAnomaliesArgs(_StrictToolArgs):
    category: Optional[str] = Field(None, max_length=64)
    min_severity: Optional[str] = Field(None, max_length=32)
    limit: Optional[int] = Field(10, ge=1, le=50)


class _AnalyzeFuelEfficiencyArgs(_StrictToolArgs):
    vehicle_id: Optional[int] = Field(None, ge=1)
    query: Optional[str] = Field(None, max_length=120)
    period_days: Optional[int] = Field(30, ge=1, le=90)
    compare_previous: Optional[bool] = True


class _GetMaintenancePrioritiesArgs(_StrictToolArgs):
    status_filter: Optional[str] = Field(None, max_length=64)
    limit: Optional[int] = Field(10, ge=1, le=30)


class _AnalyzeTripPerformanceArgs(_StrictToolArgs):
    trip_id: Optional[int] = Field(None, ge=1)
    status: Optional[str] = Field(None, max_length=64)
    days: Optional[int] = Field(30, ge=1, le=90)
    limit: Optional[int] = Field(10, ge=1, le=30)


class _GetDataQualityFindingsArgs(_StrictToolArgs):
    limit: Optional[int] = Field(15, ge=1, le=50)


class _GetLivePulseArgs(_StrictToolArgs):
    limit: Optional[int] = Field(5, ge=1, le=10)


class _GetTripIntelligenceArgs(_StrictToolArgs):
    trip_id: int = Field(..., ge=1)


class _GetVehicleSummaryArgs(_StrictToolArgs):
    vehicle_id: int = Field(..., ge=1)


class _GetRelatedEvidenceArgs(_StrictToolArgs):
    entity_type: Literal["TRIP", "VEHICLE", "DRIVER", "EXPENSE", "FUEL"]
    entity_id: str = Field(..., min_length=1, max_length=64)


class _ListExpensesArgs(_StrictToolArgs):
    category: Optional[str] = Field(None, max_length=64)
    vehicle_id: Optional[int] = Field(None, ge=1)
    driver_id: Optional[int] = Field(None, ge=1)
    limit: Optional[int] = Field(10, ge=1, le=100)


class InvestigateVehicleIssueInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_identifier: Union[int, str]
    period_days: int = Field(default=30, ge=1, le=90)
    focus: Literal["all", "fuel", "maintenance", "trips", "telemetry"] = "all"

    @field_validator("vehicle_identifier", mode="before")
    @classmethod
    def _validate_vehicle_identifier(cls, v: Any) -> Union[int, str]:
        if isinstance(v, bool) or v is None:
            raise ValueError("vehicle_identifier must be a positive integer or non-empty registration string.")
        if isinstance(v, int):
            if v < 1:
                raise ValueError("vehicle_identifier integer must be >= 1.")
            return v
        cleaned = str(v).strip()
        if not cleaned:
            raise ValueError("vehicle_identifier cannot be empty.")
        if len(cleaned) > 120:
            raise ValueError("vehicle_identifier exceeds maximum length.")
        return cleaned

    @field_validator("period_days", mode="before")
    @classmethod
    def _default_period_days(cls, v: Any) -> int:
        return 30 if v is None or v == "" else v

    @field_validator("focus", mode="before")
    @classmethod
    def _default_focus(cls, v: Any) -> str:
        s = _clean_opt_str(v)
        return s.lower() if s else "all"


class DraftFuelExpenseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_identifier: Optional[Union[int, str]] = None
    amount_inr: float = Field(..., gt=0, lt=500000)
    liters: Optional[float] = Field(default=None, gt=0, lt=2000)
    pump_name: Optional[str] = Field(default=None, max_length=120)
    odometer_km: Optional[int] = Field(default=None, ge=0)

    @field_validator("vehicle_identifier", mode="before")
    @classmethod
    def _clean_vehicle_identifier(cls, v: Any) -> Optional[Union[int, str]]:
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            raise ValueError("vehicle_identifier cannot be boolean.")
        if isinstance(v, int):
            if v < 1:
                raise ValueError("vehicle_identifier integer must be >= 1.")
            return v
        cleaned = str(v).strip()
        if not cleaned or cleaned.lower() in ("null", "none"):
            return None
        if len(cleaned) > 120:
            raise ValueError("vehicle_identifier exceeds maximum length.")
        return cleaned

    @field_validator("pump_name", mode="before")
    @classmethod
    def _clean_pump_name(cls, v: Any) -> Optional[str]:
        return _clean_opt_str(v)


class GetUlipComplianceInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle_identifier: Union[int, str]
    period_days: int = Field(default=30, ge=1, le=90)

    @field_validator("vehicle_identifier", mode="before")
    @classmethod
    def _validate_vehicle_identifier(cls, v: Any) -> Union[int, str]:
        if isinstance(v, bool) or v is None:
            raise ValueError("vehicle_identifier must be a positive integer or non-empty registration string.")
        if isinstance(v, int):
            if v < 1:
                raise ValueError("vehicle_identifier integer must be >= 1.")
            return v
        cleaned = str(v).strip()
        if not cleaned:
            raise ValueError("vehicle_identifier cannot be empty.")
        if len(cleaned) > 120:
            raise ValueError("vehicle_identifier exceeds maximum length.")
        return cleaned

    @field_validator("period_days", mode="before")
    @classmethod
    def _default_period_days(cls, v: Any) -> int:
        return 30 if v is None or v == "" else v


class RecommendDispatchInput(_StrictToolArgs):
    origin_city: str = Field(..., min_length=2, max_length=100)
    destination_city: str = Field(..., min_length=2, max_length=100)
    origin_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    origin_lng: Optional[float] = Field(default=None, ge=-180, le=180)
    required_vehicle_class: Optional[str] = Field(default=None, max_length=32)
    limit: int = Field(default=3, ge=1, le=5)

    @field_validator("origin_city", "destination_city", mode="before")
    @classmethod
    def _clean_city(cls, v: Any) -> str:
        if v is None:
            raise ValueError("City name is required.")
        s = str(v).strip()
        if len(s) < 2:
            raise ValueError("City name must be at least 2 characters.")
        return s

    @field_validator("required_vehicle_class", mode="before")
    @classmethod
    def _clean_vehicle_class(cls, v: Any) -> Optional[str]:
        return _clean_opt_str(v)

    @field_validator("limit", mode="before")
    @classmethod
    def _default_limit(cls, v: Any) -> int:
        return 3 if v is None or v == "" else v


TOOL_ARGUMENT_SCHEMAS: Dict[str, type[BaseModel]] = {
    "get_fleet_summary": _NoArgsSchema,
    "list_vehicles": _ListVehiclesArgs,
    "get_vehicle_details": _VehicleLookupArgs,
    "get_vehicle_location": _VehicleLookupArgs,
    "list_drivers": _ListDriversArgs,
    "list_trips": _ListTripsArgs,
    "get_trip_details": _GetTripDetailsArgs,
    "get_fleet_health": _NoArgsSchema,
    "get_fleet_anomalies": _GetFleetAnomaliesArgs,
    "analyze_fuel_efficiency": _AnalyzeFuelEfficiencyArgs,
    "get_maintenance_priorities": _GetMaintenancePrioritiesArgs,
    "analyze_trip_performance": _AnalyzeTripPerformanceArgs,
    "get_data_quality_findings": _GetDataQualityFindingsArgs,
    "get_trip_intelligence": _GetTripIntelligenceArgs,
    "get_vehicle_summary": _GetVehicleSummaryArgs,
    "get_related_evidence": _GetRelatedEvidenceArgs,
    "get_expiring_documents": _NoArgsSchema,
    "get_expense_analytics": _NoArgsSchema,
    "list_expenses": _ListExpensesArgs,
    "investigate_vehicle_issue": InvestigateVehicleIssueInput,
    "draft_fuel_expense": DraftFuelExpenseInput,
    "get_ulip_compliance_and_tolls": GetUlipComplianceInput,
    "get_live_pulse": _GetLivePulseArgs,
    "recommend_dispatch_assignment": RecommendDispatchInput,
}
READ_ONLY_COPILOT_TOOLS = frozenset(TOOL_ARGUMENT_SCHEMAS.keys())
_BLOCKED_MUTATION_TOOLS = frozenset({
    "prepare_trip_proposal",
    "confirm_trip_execution",
    "cancel_trip_proposal",
})


# ==============================================================================
# TOOL IMPLEMENTATION HANDLERS
# ==============================================================================

def derive_owner_actions(parsed_res: Any, func_name: Optional[str] = None, max_actions: int = 4) -> List[Dict[str, Any]]:
    """
    Build deduplicated structured one-click owner actions (`draft_whatsapp`,
    `open_trip_modal`, `snooze_exception`) from a Copilot tool JSON payload.
    Never exposes raw driver phone numbers.
    """
    if not isinstance(parsed_res, dict):
        return []

    actions: List[Dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()

    def _add(action: Dict[str, Any]) -> None:
        if len(actions) >= max_actions:
            return
        atype = str(action.get("type") or "").strip()
        if atype not in ("draft_whatsapp", "open_trip_modal", "snooze_exception"):
            return
        dedupe_id = str(
            action.get("finding_key")
            or action.get("trip_id")
            or action.get("trip_business_id")
            or action.get("vehicle_reg")
            or action.get("recipient_name")
            or action.get("label")
            or ""
        )
        key = (atype, dedupe_id.lower())
        if key in seen_keys:
            return
        seen_keys.add(key)
        actions.append(action)

    for raw_act in parsed_res.get("actions") or []:
        if isinstance(raw_act, dict):
            _add(raw_act)

    raw_wa_list = []
    if isinstance(parsed_res.get("whatsapp_draft"), dict):
        raw_wa_list.append(parsed_res["whatsapp_draft"])
    if isinstance(parsed_res.get("whatsapp_drafts"), list):
        raw_wa_list.extend(d for d in parsed_res["whatsapp_drafts"] if isinstance(d, dict))
    for wa in raw_wa_list:
        rec = wa.get("recipient_name") or "Driver"
        _add({
            **wa,
            "type": "draft_whatsapp",
            "label": str(wa.get("label") or f"WhatsApp {rec}")[:48],
        })

    if func_name == "get_trip_details" and parsed_res.get("trip_id"):
        t_id = parsed_res.get("trip_id")
        t_biz = parsed_res.get("business_id")
        v_reg = parsed_res.get("vehicle_reg") or "the assigned truck"
        d_name = parsed_res.get("driver_name")
        if t_biz:
            _add({
                "type": "open_trip_modal",
                "label": f"Open {t_biz}"[:48],
                "trip_id": int(t_id),
                "trip_business_id": str(t_biz),
                "vehicle_reg": v_reg if v_reg != "the assigned truck" else None,
                "route": f"/dashboard/trips/{int(t_id)}",
            })
        if d_name or v_reg != "the assigned truck":
            recipient = d_name or "Assigned driver"
            trip_ref = t_biz or "current trip"
            _add({
                "type": "draft_whatsapp",
                "label": f"WhatsApp {recipient}"[:48],
                "recipient_name": recipient,
                "vehicle_reg": v_reg if v_reg != "the assigned truck" else None,
                "trip_business_id": t_biz,
                "message_text": f"Hi {recipient}, please share a live status and receipt/GPS update for {v_reg} on {trip_ref}.",
                "entity_type": "DRIVER" if parsed_res.get("driver_id") else "TRIP",
                "entity_id": str(parsed_res.get("driver_id") or t_id),
            })

    if func_name == "list_trips":
        for tr in parsed_res.get("trips") or []:
            if not isinstance(tr, dict):
                continue
            st = str(tr.get("status") or "").upper()
            t_id = tr.get("trip_id")
            t_biz = tr.get("business_id")
            if t_id and t_biz and st in ("CREATED", "IN_PROGRESS", "DELAYED", "PAUSED"):
                _add({
                    "type": "open_trip_modal",
                    "label": f"Open {t_biz}"[:48],
                    "trip_id": int(t_id),
                    "trip_business_id": str(t_biz),
                    "vehicle_reg": tr.get("vehicle_reg"),
                    "route": f"/dashboard/trips/{int(t_id)}",
                })
                if tr.get("driver_name"):
                    v_reg = tr.get("vehicle_reg") or "your truck"
                    _add({
                        "type": "draft_whatsapp",
                        "label": f"WhatsApp {tr['driver_name']}"[:48],
                        "recipient_name": tr["driver_name"],
                        "vehicle_reg": tr.get("vehicle_reg"),
                        "trip_business_id": str(t_biz),
                        "message_text": f"Hi {tr['driver_name']}, please share an update on {t_biz} ({v_reg}).",
                        "entity_type": "DRIVER",
                        "entity_id": str(tr.get("driver_id") or t_id),
                    })

    from services.operational_memory_service import compute_intelligence_finding_key

    cat_to_domain = {
        "FUEL_EFFICIENCY": "fuel",
        "MAINTENANCE": "maintenance",
        "TRIP_OPERATIONS": "trip",
        "DATA_QUALITY": "document",
        "FLEET_HEALTH": "fleet",
    }
    findings = (
        parsed_res.get("anomalies")
        or parsed_res.get("findings")
        or parsed_res.get("key_findings")
        or []
    )
    for f in findings:
        if not isinstance(f, dict):
            continue
        etype = str(f.get("entity_type") or "").upper()
        eid = f.get("entity_id")
        cat = str(f.get("category") or "FLEET_HEALTH").upper()
        domain = cat_to_domain.get(cat, "fleet")
        fkey = f.get("finding_key") or compute_intelligence_finding_key(f)

        if etype == "TRIP" and eid and str(eid).isdigit():
            t_biz = (str(f.get("entity_name") or "").split(" ")[0]) or f"Trip #{eid}"
            _add({
                "type": "open_trip_modal",
                "label": f"Open {t_biz}"[:48],
                "trip_id": int(eid),
                "trip_business_id": t_biz,
                "route": f"/dashboard/trips/{int(eid)}",
            })

        sev = str(f.get("severity") or "").upper()
        if fkey and sev in ("CRITICAL", "HIGH", "MEDIUM"):
            _add({
                "type": "snooze_exception",
                "label": "Snooze 7d",
                "finding_key": fkey,
                "domain": domain if domain in ("fuel", "maintenance", "trip", "document") else "fuel",
                "entity_type": etype or None,
                "entity_id": str(eid) if eid is not None else None,
                "snooze_days": 7,
            })

    return actions[:max_actions]


def derive_entity_summary(parsed_res: Any, func_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Extract a compact top-entity strip `{trip_id, trip_business_id, vehicle_reg, route, driver_name, status}`
    when a tool inspected a concrete trip, vehicle, driver, or top exception.
    """
    if not isinstance(parsed_res, dict) or parsed_res.get("error"):
        return None

    if func_name == "get_trip_details" and parsed_res.get("trip_id"):
        origin = parsed_res.get("origin_location")
        dest = parsed_res.get("destination_location")
        route = f"{origin} → {dest}" if origin and dest else None
        return {
            "entity_kind": "trip",
            "trip_id": parsed_res.get("trip_id"),
            "trip_business_id": parsed_res.get("business_id"),
            "vehicle_reg": parsed_res.get("vehicle_reg"),
            "driver_name": parsed_res.get("driver_name"),
            "route": route,
            "status": parsed_res.get("status"),
        }

    if func_name == "investigate_vehicle_issue" and isinstance(parsed_res.get("vehicle"), dict):
        veh = parsed_res["vehicle"]
        recent = (parsed_res.get("trips") or {}).get("recent_trips") or []
        first_trip = recent[0] if recent else None
        route = first_trip.get("route") if isinstance(first_trip, dict) else None
        if isinstance(route, str) and "->" in route:
            route = route.replace("->", "→")
        return {
            "entity_kind": "vehicle",
            "trip_id": first_trip.get("trip_id") if isinstance(first_trip, dict) else None,
            "trip_business_id": first_trip.get("business_id") if isinstance(first_trip, dict) else None,
            "vehicle_reg": veh.get("registration_number"),
            "driver_name": veh.get("assigned_driver_name") or (
                first_trip.get("driver_name") if isinstance(first_trip, dict) else None
            ),
            "route": route,
            "status": veh.get("status"),
        }

    if func_name == "get_vehicle_details" and parsed_res.get("registration_number"):
        recent = parsed_res.get("recent_trips") or []
        first_trip = recent[0] if recent else None
        route = first_trip.get("route") if isinstance(first_trip, dict) else None
        if isinstance(route, str) and "->" in route:
            route = route.replace("->", "→")
        drv = parsed_res.get("assigned_driver") or {}
        return {
            "entity_kind": "vehicle",
            "trip_id": first_trip.get("trip_id") if isinstance(first_trip, dict) else None,
            "trip_business_id": first_trip.get("business_id") if isinstance(first_trip, dict) else None,
            "vehicle_reg": parsed_res.get("registration_number"),
            "driver_name": parsed_res.get("assigned_driver_name") or drv.get("name"),
            "route": route,
            "status": parsed_res.get("status"),
        }

    if func_name == "get_vehicle_location" and parsed_res.get("registration_number"):
        return {
            "entity_kind": "vehicle",
            "vehicle_reg": parsed_res.get("registration_number"),
            "driver_name": parsed_res.get("assigned_driver"),
            "status": parsed_res.get("freshness"),
        }

    if func_name == "list_trips":
        trips = parsed_res.get("trips") or []
        if trips:
            t0 = trips[0]
            origin = t0.get("origin")
            dest = t0.get("destination")
            return {
                "entity_kind": "trip",
                "trip_id": t0.get("trip_id"),
                "trip_business_id": t0.get("business_id"),
                "vehicle_reg": t0.get("vehicle_reg"),
                "driver_name": t0.get("driver_name"),
                "route": f"{origin} → {dest}" if origin and dest else None,
                "status": t0.get("status"),
            }

    if func_name == "recommend_dispatch_assignment":
        top_rec = (parsed_res.get("recommendations") or [None])[0]
        if isinstance(top_rec, dict) and top_rec.get("vehicle_reg"):
            return {
                "entity_kind": "dispatch",
                "vehicle_id": top_rec.get("vehicle_id"),
                "vehicle_reg": top_rec.get("vehicle_reg"),
                "driver_name": top_rec.get("driver_name"),
                "status": str((top_rec.get("breakdown") or {}).get("compliance_status") or "COMPLIANT"),
            }

    if func_name == "get_live_pulse":
        top_ex = (parsed_res.get("top_exceptions") or [None])[0]
        if isinstance(top_ex, dict) and (top_ex.get("vehicle_reg") or top_ex.get("trip_business_id")):
            return {
                "entity_kind": str(top_ex.get("entity_type") or "fleet").lower(),
                "trip_id": int(top_ex["entity_id"])
                if str(top_ex.get("entity_type") or "").upper() == "TRIP" and str(top_ex.get("entity_id") or "").isdigit()
                else None,
                "trip_business_id": top_ex.get("trip_business_id"),
                "vehicle_reg": top_ex.get("vehicle_reg"),
                "driver_name": top_ex.get("driver_name"),
                "status": str(top_ex.get("severity") or "").upper() or None,
            }

    return None


class CopilotToolExecutor:
    """
    Executes operational tools on behalf of CopilotService.
    All operations are strictly bounded to company_id.
    """

    def __init__(self, uow: Any, company_id: int, user_id: str, user_name: str = "Fleet Manager"):
        if hasattr(uow, "execute") and not hasattr(uow, "repositories"):
            from infrastructure.uow import RepositoryRegistry

            class _SessionOnlyUoW:
                def __init__(self, sess: Any):
                    self.session = sess
                    self._session = sess
                    self.repositories = RepositoryRegistry(sess)

            self.uow = _SessionOnlyUoW(uow)
        else:
            self.uow = uow
        self.company_id = int(company_id)
        self.user_id = str(user_id)
        self.user_name = user_name
        self.proposal_manager = TripProposalManager.get_instance()

    def _get_session(self):
        """Safely extracts SQLAlchemy AsyncSession across all UoW flavors."""
        if hasattr(self.uow, "session") and self.uow.session is not None:
            return self.uow.session
        if hasattr(self.uow, "_session") and self.uow._session is not None:
            return self.uow._session
        if hasattr(self.uow, "repositories") and hasattr(self.uow.repositories, "vehicle"):
            return self.uow.repositories.vehicle.db
        raise RuntimeError("No database session available in Unit of Work.")

    @staticmethod
    def _parse_bool(val: Any, default: Optional[bool] = None, param_name: str = "parameter") -> Optional[bool]:
        """
        Parses boolean inputs safely, converting string representations ('true', 'false', '1', '0')
        and treating None / empty values as the default.
        Raises ValueError on malformed inputs.
        """
        if val is None or val == "":
            return default
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            if val == 1:
                return True
            if val == 0:
                return False
            raise ValueError(f"Invalid boolean value for '{param_name}': expected 0 or 1, got {val}")
        if isinstance(val, str):
            s = val.strip().lower()
            if s in ("true", "1", "yes", "t", "y"):
                return True
            if s in ("false", "0", "no", "f", "n"):
                return False
            if s in ("none", "null"):
                return default
            raise ValueError(f"Invalid boolean value for '{param_name}': expected true/false, got '{val}'")
        raise ValueError(f"Invalid type for boolean parameter '{param_name}': expected boolean, got {type(val).__name__}")

    @staticmethod
    def _parse_int(
        val: Any,
        default: Optional[int] = None,
        min_val: Optional[int] = None,
        max_val: Optional[int] = None,
        param_name: str = "parameter"
    ) -> Optional[int]:
        """
        Parses integer inputs safely, converting string representations and validating bounds.
        Treats None / empty values as default.
        Raises ValueError on malformed inputs.
        """
        if val is None or val == "":
            return default
        if isinstance(val, str) and val.strip().lower() in ("none", "null"):
            return default
        try:
            if isinstance(val, bool):
                raise ValueError("Boolean passed for integer")
            if isinstance(val, float):
                if not val.is_integer():
                    raise ValueError("Float with decimal passed for integer")
                parsed = int(val)
            else:
                parsed = int(str(val).strip())
        except (ValueError, TypeError):
            raise ValueError(f"Invalid integer value for '{param_name}': expected integer, got '{val}'")

        if min_val is not None and parsed < min_val:
            parsed = min_val
        if max_val is not None and parsed > max_val:
            parsed = max_val
        return parsed

    @staticmethod
    def _parse_float(
        val: Any,
        default: Optional[float] = None,
        min_val: Optional[float] = None,
        max_val: Optional[float] = None,
        param_name: str = "parameter"
    ) -> Optional[float]:
        """
        Parses float inputs safely, converting string representations and validating bounds.
        Treats None / empty / 'null' values as default.
        Raises ValueError on malformed inputs.
        """
        if val is None or val == "":
            return default
        if isinstance(val, str) and val.strip().lower() in ("none", "null"):
            return default
        try:
            if isinstance(val, bool):
                raise ValueError("Boolean passed for float")
            parsed = float(val)
        except (ValueError, TypeError):
            raise ValueError(f"Invalid numeric value for '{param_name}': expected number, got '{val}'")

        if min_val is not None and parsed < min_val:
            parsed = min_val
        if max_val is not None and parsed > max_val:
            parsed = max_val
        return parsed

    @staticmethod
    def _parse_str(val: Any, default: Optional[str] = None, param_name: str = "parameter") -> Optional[str]:
        """
        Parses string inputs safely, stripping whitespace and converting None / empty to default.
        """
        if val is None:
            return default
        if isinstance(val, str):
            s = val.strip()
            if not s or s.lower() in ("null", "none"):
                return default
            return s
        s = str(val).strip()
        return s if s else default

    async def execute(self, tool_name: str, args: Dict[str, Any]) -> str:
        """Central read-only tool dispatcher with strict Pydantic validation, tenant locks, and PII redaction."""
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return json.dumps({"error": "Validation Error", "message": "Tool arguments must be a JSON object."})
        try:
            # Never trust or accept tenant overrides supplied by the LLM
            if "company_id" in args:
                provided_cid = args.get("company_id")
                if provided_cid is not None and str(provided_cid).strip() != str(self.company_id):
                    raise PermissionError("Cross-tenant 'company_id' override is forbidden.")
                raise PermissionError("Parameter 'company_id' is not accepted; tenant isolation is server-enforced.")

            if tool_name in _BLOCKED_MUTATION_TOOLS or tool_name not in READ_ONLY_COPILOT_TOOLS:
                raise PermissionError(f"Tool '{tool_name}' is not permitted: Copilot operates in strictly read-only mode.")

            schema_cls = TOOL_ARGUMENT_SCHEMAS[tool_name]
            validated = schema_cls.model_validate(args)

            if tool_name == "get_fleet_summary":
                result_json = await self._get_fleet_summary()
            elif tool_name == "list_vehicles":
                result_json = await self._list_vehicles(
                    status=validated.status, search=validated.search, limit=validated.limit or 20
                )
            elif tool_name == "get_vehicle_details":
                result_json = await self._get_vehicle_details(
                    vehicle_id=validated.vehicle_id, query=validated.query
                )
            elif tool_name == "get_vehicle_location":
                result_json = await self._get_vehicle_location(
                    vehicle_id=validated.vehicle_id, query=validated.query
                )
            elif tool_name == "list_drivers":
                result_json = await self._list_drivers(
                    is_active=validated.is_active,
                    available_only=bool(validated.available_only),
                    search=validated.search,
                    limit=validated.limit or 20,
                )
            elif tool_name == "list_trips":
                result_json = await self._list_trips(
                    status=validated.status, search=validated.search, limit=validated.limit or 20
                )
            elif tool_name == "get_trip_details":
                result_json = await self._get_trip_details(
                    trip_id=validated.trip_id, trip_business_id=validated.trip_business_id
                )
            elif tool_name == "get_fleet_health":
                result_json = await self._get_fleet_health()
            elif tool_name == "get_fleet_anomalies":
                result_json = await self._get_fleet_anomalies(
                    category=validated.category,
                    min_severity=validated.min_severity,
                    limit=validated.limit or 10,
                )
            elif tool_name == "analyze_fuel_efficiency":
                result_json = await self._analyze_fuel_efficiency(
                    vehicle_id=validated.vehicle_id,
                    query=validated.query,
                    period_days=validated.period_days or 30,
                    compare_previous=True if validated.compare_previous is None else validated.compare_previous,
                )
            elif tool_name == "get_maintenance_priorities":
                result_json = await self._get_maintenance_priorities(
                    status_filter=validated.status_filter, limit=validated.limit or 10
                )
            elif tool_name == "analyze_trip_performance":
                result_json = await self._analyze_trip_performance(
                    trip_id=validated.trip_id,
                    status=validated.status,
                    days=validated.days or 30,
                    limit=validated.limit or 10,
                )
            elif tool_name == "get_data_quality_findings":
                result_json = await self._get_data_quality_findings(limit=validated.limit or 15)
            elif tool_name == "get_trip_intelligence":
                result_json = await self._get_trip_intelligence(validated.trip_id)
            elif tool_name == "get_vehicle_summary":
                result_json = await self._get_vehicle_summary(validated.vehicle_id)
            elif tool_name == "get_related_evidence":
                result_json = await self._get_related_evidence(validated.entity_type, validated.entity_id)
            elif tool_name == "get_expiring_documents":
                result_json = await self._get_expiring_documents()
            elif tool_name == "get_expense_analytics":
                result_json = await self._get_expense_analytics()
            elif tool_name == "list_expenses":
                result_json = await self._list_expenses(
                    category=validated.category,
                    vehicle_id=validated.vehicle_id,
                    driver_id=validated.driver_id,
                    limit=validated.limit or 10,
                )
            elif tool_name == "investigate_vehicle_issue":
                result_json = await self._investigate_vehicle_issue(
                    vehicle_identifier=validated.vehicle_identifier,
                    period_days=validated.period_days,
                    focus=validated.focus,
                )
            elif tool_name == "draft_fuel_expense":
                result_json = await self._draft_fuel_expense(
                    vehicle_identifier=validated.vehicle_identifier,
                    amount_inr=validated.amount_inr,
                    liters=validated.liters,
                    pump_name=validated.pump_name,
                    odometer_km=validated.odometer_km,
                )
            elif tool_name == "get_ulip_compliance_and_tolls":
                result_json = await self._get_ulip_compliance_and_tolls(
                    vehicle_identifier=validated.vehicle_identifier,
                    period_days=validated.period_days,
                )
            elif tool_name == "get_live_pulse":
                result_json = await self._get_live_pulse(limit=validated.limit or 5)
            elif tool_name == "recommend_dispatch_assignment":
                result_json = await self._recommend_dispatch_assignment(
                    origin_city=validated.origin_city,
                    destination_city=validated.destination_city,
                    origin_lat=validated.origin_lat,
                    origin_lng=validated.origin_lng,
                    required_vehicle_class=validated.required_vehicle_class,
                    limit=validated.limit,
                )
            else:
                raise PermissionError(f"Unknown or disallowed tool: '{tool_name}'")

            if tool_name in (
                "get_fleet_health",
                "get_fleet_anomalies",
                "analyze_fuel_efficiency",
                "get_maintenance_priorities",
                "analyze_trip_performance",
                "get_data_quality_findings",
            ):
                from services.operational_memory_service import enrich_intelligence_payload_dict

                enriched_payload = await enrich_intelligence_payload_dict(
                    session=self._get_session(),
                    company_id=self.company_id,
                    payload=json.loads(result_json),
                )
                result_json = json.dumps(enriched_payload)

            return redact_tool_result_json(result_json)

        except ValidationError as ve:
            logger.warning(f"Pydantic validation error in tool '{tool_name}': {ve}")
            return json.dumps({
                "error": "Validation Error",
                "message": f"Parameters for tool '{tool_name}' failed schema validation.",
            })
        except ValueError as ve:
            logger.warning(f"Parameter validation error in tool '{tool_name}': {ve}")
            return json.dumps({
                "error": "Validation Error",
                "message": f"Parameters for tool '{tool_name}' were invalid. Please provide valid arguments.",
            })
        except PermissionError as pe:
            logger.warning(f"Security boundary violation in tool {tool_name}: {pe}")
            return json.dumps({"error": "Permission Denied", "detail": str(pe)})
        except Exception as e:
            logger.error(f"Error executing tool {tool_name}: {e}", exc_info=True)
            return json.dumps({"error": "Tool Execution Error", "detail": "An internal tool execution error occurred."})

    # --------------------------------------------------------------------------
    # READ-ONLY OPERATIONS
    # --------------------------------------------------------------------------

    async def _hydrate_vehicle_and_driver_maps(
        self,
        session: Any,
        vehicle_ids: Sequence[Any] = (),
        driver_ids: Sequence[Any] = (),
    ) -> Tuple[Dict[int, Vehicle], Dict[int, Driver]]:
        """Batch-fetch tenant-scoped Vehicle and Driver maps without N+1 queries."""
        vids = {int(v) for v in vehicle_ids if v is not None and str(v).isdigit()}
        dids = {int(d) for d in driver_ids if d is not None and str(d).isdigit()}
        vehicles_by_id: Dict[int, Vehicle] = {}
        drivers_by_id: Dict[int, Driver] = {}

        if vids:
            v_res = await session.execute(
                select(Vehicle).where(
                    Vehicle.company_id == self.company_id,
                    Vehicle.id.in_(vids),
                )
            )
            for v in v_res.scalars().all():
                vehicles_by_id[v.id] = v

        extra_dids = {
            int(v.assigned_driver_id)
            for v in vehicles_by_id.values()
            if getattr(v, "assigned_driver_id", None) is not None
        }
        all_dids = dids | extra_dids
        if all_dids:
            d_res = await session.execute(
                select(Driver).where(
                    Driver.company_id == self.company_id,
                    Driver.id.in_(all_dids),
                )
            )
            for d in d_res.scalars().all():
                drivers_by_id[d.id] = d

        return vehicles_by_id, drivers_by_id

    async def _get_fleet_summary(self) -> str:
        session = self._get_session()

        # Vehicle counts by status
        veh_stmt = (
            select(Vehicle.status, func.count(Vehicle.id))
            .where(Vehicle.company_id == self.company_id)
            .group_by(Vehicle.status)
        )
        veh_res = await session.execute(veh_stmt)
        status_counts = {"ACTIVE": 0, "INACTIVE": 0, "MAINTENANCE": 0}
        total_vehicles = 0
        for st, count in veh_res:
            key = st.value if hasattr(st, "value") else str(st)
            status_counts[key] = count
            total_vehicles += count

        # Active trips
        trip_stmt = (
            select(func.count(Trip.id))
            .where(Trip.company_id == self.company_id, Trip.status == TripStatus.IN_PROGRESS)
        )
        active_trips_res = await session.execute(trip_stmt)
        active_trips = active_trips_res.scalar_one_or_none() or 0

        # Active drivers
        driver_stmt = (
            select(func.count(Driver.id))
            .where(Driver.company_id == self.company_id, Driver.status == DriverStatus.ACTIVE)
        )
        active_drivers_res = await session.execute(driver_stmt)
        active_drivers = active_drivers_res.scalar_one_or_none() or 0

        summary = {
            "company_id": self.company_id,
            "total_vehicles": total_vehicles,
            "active_vehicles": status_counts.get("ACTIVE", 0),
            "inactive_vehicles": status_counts.get("INACTIVE", 0),
            "maintenance_vehicles": status_counts.get("MAINTENANCE", 0),
            "vehicles_by_status": status_counts,
            "active_trips_in_progress": active_trips,
            "active_drivers": active_drivers
        }
        return json.dumps(summary)

    async def _list_vehicles(
        self,
        status: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 20
    ) -> str:
        vehicles = await self.uow.repositories.vehicle.search_vehicles(
            company_id=self.company_id,
            status=status,
            search=search,
            limit=min(limit or 20, 100)
        )

        session = self._get_session()
        _, drivers_by_id = await self._hydrate_vehicle_and_driver_maps(
            session,
            driver_ids=[v.assigned_driver_id for v in vehicles if v.assigned_driver_id],
        )

        records = []
        for v in vehicles:
            st = v.status.value if hasattr(v.status, "value") else str(v.status)
            drv = drivers_by_id.get(v.assigned_driver_id) if v.assigned_driver_id else None
            records.append({
                "vehicle_id": v.id,
                "registration_number": v.registration_number,
                "make": v.make,
                "model": v.model,
                "year": v.year,
                "status": st,
                "fuel_type": v.fuel_type,
                "assigned_driver_id": v.assigned_driver_id,
                "assigned_driver_name": drv.name if drv else None,
            })

        return json.dumps({
            "total_count": len(records),
            "vehicles": records
        })

    async def _get_vehicle_details(
        self,
        vehicle_id: Optional[int] = None,
        query: Optional[str] = None
    ) -> str:
        session = self._get_session()

        vehicle: Optional[Vehicle] = None
        if vehicle_id is not None:
            vehicle = await self.uow.repositories.vehicle.get_vehicle_by_id(int(vehicle_id), self.company_id)
            if not vehicle:
                return json.dumps({"error": f"Vehicle ID {vehicle_id} not found in your fleet."})
        elif query:
            all_vehicles = await self.uow.repositories.vehicle.search_vehicles(
                company_id=self.company_id,
                limit=100
            )
            res = CopilotEntityResolver.resolve_vehicle(all_vehicles, query)
            if res["status"] == "EXACT":
                vehicle = res["vehicle"]
            elif res["status"] == "AMBIGUOUS":
                candidates = [
                    {"vehicle_id": c.id, "registration_number": c.registration_number, "label": f"{c.make or ''} {c.model or ''}".strip()}
                    for c in res["candidates"]
                ]
                return json.dumps({
                    "status": "AMBIGUOUS",
                    "message": f"Multiple vehicles matched '{query}'. Please specify which vehicle you mean.",
                    "matching_choices": candidates
                })
            else:
                available = [
                    {"vehicle_id": v.id, "registration_number": v.registration_number, "label": f"{v.make or ''} {v.model or ''}".strip()}
                    for v in res.get("available", [])
                ]
                return json.dumps({
                    "status": "NOT_FOUND",
                    "message": f"Could not find vehicle '{query}' in your fleet.",
                    "available_vehicles": available
                })
        else:
            return json.dumps({"error": "Either vehicle_id or query must be provided."})

        # Fetch assigned driver details
        driver_info = None
        if vehicle.assigned_driver_id:
            driver = await session.get(Driver, vehicle.assigned_driver_id)
            if driver and driver.company_id == self.company_id:
                driver_info = {
                    "driver_id": driver.id,
                    "name": driver.name,
                    "duty_status": driver.duty_status.value if driver.duty_status else None
                }

        # Fetch recent trips (strictly scoped to self.company_id)
        raw_trips = await self.uow.repositories.trip.get_trips_by_vehicle(vehicle.id, limit=3)
        trips = [t for t in raw_trips if t.company_id == self.company_id]

        # Query maintenance records and repair tickets for diagnostic assessment (tenant-scoped)
        maint_stmt = (
            select(MaintenanceRecord)
            .where(
                MaintenanceRecord.vehicle_id == vehicle.id,
                MaintenanceRecord.company_id == self.company_id,
            )
            .order_by(desc(MaintenanceRecord.id))
            .limit(3)
        )
        maint_res = await session.execute(maint_stmt)
        maint_records = maint_res.scalars().all()

        ticket_stmt = (
            select(Ticket)
            .join(Driver, Ticket.driver_id == Driver.id)
            .where(
                Ticket.vehicle_id == vehicle.id,
                Driver.company_id == self.company_id,
            )
            .order_by(desc(Ticket.id))
            .limit(3)
        )
        ticket_res = await session.execute(ticket_stmt)
        tickets = ticket_res.scalars().all()

        active_issues = []
        for m in maint_records:
            tasks = [t.task_type.value for t in m.tasks] if hasattr(m, 'tasks') and m.tasks else []
            active_issues.append({
                "type": "MAINTENANCE_RECORD",
                "business_id": m.business_id,
                "status": m.status.value if hasattr(m.status, 'value') else str(m.status),
                "category": m.category.value if hasattr(m.category, 'value') else str(m.category),
                "workshop": m.workshop,
                "tasks": tasks
            })
        for tk in tickets:
            active_issues.append({
                "type": "REPAIR_TICKET",
                "issue_type": tk.issue_type,
                "amount": tk.amount,
                "status": tk.status.value if hasattr(tk.status, 'value') else str(tk.status)
            })

        records_sufficient = len(active_issues) > 0
        if vehicle.status == VehicleStatus.MAINTENANCE:
            if not records_sufficient:
                diagnostic_notes = (
                    f"Vehicle {vehicle.registration_number} status is set to MAINTENANCE, "
                    "but there are no specific work orders, diagnostic logs, or repair tickets in the database. "
                    "Available records are insufficient to determine the specific failure or cause."
                )
            else:
                diagnostic_notes = f"Vehicle is in MAINTENANCE with {len(active_issues)} logged maintenance/repair record(s)."
        else:
            diagnostic_notes = "Vehicle is currently in operational status with no critical maintenance flags."

        _, trip_drivers = await self._hydrate_vehicle_and_driver_maps(
            session,
            driver_ids=[t.driver_id for t in trips if t.driver_id],
        )

        v_status = vehicle.status.value if hasattr(vehicle.status, "value") else str(vehicle.status)
        details = {
            "vehicle_id": vehicle.id,
            "registration_number": vehicle.registration_number,
            "make": vehicle.make,
            "model": vehicle.model,
            "year": vehicle.year,
            "tank_capacity": vehicle.tank_capacity,
            "status": v_status,
            "fuel_type": vehicle.fuel_type,
            "assigned_driver": driver_info,
            "assigned_driver_name": driver_info["name"] if driver_info else None,
            "recent_trips": [
                {
                    "trip_id": t.id,
                    "business_id": t.trip_id,
                    "vehicle_reg": vehicle.registration_number,
                    "driver_name": trip_drivers[t.driver_id].name if t.driver_id in trip_drivers else None,
                    "route": f"{t.origin_location} -> {t.destination_location}",
                    "status": t.status.value if hasattr(t.status, "value") else str(t.status)
                }
                for t in trips
            ],
            "diagnostic_assessment": {
                "status": v_status,
                "records_sufficient": records_sufficient,
                "logged_issues": active_issues,
                "diagnostic_notes": diagnostic_notes
            }
        }
        return json.dumps(details)

    async def _resolve_single_vehicle_location(self, vehicle: Vehicle) -> Dict[str, Any]:
        """Resolves GPS telemetry and evaluates freshness for a single vehicle."""
        session = self._get_session()

        driver: Optional[Driver] = None
        if vehicle.assigned_driver_id:
            d = await session.get(Driver, vehicle.assigned_driver_id)
            if d and d.company_id == self.company_id:
                driver = d

        # Check in-progress trip if no assigned driver
        if not driver:
            active_trip_stmt = (
                select(Trip)
                .where(
                    Trip.vehicle_id == vehicle.id,
                    Trip.company_id == self.company_id,
                    Trip.status == TripStatus.IN_PROGRESS
                )
                .order_by(desc(Trip.id))
                .limit(1)
            )
            active_trip_res = await session.execute(active_trip_stmt)
            active_trip = active_trip_res.scalar_one_or_none()
            if active_trip and active_trip.driver_id:
                d = await session.get(Driver, active_trip.driver_id)
                if d and d.company_id == self.company_id:
                    driver = d

        lat: Optional[float] = None
        lng: Optional[float] = None
        loc_time: Optional[datetime] = None
        source: str = "PHONE_GPS"
        speed: Optional[float] = None
        accuracy: Optional[float] = None

        if driver:
            loc_stmt = (
                select(DriverLocation)
                .where(
                    DriverLocation.driver_id == driver.id,
                    DriverLocation.company_id == self.company_id
                )
                .order_by(desc(DriverLocation.timestamp))
                .limit(1)
            )
            loc_res = await session.execute(loc_stmt)
            recent_loc = loc_res.scalar_one_or_none()

            if recent_loc:
                lat = recent_loc.latitude
                lng = recent_loc.longitude
                loc_time = recent_loc.timestamp
                source = recent_loc.source.value if hasattr(recent_loc.source, "value") else str(recent_loc.source)
                speed = recent_loc.speed
                accuracy = recent_loc.accuracy
            elif driver.last_known_lat is not None and driver.last_known_lng is not None:
                lat = driver.last_known_lat
                lng = driver.last_known_lng
                loc_time = driver.last_location_at
                source = "PHONE_GPS"

        # Check hardware asset tracker as fallback
        if lat is None:
            asset_stmt = (
                select(Asset)
                .where(
                    Asset.current_vehicle_id == vehicle.id,
                    Asset.company_id == self.company_id,
                    Asset.asset_type == AssetType.GPS_DEVICE
                )
                .limit(1)
            )
            asset_res = await session.execute(asset_stmt)
            gps_asset = asset_res.scalar_one_or_none()
            if gps_asset:
                source = "HARDWARE_GPS"

        # Handle Unavailable Location
        if lat is None or lng is None:
            return {
                "vehicle_id": vehicle.id,
                "registration_number": vehicle.registration_number,
                "make_model": f"{vehicle.make or ''} {vehicle.model or ''}".strip(),
                "has_location": False,
                "freshness": "UNAVAILABLE",
                "message": (
                    f"No GPS coordinates available for vehicle {vehicle.registration_number}. "
                    "The vehicle currently has no active GPS telemetry or reporting driver."
                )
            }

        # Evaluate Staleness & Timezone Safety
        now = datetime.now(timezone.utc)
        if loc_time:
            if loc_time.tzinfo is None:
                loc_time = loc_time.replace(tzinfo=timezone.utc)
            raw_age = (now - loc_time).total_seconds()

            if raw_age < -60.0:  # Future timestamp / clock skew (> 60s in future)
                age_seconds = raw_age
                freshness = "FUTURE_TIMESTAMP"
                is_stale = True
                future_min = round(abs(raw_age) / 60.0, 1)
                freshness_label = f"Invalid Future Timestamp ({future_min} minutes in future)"
            elif raw_age < 0.0:  # Minor clock skew within 60s
                age_seconds = 0.0
                freshness = "FRESH"
                is_stale = False
                freshness_label = "Live GPS (Recent update)"
            elif raw_age <= GPS_FRESH_THRESHOLD_SECONDS:  # <= 15 minutes (900s)
                age_seconds = raw_age
                freshness = "FRESH"
                is_stale = False
                freshness_label = "Live GPS (Recent update)"
            elif raw_age <= GPS_STALE_MAX_WINDOW_SECONDS:  # > 15m and <= 24 hours
                age_seconds = raw_age
                freshness = "STALE"
                is_stale = True
                minutes_ago = round(raw_age / 60.0, 1)
                freshness_label = f"Stale GPS (Last-Known Location: {minutes_ago} minutes ago)"
            else:  # > 24 hours
                age_seconds = raw_age
                freshness = "VERY_STALE"
                is_stale = True
                hours_ago = round(raw_age / 3600.0, 1)
                freshness_label = f"Very Stale GPS (Last-Known Location: {hours_ago} hours ago)"
        else:
            age_seconds = None
            freshness = "STALE"
            is_stale = True
            freshness_label = "Stale GPS (Timestamp missing - Last-Known Location)"

        address_str = f"Coordinates: {lat:.5f}, {lng:.5f}"
        location_type = "CURRENT_POSITION" if freshness == "FRESH" else "LAST_KNOWN_LOCATION"

        return {
            "vehicle_id": vehicle.id,
            "registration_number": vehicle.registration_number,
            "make_model": f"{vehicle.make or ''} {vehicle.model or ''}".strip(),
            "has_location": True,
            "latitude": lat,
            "longitude": lng,
            "address": address_str,
            "timestamp": loc_time.isoformat() if loc_time else None,
            "age_seconds": round(age_seconds, 1) if loc_time else None,
            "freshness": freshness,
            "freshness_label": freshness_label,
            "is_stale": is_stale,
            "is_last_known": freshness != "FRESH",
            "location_type": location_type,
            "source": source,
            "speed_kmh": round(speed * 3.6, 1) if speed else None,
            "accuracy_meters": accuracy,
            "assigned_driver": driver.name if driver else None
        }

    async def _get_vehicle_location(
        self,
        vehicle_id: Optional[int] = None,
        query: Optional[str] = None
    ) -> str:
        # Check fleet-wide multi-vehicle queries: "all", "both", "fleet", "*"
        if query and query.lower().strip() in ("all", "both", "fleet", "*"):
            all_vehicles = await self.uow.repositories.vehicle.search_vehicles(
                company_id=self.company_id,
                limit=100
            )
            locations = []
            for v in all_vehicles:
                loc = await self._resolve_single_vehicle_location(v)
                locations.append(loc)
            return json.dumps({
                "total_count": len(locations),
                "locations": locations
            })

        # 1. Resolve vehicle
        vehicle: Optional[Vehicle] = None
        if vehicle_id is not None:
            vehicle = await self.uow.repositories.vehicle.get_vehicle_by_id(int(vehicle_id), self.company_id)
            if not vehicle:
                return json.dumps({
                    "error": f"Vehicle ID {vehicle_id} not found in your fleet.",
                    "has_location": False,
                    "freshness": "UNAVAILABLE"
                })
        elif query:
            all_vehicles = await self.uow.repositories.vehicle.search_vehicles(
                company_id=self.company_id,
                limit=100
            )
            res = CopilotEntityResolver.resolve_vehicle(all_vehicles, query)
            if res["status"] == "EXACT":
                vehicle = res["vehicle"]
            elif res["status"] == "AMBIGUOUS":
                candidates = [
                    {"vehicle_id": c.id, "registration_number": c.registration_number, "label": f"{c.make or ''} {c.model or ''}".strip()}
                    for c in res["candidates"]
                ]
                return json.dumps({
                    "status": "AMBIGUOUS",
                    "message": f"Multiple vehicles matched '{query}'. Please select one to view its location.",
                    "choices": candidates
                })
            else:
                return json.dumps({
                    "status": "NOT_FOUND",
                    "message": f"Vehicle '{query}' could not be identified in your fleet.",
                    "has_location": False,
                    "freshness": "UNAVAILABLE"
                })
        else:
            return json.dumps({"error": "Either vehicle_id or query must be provided."})

        # Resolve location for the identified vehicle
        loc_data = await self._resolve_single_vehicle_location(vehicle)
        return json.dumps(loc_data)

    async def _list_drivers(
        self,
        is_active: Optional[bool] = None,
        available_only: Optional[bool] = None,
        search: Optional[str] = None,
        limit: int = 20
    ) -> str:
        session = self._get_session()
        query = select(Driver).where(Driver.company_id == self.company_id)

        if is_active is not None:
            if is_active:
                query = query.where(Driver.status == DriverStatus.ACTIVE)
            else:
                query = query.where(Driver.status != DriverStatus.ACTIVE)

        if search and search.strip():
            term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    Driver.name.ilike(term),
                    Driver.phone_number.ilike(term),
                    Driver.employee_id.ilike(term)
                )
            )

        query = query.order_by(Driver.name).limit(min(limit or 20, 100))
        result = await session.execute(query)
        drivers = result.scalars().all()

        # Query in-progress trips to identify busy drivers
        active_trips_stmt = (
            select(Trip)
            .where(
                Trip.company_id == self.company_id,
                Trip.status == TripStatus.IN_PROGRESS,
                Trip.driver_id.isnot(None)
            )
        )
        active_trips_res = await session.execute(active_trips_stmt)
        busy_driver_trips = {t.driver_id: t for t in active_trips_res.scalars().all()}

        records = []
        for d in drivers:
            st = d.status.value if hasattr(d.status, "value") else str(d.status)
            duty = d.duty_status.value if d.duty_status else "UNKNOWN"
            is_busy = d.id in busy_driver_trips
            is_driver_active = (d.status == DriverStatus.ACTIVE)
            is_available = is_driver_active and (not is_busy)

            if available_only and not is_available:
                continue

            active_trip_info = None
            if is_busy:
                bt = busy_driver_trips[d.id]
                active_trip_info = {
                    "trip_id": bt.id,
                    "business_id": bt.trip_id,
                    "route": f"{bt.origin_location} -> {bt.destination_location}"
                }

            rec = {
                "driver_id": d.id,
                "name": d.name,
                "employee_id": d.employee_id,
                "status": st,
                "duty_status": duty,
                "is_available": is_available,
                "availability_status": "AVAILABLE" if is_available else ("BUSY_ON_TRIP" if is_busy else "INACTIVE"),
                "active_trip": active_trip_info
            }

            records.append(rec)

        return json.dumps({
            "total_count": len(records),
            "available_count": sum(1 for r in records if r["is_available"]),
            "busy_count": sum(1 for r in records if r["availability_status"] == "BUSY_ON_TRIP"),
            "drivers": records
        })

    async def _list_trips(
        self,
        status: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 20
    ) -> str:
        parsed_status = None
        if status and status.upper() != "ALL":
            try:
                parsed_status = TripStatus(status.upper())
            except ValueError:
                pass

        trips = await self.uow.repositories.trip.search_trips(
            company_id=self.company_id,
            status=parsed_status,
            search=search,
            limit=min(limit or 20, 100)
        )

        session = self._get_session()
        veh_map, drv_map = await self._hydrate_vehicle_and_driver_maps(
            session,
            vehicle_ids=[t.vehicle_id for t in trips if t.vehicle_id],
            driver_ids=[t.driver_id for t in trips if t.driver_id],
        )

        records = []
        for t in trips:
            st = t.status.value if hasattr(t.status, "value") else str(t.status)
            v_obj = veh_map.get(t.vehicle_id) if t.vehicle_id else None
            d_obj = drv_map.get(t.driver_id) if t.driver_id else None
            records.append({
                "trip_id": t.id,
                "business_id": t.trip_id,
                "origin": t.origin_location,
                "destination": t.destination_location,
                "status": st,
                "vehicle_id": t.vehicle_id,
                "vehicle_reg": v_obj.registration_number if v_obj else None,
                "driver_id": t.driver_id,
                "driver_name": d_obj.name if d_obj else None,
                "planned_start_time": t.planned_start_time.isoformat() if t.planned_start_time else None,
                "planned_distance": t.planned_distance
            })

        return json.dumps({
            "total_count": len(records),
            "trips": records
        })

    async def _get_trip_details(
        self,
        trip_id: Optional[int] = None,
        trip_business_id: Optional[str] = None
    ) -> str:
        trip: Optional[Trip] = None
        if trip_id is not None:
            trip = await self.uow.repositories.trip.get_trip_by_id(int(trip_id))
        elif trip_business_id:
            trip = await self.uow.repositories.trip.get_trip_by_business_id(trip_business_id.strip())

        if not trip:
            return json.dumps({"error": "Trip not found."})

        # Multi-tenancy check
        if trip.company_id != self.company_id:
            raise PermissionError("Unauthorized access to trip outside your fleet.")

        session = self._get_session()
        veh_map, drv_map = await self._hydrate_vehicle_and_driver_maps(
            session,
            vehicle_ids=[trip.vehicle_id] if trip.vehicle_id else [],
            driver_ids=[trip.driver_id] if trip.driver_id else [],
        )
        v_obj = veh_map.get(trip.vehicle_id) if trip.vehicle_id else None
        d_obj = drv_map.get(trip.driver_id) if trip.driver_id else None

        st = trip.status.value if hasattr(trip.status, "value") else str(trip.status)
        return json.dumps({
            "trip_id": trip.id,
            "business_id": trip.trip_id,
            "status": st,
            "origin_location": trip.origin_location,
            "destination_location": trip.destination_location,
            "vehicle_id": trip.vehicle_id,
            "vehicle_reg": v_obj.registration_number if v_obj else None,
            "driver_id": trip.driver_id,
            "driver_name": d_obj.name if d_obj else None,
            "planned_start_time": trip.planned_start_time.isoformat() if trip.planned_start_time else None,
            "actual_start_time": trip.actual_start_time.isoformat() if trip.actual_start_time else None,
            "planned_distance": trip.planned_distance,
            "actual_distance": trip.actual_distance,
            "revenue": trip.revenue
        })

    # --------------------------------------------------------------------------
    # WRITE OPERATIONS: CONTROLLED TRIP SCHEDULING (PROPOSAL -> CONFIRMATION)
    # --------------------------------------------------------------------------

    async def _prepare_trip_proposal(self, args: Dict[str, Any]) -> str:
        session = self._get_session()

        vehicle_query = self._parse_str(args.get("vehicle_query"), default=None, param_name="vehicle_query")
        origin = self._parse_str(args.get("origin"), default=None, param_name="origin")
        destination = self._parse_str(args.get("destination"), default=None, param_name="destination")
        planned_start_time = self._parse_str(args.get("planned_start_time"), default=None, param_name="planned_start_time")
        driver_query = self._parse_str(args.get("driver_query"), default=None, param_name="driver_query")
        planned_distance_km = self._parse_float(args.get("planned_distance_km"), default=None, min_val=0.0, param_name="planned_distance_km")
        revenue = self._parse_float(args.get("revenue"), default=None, min_val=0.0, param_name="revenue")

        if not vehicle_query or not origin or not destination or not planned_start_time:
            return json.dumps({
                "status": "MISSING_INFORMATION",
                "error": "Missing required details. Please specify vehicle, origin, destination, and departure time."
            })

        # 1. Resolve Vehicle
        all_vehicles = await self.uow.repositories.vehicle.search_vehicles(
            company_id=self.company_id,
            limit=100
        )
        v_res = CopilotEntityResolver.resolve_vehicle(all_vehicles, vehicle_query)
        if v_res["status"] == "AMBIGUOUS":
            return json.dumps({
                "status": "AMBIGUOUS_VEHICLE",
                "message": f"Multiple vehicles matched '{vehicle_query}'. Please choose one to proceed.",
                "choices": [
                    {"vehicle_id": v.id, "registration_number": v.registration_number, "make": v.make}
                    for v in v_res["candidates"]
                ]
            })
        elif v_res["status"] == "NOT_FOUND":
            return json.dumps({
                "status": "VEHICLE_NOT_FOUND",
                "message": f"Could not find vehicle '{vehicle_query}' in your authorized fleet.",
                "available": [
                    {"vehicle_id": v.id, "registration_number": v.registration_number}
                    for v in v_res.get("available", [])
                ]
            })

        vehicle: Vehicle = v_res["vehicle"]

        # 2. Check Vehicle Constraints & Availability
        if vehicle.status == VehicleStatus.MAINTENANCE:
            return json.dumps({
                "status": "CONSTRAINT_VIOLATION",
                "error": f"Vehicle {vehicle.registration_number} is currently in MAINTENANCE status and cannot be scheduled."
            })

        # Check for active trip
        active_trip_stmt = (
            select(Trip)
            .where(
                Trip.vehicle_id == vehicle.id,
                Trip.company_id == self.company_id,
                Trip.status == TripStatus.IN_PROGRESS
            )
            .limit(1)
        )
        active_trip_res = await session.execute(active_trip_stmt)
        if active_trip_res.scalar_one_or_none():
            return json.dumps({
                "status": "VEHICLE_BUSY",
                "error": f"Vehicle {vehicle.registration_number} is currently on an active trip (IN_PROGRESS)."
            })

        # 3. Resolve Driver
        driver: Optional[Driver] = None
        if driver_query:
            norm_dq = driver_query.lower().strip()
            if norm_dq in ("available", "any", "first available", "first_available", "auto") or "available" in norm_dq:
                # Find first active driver not currently on an active in-progress trip
                active_trips_stmt = (
                    select(Trip.driver_id)
                    .where(
                        Trip.company_id == self.company_id,
                        Trip.status == TripStatus.IN_PROGRESS,
                        Trip.driver_id.isnot(None)
                    )
                )
                busy_ids_res = await session.execute(active_trips_stmt)
                busy_driver_ids = set(busy_ids_res.scalars().all())

                all_drivers = await self.uow.repositories.driver.search_drivers(
                    company_id=self.company_id,
                    is_active=True,
                    limit=50
                )
                available_candidates = [d for d in all_drivers if d.id not in busy_driver_ids]
                if not available_candidates:
                    return json.dumps({
                        "status": "NO_AVAILABLE_DRIVERS",
                        "error": "No available drivers currently in fleet (all active drivers are currently on trips or none exist)."
                    })
                driver = available_candidates[0]
            else:
                all_drivers = await self.uow.repositories.driver.search_drivers(
                    company_id=self.company_id,
                    limit=100
                )
                d_res = CopilotEntityResolver.resolve_driver(all_drivers, driver_query)
                if d_res["status"] == "AMBIGUOUS":
                    return json.dumps({
                        "status": "AMBIGUOUS_DRIVER",
                        "message": f"Multiple drivers matched '{driver_query}'. Please select one.",
                        "choices": [{"driver_id": d.id, "name": d.name} for d in d_res["candidates"]]
                    })
                elif d_res["status"] == "NOT_FOUND":
                    return json.dumps({
                        "status": "DRIVER_NOT_FOUND",
                        "error": f"Driver '{driver_query}' was not found in your fleet."
                    })
                driver = d_res["driver"]
        elif vehicle.assigned_driver_id:
            driver = await session.get(Driver, vehicle.assigned_driver_id)

        if driver:
            if driver.status != DriverStatus.ACTIVE:
                return json.dumps({
                    "status": "DRIVER_UNAVAILABLE",
                    "error": f"Driver {driver.name} is not in ACTIVE status."
                })
            # Verify driver is not on an active in-progress trip
            active_driver_trip_stmt = (
                select(Trip)
                .where(
                    Trip.company_id == self.company_id,
                    Trip.driver_id == driver.id,
                    Trip.status == TripStatus.IN_PROGRESS
                )
                .limit(1)
            )
            busy_driver_trip_res = await session.execute(active_driver_trip_stmt)
            busy_trip = busy_driver_trip_res.scalar_one_or_none()
            if busy_trip:
                return json.dumps({
                    "status": "DRIVER_BUSY",
                    "error": f"Driver {driver.name} is currently assigned to an active trip ({busy_trip.trip_id}: {busy_trip.origin_location} -> {busy_trip.destination_location})."
                })

        # 4. Create Proposal
        proposal = self.proposal_manager.create_proposal(
            company_id=self.company_id,
            user_id=self.user_id,
            vehicle_id=vehicle.id,
            vehicle_registration=vehicle.registration_number,
            driver_id=driver.id if driver else None,
            driver_name=driver.name if driver else None,
            origin_location=origin.strip(),
            destination_location=destination.strip(),
            planned_start_time=planned_start_time.strip(),
            planned_distance_km=planned_distance_km,
            revenue=revenue,
        )

        return json.dumps({
            "status": "PROPOSAL_READY",
            "requires_confirmation": True,
            "proposal_id": proposal.proposal_id,
            "summary": {
                "vehicle": f"{vehicle.registration_number} ({vehicle.make or ''} {vehicle.model or ''})".strip(),
                "driver": driver.name if driver else "Unassigned",
                "origin": proposal.origin_location,
                "destination": proposal.destination_location,
                "planned_departure": proposal.planned_start_time,
                "planned_distance_km": proposal.planned_distance_km,
                "revenue": proposal.revenue,
                "expires_at": proposal.expires_at.isoformat()
            },
            "confirmation_prompt": (
                f"Trip proposal created (ID: {proposal.proposal_id}). "
                f"Details: Vehicle {proposal.vehicle_registration}, Route {proposal.origin_location} -> {proposal.destination_location}, Departure {proposal.planned_start_time}. "
                "Explicit confirmation required: Please confirm or cancel this trip."
            )
        })

    async def _confirm_trip_execution(self, proposal_id: Optional[str]) -> str:
        if not proposal_id:
            return json.dumps({"error": "proposal_id is required for trip confirmation."})

        proposal_id_clean = proposal_id.strip()
        lock = self.proposal_manager.get_lock(proposal_id_clean)

        async with lock:
            session = self._get_session()

            # Retrieve and validate proposal existence and company tenant boundary
            try:
                proposal = self.proposal_manager.get_proposal(proposal_id_clean, self.company_id)
            except PermissionError as pe:
                return json.dumps({"error": str(pe)})
            except ValueError as ve:
                return json.dumps({"error": str(ve)})

            # Cross-User Security Check: Proposal can only be confirmed by the initiating user
            if proposal.user_id and str(proposal.user_id) != str(self.user_id):
                logger.warning(
                    f"SECURITY: Unauthorized cross-user execution attempt on proposal {proposal_id_clean} "
                    f"by user '{self.user_id}' (staged by '{proposal.user_id}')"
                )
                return json.dumps({
                    "error": f"Unauthorized: Trip proposal {proposal_id_clean} was staged by user '{proposal.user_id}' and can only be confirmed by that user."
                })

            # In-memory Idempotency Protection: If already executed, return original trip record
            if proposal.status == "EXECUTED":
                return json.dumps({
                    "status": "ALREADY_EXECUTED",
                    "idempotent": True,
                    "message": f"Proposal '{proposal_id_clean}' was already executed.",
                    "trip_id": proposal.created_trip_id,
                    "business_id": proposal.created_trip_business_id
                })

            if proposal.status == "CANCELLED":
                return json.dumps({"error": f"Proposal '{proposal_id_clean}' was cancelled and cannot be executed."})

            if proposal.is_expired():
                proposal.status = "EXPIRED"
                return json.dumps({"error": f"Proposal '{proposal_id_clean}' has expired. Please stage a new trip proposal."})

            # Database-Level Idempotency Check: Verify whether a trip was already committed for this proposal
            existing_trip_stmt = (
                select(Trip)
                .where(
                    Trip.company_id == self.company_id,
                    Trip.origin_type == "copilot_ai",
                    Trip.origin_id == proposal_id_clean
                )
                .limit(1)
            )
            existing_trip_res = await session.execute(existing_trip_stmt)
            existing_trip = existing_trip_res.scalar_one_or_none()
            if existing_trip:
                self.proposal_manager.mark_executed(
                    proposal_id=proposal_id_clean,
                    trip_id=existing_trip.id,
                    trip_business_id=existing_trip.trip_id
                )
                return json.dumps({
                    "status": "ALREADY_EXECUTED",
                    "idempotent": True,
                    "message": f"Proposal '{proposal_id_clean}' was already executed.",
                    "trip_id": existing_trip.id,
                    "business_id": existing_trip.trip_id
                })

            # Transition proposal to in-flight EXECUTING status
            proposal.status = "EXECUTING"

            try:
                # Parse planned departure datetime safely
                try:
                    start_dt = datetime.fromisoformat(proposal.planned_start_time)
                except Exception:
                    start_dt = datetime.now(timezone.utc) + timedelta(days=1)

                # Create Trip record with origin_id set to proposal_id for database idempotency
                import uuid
                trip_business_id = f"TRP-{uuid.uuid4().hex[:8].upper()}"

                trip = Trip(
                    trip_id=trip_business_id,
                    status=TripStatus.CREATED,
                    company_id=self.company_id,
                    vehicle_id=proposal.vehicle_id,
                    driver_id=proposal.driver_id,
                    origin_location=proposal.origin_location,
                    destination_location=proposal.destination_location,
                    planned_start_time=start_dt,
                    planned_distance=proposal.planned_distance_km,
                    revenue=proposal.revenue,
                    origin_type="copilot_ai",
                    origin_id=proposal_id_clean,
                    instructions=f"Created via AI Co-Pilot proposal {proposal.proposal_id} by user {self.user_name}"
                )

                session.add(trip)
                await session.flush()
                await session.refresh(trip)
                if hasattr(session, "commit"):
                    await session.commit()

                # Atomically mark proposal as executed
                self.proposal_manager.mark_executed(
                    proposal_id=proposal.proposal_id,
                    trip_id=trip.id,
                    trip_business_id=trip.trip_id
                )

                logger.info(
                    f"AUDIT: AI Co-Pilot created verified trip {trip.trip_id} (ID={trip.id}) "
                    f"for company={self.company_id} under proposal={proposal.proposal_id}"
                )

                return json.dumps({
                    "status": "SUCCESS",
                    "verified": True,
                    "trip_id": trip.id,
                    "business_id": trip.trip_id,
                    "operational_status": trip.status.value,
                    "vehicle": proposal.vehicle_registration,
                    "driver": proposal.driver_name or "Unassigned",
                    "origin": trip.origin_location,
                    "destination": trip.destination_location,
                    "message": f"Trip {trip.trip_id} has been verified and successfully scheduled in Fleetguard."
                })
            except Exception as e:
                # Rollback in-flight status and database transaction safely
                logger.error(f"Transaction failure during trip confirmation for {proposal_id_clean}: {e}", exc_info=True)
                self.proposal_manager.rollback_executing(proposal_id_clean)
                try:
                    await session.rollback()
                except Exception:
                    pass
                return json.dumps({"error": f"Failed to execute trip confirmation: {str(e)}"})

    async def _cancel_trip_proposal(self, proposal_id: Optional[str]) -> str:
        if not proposal_id:
            return json.dumps({"error": "proposal_id is required."})

        proposal = self.proposal_manager.cancel_proposal(proposal_id.strip(), self.company_id)
        return json.dumps({
            "status": "CANCELLED",
            "proposal_id": proposal.proposal_id,
            "message": f"Proposal '{proposal.proposal_id}' was successfully cancelled."
        })

    # --------------------------------------------------------------------------
    # EXISTING OPERATIONS (PRESERVED & ISOLATED)
    # --------------------------------------------------------------------------

    async def _get_trip_intelligence(self, trip_id: Any) -> str:
        if not trip_id:
            return json.dumps({"error": "trip_id is required."})
        try:
            trip_id = int(trip_id)
        except ValueError:
            return json.dumps({"error": "trip_id must be an integer."})

        trip = await self.uow.repositories.trip.get_trip_by_id(trip_id)
        if not trip or trip.company_id != self.company_id:
            return json.dumps({"error": f"Trip {trip_id} not found in your fleet."})

        from services.trip_intelligence_service import TripIntelligenceService
        svc = TripIntelligenceService(self.uow)
        intel = await svc.compute_intelligence(trip)
        return intel.model_dump_json()

    async def _get_vehicle_summary(self, vehicle_id: Any) -> str:
        if not vehicle_id:
            return json.dumps({"error": "vehicle_id is required."})
        try:
            vehicle_id = int(vehicle_id)
        except ValueError:
            return json.dumps({"error": "vehicle_id must be an integer."})

        vehicle = await self.uow.repositories.vehicle.get_vehicle_by_id(vehicle_id, self.company_id)
        if not vehicle:
            return json.dumps({"error": f"Vehicle {vehicle_id} not found in your fleet."})

        raw_trips = await self.uow.repositories.trip.get_trips_by_vehicle(vehicle_id, limit=5)
        trips = [t for t in raw_trips if t.company_id == self.company_id]
        session = self._get_session()
        _, drv_map = await self._hydrate_vehicle_and_driver_maps(
            session,
            driver_ids=[
                *(t.driver_id for t in trips if t.driver_id),
                *([vehicle.assigned_driver_id] if vehicle.assigned_driver_id else []),
            ],
        )
        assigned_drv = drv_map.get(vehicle.assigned_driver_id) if vehicle.assigned_driver_id else None
        summary = {
            "vehicle_id": vehicle.id,
            "registration_number": vehicle.registration_number,
            "assigned_driver_name": assigned_drv.name if assigned_drv else None,
            "status": vehicle.status.value if hasattr(vehicle.status, "value") else str(vehicle.status),
            "recent_trips": [
                {
                    "trip_id": t.id,
                    "business_id": t.trip_id,
                    "vehicle_reg": vehicle.registration_number,
                    "driver_name": drv_map[t.driver_id].name if t.driver_id in drv_map else None,
                    "status": t.status.value if hasattr(t.status, "value") else str(t.status),
                    "distance": t.actual_distance or t.planned_distance,
                } for t in trips
            ]
        }
        return json.dumps(summary)

    async def _get_related_evidence(self, entity_type_str: Optional[str], entity_id: Optional[str]) -> str:
        if not entity_type_str or not entity_id:
            return json.dumps({"error": "entity_type and entity_id are required."})

        try:
            entity_type = EntityType(entity_type_str)
        except ValueError:
            return json.dumps({"error": f"Invalid entity_type {entity_type_str}."})

        events = await self.uow.repositories.operational_event.list_events_by_entity(
            company_id=self.company_id,
            entity_type=entity_type,
            entity_id=str(entity_id),
            limit=10
        )

        all_evidence = []
        for ev in events:
            try:
                evidence_list = await self.uow.repositories.evidence.get_for_event(
                    ev.id, company_id=self.company_id
                )
                for evidence in evidence_list:
                    all_evidence.append({
                        "evidence_id": str(evidence.id),
                        "event_id": str(evidence.event_id),
                        "event_type": ev.event_type.value if hasattr(ev.event_type, "value") else str(ev.event_type),
                        "occurred_at": ev.occurred_at.isoformat() if ev.occurred_at else None,
                        "verification_status": (
                            ev.verification_status.value
                            if hasattr(ev.verification_status, "value")
                            else str(ev.verification_status)
                        ),
                        "type": evidence.evidence_type,
                        "summary": evidence.summary,
                        "status": evidence.status.value if hasattr(evidence.status, 'value') else str(evidence.status)
                    })
            except Exception as ex:
                logger.warning(f"Failed to fetch evidence for event {ev.id}: {ex}")

        return json.dumps({"related_evidence": all_evidence})

    async def _get_expiring_documents(self) -> str:
        session = self._get_session()
        today = datetime.now(timezone.utc).date()
        thirty_days = today + timedelta(days=30)

        # Drivers
        drivers_stmt = (
            select(Driver).where(
                Driver.company_id == self.company_id,
                Driver.license_valid_until.isnot(None),
                Driver.license_valid_until <= thirty_days
            )
        )
        drivers_res = await session.execute(drivers_stmt)
        expiring = []
        for d in drivers_res.scalars().all():
            st = "EXPIRED" if d.license_valid_until < today else "EXPIRING_SOON"
            expiring.append({
                "entity_type": "DRIVER",
                "entity_id": d.id,
                "name": d.name,
                "document": "Driver License",
                "valid_until": d.license_valid_until.isoformat(),
                "status": st
            })

        return json.dumps({"expiring_documents": expiring})

    async def _get_expense_analytics(self) -> str:
        session = self._get_session()

        stmt = (
            select(Expense.category, func.sum(Expense.amount).label("total_amount"))
            .where(
                Expense.company_id == self.company_id,
                Expense.status == ExpenseStatus.APPROVED
            )
            .group_by(Expense.category)
        )
        res = await session.execute(stmt)

        analytics = {}
        total = 0.0
        for category, total_amount in res:
            cat_name = category.value if hasattr(category, 'value') else str(category)
            analytics[cat_name] = float(total_amount)
            total += float(total_amount)

        return json.dumps({
            "expense_by_category": analytics,
            "total_approved_expenses": total
        })

    async def _list_expenses(
        self,
        category: Optional[str] = None,
        vehicle_id: Optional[int] = None,
        driver_id: Optional[int] = None,
        limit: int = 10
    ) -> str:
        session = self._get_session()
        stmt = (
            select(Expense)
            .where(Expense.company_id == self.company_id)
        )
        if category and category.upper() != "ALL":
            try:
                cat_enum = ExpenseCategory(category.upper())
                stmt = stmt.where(Expense.category == cat_enum)
            except ValueError:
                stmt = stmt.where(Expense.category == category.upper())

        if vehicle_id is not None:
            veh = await session.get(Vehicle, int(vehicle_id))
            if not veh or veh.company_id != self.company_id:
                raise PermissionError("Unauthorized access to vehicle outside your fleet.")
            stmt = stmt.where(Expense.vehicle_id == int(vehicle_id))
        if driver_id is not None:
            drv = await session.get(Driver, int(driver_id))
            if not drv or drv.company_id != self.company_id:
                raise PermissionError("Unauthorized access to driver outside your fleet.")
            stmt = stmt.where(Expense.driver_id == int(driver_id))

        stmt = stmt.order_by(desc(Expense.expense_date)).limit(min(limit or 10, 50))
        result = await session.execute(stmt)
        expenses = result.scalars().all()

        veh_map, drv_map = await self._hydrate_vehicle_and_driver_maps(
            session,
            vehicle_ids=[e.vehicle_id for e in expenses if e.vehicle_id],
            driver_ids=[e.driver_id for e in expenses if e.driver_id],
        )

        records = []
        total_amount = 0.0
        for exp in expenses:
            cat_val = exp.category.value if hasattr(exp.category, "value") else str(exp.category)
            st_val = exp.status.value if hasattr(exp.status, "value") else str(exp.status)
            amount = float(exp.amount)
            total_amount += amount
            v_obj = veh_map.get(exp.vehicle_id) if exp.vehicle_id else None
            d_obj = drv_map.get(exp.driver_id) if exp.driver_id else None
            records.append({
                "expense_id": exp.id,
                "business_id": exp.business_id,
                "category": cat_val,
                "amount": amount,
                "currency": exp.currency,
                "status": st_val,
                "expense_date": exp.expense_date.isoformat() if exp.expense_date else None,
                "description": exp.description,
                "vehicle_id": exp.vehicle_id,
                "vehicle_reg": v_obj.registration_number if v_obj else None,
                "driver_id": exp.driver_id,
                "driver_name": d_obj.name if d_obj else None,
            })

        return json.dumps({
            "total_count": len(records),
            "total_amount": round(total_amount, 2),
            "category_filter": category or "ALL",
            "expenses": records
        })

    # ==========================================================================
    # EVIDENCE-GROUNDED FLEET INTELLIGENCE TOOLS (P3)
    # ==========================================================================

    async def _get_fleet_health(self) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        engine = FleetIntelligenceEngine(self.uow, self.company_id)
        overview = await engine.get_fleet_health_overview()
        return overview.model_dump_json()

    async def _get_fleet_anomalies(
        self,
        category: Optional[str] = None,
        min_severity: Optional[str] = None,
        limit: int = 10
    ) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        engine = FleetIntelligenceEngine(self.uow, self.company_id)
        anomalies = await engine.get_fleet_anomalies(
            category=category,
            min_severity=min_severity,
            limit=limit
        )
        return anomalies.model_dump_json()

    async def _analyze_fuel_efficiency(
        self,
        vehicle_id: Optional[int] = None,
        query: Optional[str] = None,
        period_days: int = 30,
        compare_previous: bool = True
    ) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        session = self._get_session()

        target_vid = vehicle_id
        if not target_vid and query:
            v_res = await session.execute(
                select(Vehicle).where(Vehicle.company_id == self.company_id)
            )
            vehicles = v_res.scalars().all()
            resolved = CopilotEntityResolver.resolve_vehicle(vehicles, query)
            if resolved.get("status") == "EXACT":
                target_vid = resolved["vehicle"].id

        engine = FleetIntelligenceEngine(self.uow, self.company_id)
        result = await engine.analyze_fuel_efficiency(
            vehicle_id=target_vid,
            period_days=period_days,
            compare_previous=compare_previous
        )
        return result.model_dump_json()

    async def _get_maintenance_priorities(
        self,
        status_filter: Optional[str] = None,
        limit: int = 10
    ) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        engine = FleetIntelligenceEngine(self.uow, self.company_id)
        result = await engine.get_maintenance_priorities(
            status_filter=status_filter,
            limit=limit
        )
        return result.model_dump_json()

    async def _analyze_trip_performance(
        self,
        trip_id: Optional[int] = None,
        status: Optional[str] = None,
        days: int = 30,
        limit: int = 10
    ) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        engine = FleetIntelligenceEngine(self.uow, self.company_id)
        result = await engine.analyze_trip_performance(
            trip_id=trip_id,
            status=status,
            days=days,
            limit=limit
        )
        return result.model_dump_json()

    async def _get_data_quality_findings(self, limit: int = 15) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        engine = FleetIntelligenceEngine(self.uow, self.company_id)
        result = await engine.get_data_quality_findings(limit=limit)
        return result.model_dump_json()

    @staticmethod
    def _wrap_untrusted_text(value: Optional[str], source: str) -> Optional[str]:
        if value is None:
            return None
        raw = str(value).strip()
        if not raw:
            return None
        escaped = re.sub(r"<(/?)untrusted_fleet_data\b", r"&lt;\1untrusted_fleet_data", raw, flags=re.IGNORECASE)
        safe_src = re.sub(r"[^a-zA-Z0-9_\-]", "", source) or "fleet_note"
        return f'<untrusted_fleet_data source="{safe_src}">\n{escaped}\n</untrusted_fleet_data>'

    async def _investigate_vehicle_issue(
        self,
        vehicle_identifier: Union[int, str],
        period_days: int = 30,
        focus: str = "all",
    ) -> str:
        from services.fleet_intelligence_engine import FleetIntelligenceEngine
        from services.operational_memory_service import (
            compute_intelligence_finding_key,
            enrich_intelligence_payload_dict,
            evaluate_resolution_state,
        )

        session = self._get_session()
        now = datetime.now(timezone.utc)
        since_curr = now - timedelta(days=period_days)
        since_prev = since_curr - timedelta(days=period_days)

        # 1. Tenant-scoped vehicle resolution (numeric ID or case-insensitive plate)
        ident_str = str(vehicle_identifier).strip()
        vehicle: Optional[Vehicle] = None
        if isinstance(vehicle_identifier, int) or ident_str.isdigit():
            vehicle = (
                await session.execute(
                    select(Vehicle).where(
                        Vehicle.company_id == self.company_id,
                        Vehicle.id == int(ident_str),
                    )
                )
            ).scalar_one_or_none()
        else:
            vehicle = (
                await session.execute(
                    select(Vehicle).where(
                        Vehicle.company_id == self.company_id,
                        func.lower(Vehicle.registration_number) == ident_str.lower(),
                    )
                )
            ).scalar_one_or_none()

        if not vehicle:
            return json.dumps({"error": "Vehicle not found in your fleet."})

        engine = FleetIntelligenceEngine(self.uow, self.company_id)

        # 2a. Fuel signal
        fuel_signal: Dict[str, Any] = {}
        fuel_findings: List[Dict[str, Any]] = []
        spend_change_pct: Optional[float] = None
        if focus in ("all", "fuel"):
            fuel_res = await engine.analyze_fuel_efficiency(
                vehicle_id=vehicle.id,
                period_days=period_days,
                compare_previous=True,
            )
            spend_change_pct = fuel_res.spend_change_pct
            vm = next((m for m in fuel_res.vehicle_metrics if m.vehicle_id == vehicle.id), None)
            fuel_findings = [
                f.model_dump(mode="json")
                for f in fuel_res.findings
                if f.finding_id != "FIND-FUEL-DATA-INSUFFICIENT"
            ]
            fuel_signal = {
                "current_period_spend": fuel_res.current_period_spend,
                "previous_period_spend": fuel_res.previous_period_spend,
                "spend_change_pct": fuel_res.spend_change_pct,
                "vehicle_metric": vm.model_dump(mode="json") if vm else None,
                "findings_count": len(fuel_findings),
            }

        # 2b. Trips signal (filtered strictly to vehicle.id in this company)
        vehicle_trips = (
            await session.execute(
                select(Trip)
                .where(
                    Trip.company_id == self.company_id,
                    Trip.vehicle_id == vehicle.id,
                )
                .order_by(desc(Trip.planned_start_time), desc(Trip.id))
            )
        ).scalars().all()
        vehicle_trip_ids = {str(t.id) for t in vehicle_trips}

        def _trip_ref_dt(tr: Trip) -> Optional[datetime]:
            dt = tr.actual_end_time or tr.actual_start_time or tr.planned_start_time or tr.created_at
            if dt is not None and dt.tzinfo is None:
                return dt.replace(tzinfo=timezone.utc)
            return dt

        curr_trips: List[Trip] = []
        prev_trips: List[Trip] = []
        for tr in vehicle_trips:
            ref_dt = _trip_ref_dt(tr)
            if ref_dt is None or ref_dt >= since_curr:
                curr_trips.append(tr)
            elif since_prev <= ref_dt < since_curr:
                prev_trips.append(tr)

        curr_distance_km = round(
            sum(float(tr.actual_distance or tr.planned_distance or 0.0) for tr in curr_trips),
            2,
        )
        prev_distance_km = round(
            sum(float(tr.actual_distance or tr.planned_distance or 0.0) for tr in prev_trips),
            2,
        )
        unclosed_trip_count = sum(
            1 for tr in vehicle_trips if tr.status in (TripStatus.IN_PROGRESS, TripStatus.PAUSED, TripStatus.DELAYED)
        )

        _, trip_drv_map = await self._hydrate_vehicle_and_driver_maps(
            session,
            driver_ids=[
                *(tr.driver_id for tr in curr_trips if tr.driver_id),
                *([vehicle.assigned_driver_id] if vehicle.assigned_driver_id else []),
            ],
        )
        assigned_drv = trip_drv_map.get(vehicle.assigned_driver_id) if vehicle.assigned_driver_id else None

        trip_signal: Dict[str, Any] = {}
        trip_findings: List[Dict[str, Any]] = []
        if focus in ("all", "trips"):
            trip_res = await engine.analyze_trip_performance(days=period_days, limit=30)
            matched_trip_findings = [
                f for f in trip_res.findings if f.entity_id and str(f.entity_id) in vehicle_trip_ids
            ]
            trip_findings = [f.model_dump(mode="json") for f in matched_trip_findings]
            trip_signal = {
                "trip_count_in_period": len(curr_trips),
                "total_distance_km": curr_distance_km,
                "previous_period_distance_km": prev_distance_km,
                "unclosed_trips_count": unclosed_trip_count,
                "findings_count": len(trip_findings),
                "recent_trips": [
                    {
                        "trip_id": tr.id,
                        "business_id": tr.trip_id,
                        "vehicle_reg": vehicle.registration_number,
                        "driver_name": trip_drv_map[tr.driver_id].name if tr.driver_id in trip_drv_map else None,
                        "status": tr.status.value if hasattr(tr.status, "value") else str(tr.status),
                        "route": f"{tr.origin_location} -> {tr.destination_location}",
                        "distance_km": tr.actual_distance or tr.planned_distance,
                        "instructions": self._wrap_untrusted_text(tr.instructions, "trip_instructions"),
                        "receiver_notes": self._wrap_untrusted_text(tr.receiver_notes, "trip_receiver_notes"),
                    }
                    for tr in curr_trips[:5]
                ],
            }

        # 2c. Maintenance signal (filtered strictly to vehicle.id)
        maint_signal: Dict[str, Any] = {}
        maint_findings: List[Dict[str, Any]] = []
        has_overdue_maint = False
        if focus in ("all", "maintenance"):
            maint_res = await engine.get_maintenance_priorities(limit=30)
            matched_maint = [
                f for f in maint_res.findings if f.entity_id and str(f.entity_id) == str(vehicle.id)
            ]
            maint_findings = [f.model_dump(mode="json") for f in matched_maint]
            has_overdue_maint = (
                vehicle.maintenance_status == "OVERDUE"
                or any(f.finding_id.startswith("FIND-MAINT-OVERDUE-") for f in matched_maint)
            )
            maint_rows = (
                await session.execute(
                    select(MaintenanceRecord)
                    .where(
                        MaintenanceRecord.company_id == self.company_id,
                        MaintenanceRecord.vehicle_id == vehicle.id,
                    )
                    .order_by(desc(MaintenanceRecord.scheduled_date), desc(MaintenanceRecord.id))
                    .limit(5)
                )
            ).scalars().all()
            maint_signal = {
                "maintenance_status": vehicle.maintenance_status,
                "is_overdue": has_overdue_maint,
                "last_service_date": vehicle.last_service_date.isoformat() if vehicle.last_service_date else None,
                "last_service_odometer": vehicle.last_service_odometer,
                "maintenance_interval_km": vehicle.maintenance_interval_km,
                "findings_count": len(maint_findings),
                "recent_records": [
                    {
                        "business_id": rec.business_id,
                        "status": rec.status.value if hasattr(rec.status, "value") else str(rec.status),
                        "service_type": rec.service_type,
                        "cost": rec.cost,
                        "scheduled_date": rec.scheduled_date.isoformat() if rec.scheduled_date else None,
                        "notes": self._wrap_untrusted_text(rec.notes, "maintenance_notes"),
                    }
                    for rec in maint_rows
                ],
            }

        # 2d. Telemetry & FuelState signal
        loc_info = await self._resolve_single_vehicle_location(vehicle)
        age_secs = loc_info.get("age_seconds")
        stale_gps_gt_24h = (not loc_info.get("has_location")) or (
            age_secs is not None and float(age_secs) > GPS_STALE_MAX_WINDOW_SECONDS
        )
        fuel_state_row = (
            await session.execute(
                select(FuelState).where(FuelState.vehicle_id == vehicle.id).limit(1)
            )
        ).scalar_one_or_none()

        telemetry_signal: Dict[str, Any] = {}
        if focus in ("all", "telemetry"):
            telemetry_signal = {
                "odometer_km": vehicle.current_odometer,
                "has_location": loc_info.get("has_location"),
                "freshness": loc_info.get("freshness"),
                "stale_gps_gt_24h": stale_gps_gt_24h,
                "last_telemetry_timestamp": loc_info.get("timestamp"),
                "source": loc_info.get("source"),
                "fuel_state": (
                    {
                        "current_level_liters": fuel_state_row.current_level,
                        "source": (
                            fuel_state_row.source.value
                            if hasattr(fuel_state_row.source, "value")
                            else str(fuel_state_row.source)
                        ),
                        "reliability": (
                            fuel_state_row.reliability.value
                            if hasattr(fuel_state_row.reliability, "value")
                            else str(fuel_state_row.reliability)
                        ),
                        "last_updated_at": (
                            fuel_state_row.last_updated_at.isoformat()
                            if fuel_state_row.last_updated_at
                            else None
                        ),
                    }
                    if fuel_state_row
                    else None
                ),
            }

        # 2e. Operational Memory lookup (vehicle-level + trip-level resolutions for this vehicle)
        combined_findings: List[Dict[str, Any]] = [*fuel_findings, *maint_findings, *trip_findings]
        candidate_keys = {
            fk
            for fk in (compute_intelligence_finding_key(f) for f in combined_findings)
            if fk
        }
        mem_filters = [
            (func.lower(FindingResolution.entity_type) == "vehicle")
            & (FindingResolution.entity_id == str(vehicle.id))
        ]
        if candidate_keys:
            mem_filters.append(FindingResolution.finding_key.in_(candidate_keys))

        res_rows = (
            await session.execute(
                select(FindingResolution).where(
                    FindingResolution.company_id == self.company_id,
                    or_(*mem_filters),
                )
            )
        ).scalars().all()

        operational_memory = []
        for row in res_rows:
            ev_state = evaluate_resolution_state(row, now=now, wrap_for_llm=True)
            operational_memory.append({
                "finding_key": row.finding_key,
                "domain": row.domain,
                "status": row.status,
                "state": ev_state["state"],
                "follow_up_due": ev_state["follow_up_due"],
                "reason_note": self._wrap_untrusted_text(row.reason_note, "resolution_note"),
                "snooze_until": row.snooze_until.isoformat() if row.snooze_until else None,
            })

        # 3. Deterministic cross-domain correlation hints
        correlation_hints: List[str] = []
        fuel_spend_up = spend_change_pct is not None and spend_change_pct >= 20.0
        dist_change_pct: Optional[float] = None
        if prev_distance_km > 0:
            dist_change_pct = ((curr_distance_km - prev_distance_km) / prev_distance_km) * 100.0
        dist_up_proportionally = (
            dist_change_pct is not None
            and spend_change_pct is not None
            and dist_change_pct >= max(20.0, spend_change_pct * 0.5)
        )

        if fuel_spend_up:
            if dist_up_proportionally:
                correlation_hints.append("Workload increase: fuel spend tracks higher trip distance.")
            if has_overdue_maint:
                correlation_hints.append(
                    "Possible mechanical drag: vehicle has overdue maintenance alongside elevated fuel spend."
                )
            if not dist_up_proportionally and not has_overdue_maint:
                correlation_hints.append(
                    "Unexplained fuel variance: spend increased without matching distance or overdue service (inspect receipts/idling)."
                )
        if stale_gps_gt_24h and unclosed_trip_count > 0:
            correlation_hints.append(
                "Telemetry gap: GPS feed is stale while a trip remains open."
            )

        # 4. Merge deduplicated CitationPointers across domains (max 10)
        deduped_citations: List[Dict[str, Any]] = []
        seen_event_ids: set[str] = set()
        for f in combined_findings:
            for cit in f.get("citations") or []:
                ev_id = str(cit.get("event_id") or "").strip()
                if not ev_id or ev_id in seen_event_ids:
                    continue
                seen_event_ids.add(ev_id)
                deduped_citations.append(cit)
                if len(deduped_citations) >= 10:
                    break
            if len(deduped_citations) >= 10:
                break

        payload: Dict[str, Any] = {
            "vehicle": {
                "vehicle_id": vehicle.id,
                "registration_number": vehicle.registration_number,
                "make_model": f"{vehicle.make or ''} {vehicle.model or ''}".strip(),
                "status": vehicle.status.value if hasattr(vehicle.status, "value") else str(vehicle.status),
                "current_odometer": vehicle.current_odometer,
                "assigned_driver_name": assigned_drv.name if assigned_drv else None,
            },
            "period_days": period_days,
            "focus": focus,
            "fuel": fuel_signal,
            "trips": trip_signal,
            "maintenance": maint_signal,
            "telemetry": telemetry_signal,
            "operational_memory": operational_memory,
            "correlation_hints": correlation_hints,
            "findings": combined_findings,
            "citations": deduped_citations,
        }
        payload = await enrich_intelligence_payload_dict(
            session=session,
            company_id=self.company_id,
            payload=payload,
        )
        inv_actions: List[Dict[str, Any]] = []
        primary_trip = curr_trips[0] if curr_trips else None
        if primary_trip and primary_trip.status in (TripStatus.CREATED, TripStatus.IN_PROGRESS, TripStatus.DELAYED, TripStatus.PAUSED):
            inv_actions.append({
                "type": "open_trip_modal",
                "label": f"Open {primary_trip.trip_id}"[:48],
                "trip_id": int(primary_trip.id),
                "trip_business_id": str(primary_trip.trip_id),
                "vehicle_reg": vehicle.registration_number,
                "route": f"/dashboard/trips/{int(primary_trip.id)}",
            })
        contact_driver = assigned_drv or (
            trip_drv_map.get(primary_trip.driver_id) if primary_trip and primary_trip.driver_id else None
        )
        if contact_driver or stale_gps_gt_24h or (fuel_spend_up and combined_findings):
            rec_name = contact_driver.name if contact_driver else "Assigned driver"
            inv_actions.append({
                "type": "draft_whatsapp",
                "label": f"WhatsApp {rec_name}"[:48],
                "recipient_name": rec_name,
                "vehicle_reg": vehicle.registration_number,
                "trip_business_id": primary_trip.trip_id if primary_trip else None,
                "message_text": (
                    f"Hi {rec_name}, please share GPS/receipt update for {vehicle.registration_number}"
                    + (f" ({primary_trip.trip_id})" if primary_trip else "")
                    + "."
                ),
                "entity_type": "DRIVER" if contact_driver else "VEHICLE",
                "entity_id": str(contact_driver.id if contact_driver else vehicle.id),
            })
        payload["actions"] = inv_actions
        payload["actions"] = derive_owner_actions(payload, func_name="investigate_vehicle_issue")
        return json.dumps(payload)

    async def _draft_fuel_expense(
        self,
        *,
        vehicle_identifier: Optional[Union[int, str]],
        amount_inr: float,
        liters: Optional[float] = None,
        pump_name: Optional[str] = None,
        odometer_km: Optional[int] = None,
    ) -> str:
        """
        Read-only draft builder for dictated Hinglish/English fuel expenses.
        Zero database writes occur here; the user confirms via ReceiptDraftCard in the UI.
        """
        import uuid as _uuid
        from schemas.copilot import ReceiptDraftPayload
        from services.receipt_extraction_service import (
            find_near_duplicate_fuel_transactions,
            match_company_vehicle,
        )

        session = self._get_session()
        now = datetime.now(timezone.utc)
        matched_vehicle_id, matched_vehicle_reg = await match_company_vehicle(
            session,
            self.company_id,
            vehicle_identifier=str(vehicle_identifier) if vehicle_identifier is not None else None,
        )

        warnings: List[str] = []
        if matched_vehicle_id is None:
            warnings.append("Select vehicle before logging fuel expense.")

        duplicate_warnings = await find_near_duplicate_fuel_transactions(
            session,
            self.company_id,
            vehicle_id=matched_vehicle_id,
            vehicle_reg=matched_vehicle_reg,
            amount_inr=amount_inr,
            occurred_at=now,
        )

        rate_per_liter = (
            round(float(amount_inr) / float(liters), 2)
            if liters is not None and liters > 0
            else None
        )
        draft = ReceiptDraftPayload(
            draft_id=str(_uuid.uuid4()),
            receipt_document_id=None,
            receipt_sha256=None,
            preview_url=None,
            vehicle_reg_raw=str(vehicle_identifier) if vehicle_identifier is not None else None,
            amount_inr=round(float(amount_inr), 2),
            liters=float(liters) if liters is not None else None,
            rate_per_liter=rate_per_liter,
            occurred_at=now,
            pump_name=pump_name,
            odometer_km=odometer_km,
            low_confidence_fields=[],
            matched_vehicle_id=matched_vehicle_id,
            matched_vehicle_reg=matched_vehicle_reg,
            warnings=warnings,
            duplicate_warnings=duplicate_warnings,
            status="DRAFT",
        )
        return json.dumps({
            "status": "draft_created",
            "requires_user_confirmation": True,
            "expense_draft": draft.model_dump(mode="json"),
        })

    async def _get_ulip_compliance_and_tolls(
        self,
        *,
        vehicle_identifier: Union[int, str],
        period_days: int = 30,
    ) -> str:
        """
        Strictly read-only query over local tenant-scoped `ulip_verification_records`
        and `fastag_toll_transactions` tables. Never performs live HTTP calls or DB writes.
        """
        session = self._get_session()
        vehicles = (
            await session.execute(select(Vehicle).where(Vehicle.company_id == self.company_id))
        ).scalars().all()
        resolved = CopilotEntityResolver.resolve_vehicle(vehicles, str(vehicle_identifier))
        if resolved.get("status") == "AMBIGUOUS":
            cands = resolved.get("candidates") or []
            return json.dumps({
                "status": "ambiguous_vehicle",
                "candidates": [
                    {"vehicle_id": v.id, "registration_number": v.registration_number}
                    for v in cands[:5]
                ],
            })
        if resolved.get("status") != "EXACT" or not resolved.get("vehicle"):
            return json.dumps({"status": "not_found", "error": "Vehicle not found in your fleet."})

        vehicle: Vehicle = resolved["vehicle"]
        now = datetime.now(timezone.utc)
        cutoff = now - timedelta(days=int(period_days))

        vahan_rec = (
            await session.execute(
                select(ULIPVerificationRecord)
                .where(
                    ULIPVerificationRecord.company_id == self.company_id,
                    ULIPVerificationRecord.source == "VAHAN",
                    ULIPVerificationRecord.entity_type == "vehicle",
                    ULIPVerificationRecord.entity_id == vehicle.id,
                )
                .order_by(ULIPVerificationRecord.fetched_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

        toll_rows = (
            await session.execute(
                select(FastagTollTransaction)
                .where(
                    FastagTollTransaction.company_id == self.company_id,
                    FastagTollTransaction.vehicle_id == vehicle.id,
                    FastagTollTransaction.crossed_at >= cutoff,
                )
                .order_by(FastagTollTransaction.crossed_at.desc())
            )
        ).scalars().all()

        event_uuids: set[Any] = set()
        if vahan_rec is not None and vahan_rec.operational_event_id is not None:
            event_uuids.add(vahan_rec.operational_event_id)
        for tx in toll_rows[:10]:
            if tx.operational_event_id is not None:
                event_uuids.add(tx.operational_event_id)

        events_by_id: Dict[Any, Any] = {}
        if event_uuids:
            ev_rows = (
                await session.execute(
                    select(
                        OperationalEvent.id,
                        OperationalEvent.event_type,
                        OperationalEvent.occurred_at,
                        OperationalEvent.verification_status,
                    ).where(
                        OperationalEvent.company_id == self.company_id,
                        OperationalEvent.id.in_(event_uuids),
                    )
                )
            ).all()
            events_by_id = {r.id: r for r in ev_rows}

        citations: List[Dict[str, Any]] = []
        seen_event_ids: set[str] = set()

        def _append_citation(ev_id: Any, label: str) -> None:
            if not ev_id or len(citations) >= 10:
                return
            ev = events_by_id.get(ev_id)
            if ev is None:
                return
            ev_str = str(ev.id)
            if ev_str in seen_event_ids:
                return
            seen_event_ids.add(ev_str)
            citations.append({
                "event_id": ev_str,
                "event_type": str(
                    ev.event_type.value if hasattr(ev.event_type, "value") else ev.event_type
                ),
                "occurred_at": ev.occurred_at.isoformat() if ev.occurred_at else None,
                "verification_status": str(
                    ev.verification_status.value
                    if hasattr(ev.verification_status, "value")
                    else ev.verification_status
                ),
                "label": label[:48],
            })

        if vahan_rec is not None:
            _append_citation(
                vahan_rec.operational_event_id,
                f"VAHAN · {vehicle.registration_number}",
            )

        total_toll_inr = round(sum(float(t.toll_amount_inr) for t in toll_rows), 2)
        matched_count = sum(1 for t in toll_rows if t.reconciliation_status == "MATCHED")
        unassigned_count = sum(1 for t in toll_rows if t.reconciliation_status == "UNASSIGNED")
        ghost_count = sum(1 for t in toll_rows if t.reconciliation_status == "GHOST_TOLL")

        toll_trip_ids = {t.trip_id for t in toll_rows[:15] if t.trip_id is not None}
        trip_biz_map: Dict[int, str] = {}
        if toll_trip_ids:
            tr_rows = (
                await session.execute(
                    select(Trip.id, Trip.trip_id).where(
                        Trip.company_id == self.company_id,
                        Trip.id.in_(toll_trip_ids),
                    )
                )
            ).all()
            trip_biz_map = {r.id: r.trip_id for r in tr_rows if r.trip_id}

        recent_tolls: List[Dict[str, Any]] = []
        for tx in toll_rows[:15]:
            _append_citation(
                tx.operational_event_id,
                f"Toll · {tx.plaza_name} (₹{int(round(float(tx.toll_amount_inr))):,})",
            )
            recent_tolls.append({
                "plaza_code": tx.plaza_code,
                "plaza_name": tx.plaza_name,
                "toll_amount_inr": float(tx.toll_amount_inr),
                "crossed_at": tx.crossed_at.isoformat() if tx.crossed_at else None,
                "reconciliation_status": tx.reconciliation_status,
                "trip_id": tx.trip_id,
                "trip_business_id": trip_biz_map.get(tx.trip_id) if tx.trip_id else None,
            })

        vahan_payload = None
        if vahan_rec is not None:
            vahan_payload = {
                "status": vahan_rec.status,
                "fetched_at": vahan_rec.fetched_at.isoformat() if vahan_rec.fetched_at else None,
                "expires_at": vahan_rec.expires_at.isoformat() if vahan_rec.expires_at else None,
                "verified_payload": dict(vahan_rec.verified_payload or {}),
            }

        return json.dumps({
            "vehicle_id": vehicle.id,
            "registration_number": vehicle.registration_number,
            "period_days": int(period_days),
            "vahan_compliance": vahan_payload,
            "toll_summary": {
                "total_toll_inr": total_toll_inr,
                "transaction_count": len(toll_rows),
                "matched_count": matched_count,
                "unassigned_count": unassigned_count,
                "ghost_toll_count": ghost_count,
            },
            "recent_tolls": recent_tolls,
            "citations": citations,
        })

    async def _get_live_pulse(self, limit: int = 5) -> str:
        """
        Lightweight read-only operational pulse for greetings and quick check-ins.
        Reuses MorningBriefingService with zero duplicate business logic.
        """
        from services.morning_briefing_service import MorningBriefingService

        session = self._get_session()
        brief_svc = MorningBriefingService(session, self.company_id)
        safe_limit = max(1, min(int(limit or 5), 10))
        briefing = await brief_svc.generate_briefing(limit=safe_limit)
        pending_approvals = await brief_svc.count_pending_approvals()

        first_name = (self.user_name or "there").strip().split()[0]

        veh_ids = [
            int(it.entity_id)
            for it in briefing.items
            if (it.entity_type or "").upper() == "VEHICLE" and str(it.entity_id or "").isdigit()
        ]
        trip_ids = [
            int(it.entity_id)
            for it in briefing.items
            if (it.entity_type or "").upper() == "TRIP" and str(it.entity_id or "").isdigit()
        ]
        trip_map: Dict[int, Trip] = {}
        if trip_ids:
            t_rows = (
                await session.execute(
                    select(Trip).where(
                        Trip.company_id == self.company_id,
                        Trip.id.in_(trip_ids),
                    )
                )
            ).scalars().all()
            trip_map = {t.id: t for t in t_rows}

        veh_map, drv_map = await self._hydrate_vehicle_and_driver_maps(
            session,
            vehicle_ids=[*veh_ids, *(t.vehicle_id for t in trip_map.values() if t.vehicle_id)],
            driver_ids=[t.driver_id for t in trip_map.values() if t.driver_id],
        )

        pulse_items: List[Dict[str, Any]] = []
        pulse_actions: List[Dict[str, Any]] = []
        all_citations: List[Dict[str, Any]] = []
        seen_cids: set[str] = set()

        for it in briefing.items:
            etype = (it.entity_type or "").upper()
            eid_int = int(it.entity_id) if str(it.entity_id or "").isdigit() else None
            trip_obj = trip_map.get(eid_int) if etype == "TRIP" and eid_int else None
            veh_obj = (
                veh_map.get(trip_obj.vehicle_id)
                if trip_obj and trip_obj.vehicle_id
                else (veh_map.get(eid_int) if etype == "VEHICLE" and eid_int else None)
            )
            drv_id = (
                trip_obj.driver_id
                if trip_obj and trip_obj.driver_id
                else (veh_obj.assigned_driver_id if veh_obj else None)
            )
            drv_obj = drv_map.get(drv_id) if drv_id else None

            v_reg = veh_obj.registration_number if veh_obj else None
            d_name = drv_obj.name if drv_obj else None
            t_biz = trip_obj.trip_id if trip_obj else None

            item_cits = [c.model_dump(mode="json") for c in (it.citations or [])]
            for c in item_cits:
                ev_id = str(c.get("event_id") or "")
                if ev_id and ev_id not in seen_cids and len(all_citations) < 10:
                    seen_cids.add(ev_id)
                    all_citations.append(c)

            pulse_items.append({
                "finding_key": it.id,
                "domain": it.domain,
                "severity": it.severity,
                "title": it.title,
                "summary": it.summary,
                "entity_type": it.entity_type,
                "entity_id": it.entity_id,
                "vehicle_reg": v_reg,
                "driver_name": d_name,
                "trip_business_id": t_biz,
                "estimated_inr_impact": it.estimated_inr_impact,
                "citations": item_cits,
            })

            if trip_obj and t_biz:
                pulse_actions.append({
                    "type": "open_trip_modal",
                    "label": f"Open {t_biz}"[:48],
                    "trip_id": int(trip_obj.id),
                    "trip_business_id": str(t_biz),
                    "vehicle_reg": v_reg,
                    "route": f"/dashboard/trips/{int(trip_obj.id)}",
                })
            if d_name or v_reg:
                rec_name = d_name or "Assigned driver"
                plate_label = v_reg or "the assigned truck"
                pulse_actions.append({
                    "type": "draft_whatsapp",
                    "label": f"WhatsApp {rec_name}"[:48],
                    "recipient_name": rec_name,
                    "vehicle_reg": v_reg,
                    "trip_business_id": t_biz,
                    "message_text": f"Hi {rec_name}, quick check-in for {plate_label}: {it.title}. Please share an update or receipt.",
                    "entity_type": "DRIVER" if drv_obj else it.entity_type,
                    "entity_id": str(drv_obj.id if drv_obj else it.entity_id),
                })
            pulse_actions.append({
                "type": "snooze_exception",
                "label": "Snooze 7d",
                "finding_key": it.id,
                "domain": it.domain,
                "entity_type": it.entity_type,
                "entity_id": str(it.entity_id),
                "snooze_days": 7,
            })

        payload = {
            "owner_first_name": first_name,
            "headline": briefing.headline,
            "total_exceptions": briefing.total_exceptions,
            "total_estimated_inr_at_risk": briefing.total_estimated_inr_at_risk,
            "pending_approvals_count": pending_approvals,
            "top_exceptions": pulse_items,
            "citations": all_citations,
            "actions": pulse_actions,
        }
        payload["actions"] = derive_owner_actions(payload, func_name="get_live_pulse")
        return json.dumps(payload)

    async def _recommend_dispatch_assignment(
        self,
        *,
        origin_city: str,
        destination_city: str,
        origin_lat: Optional[float] = None,
        origin_lng: Optional[float] = None,
        required_vehicle_class: Optional[str] = None,
        limit: int = 3,
    ) -> str:
        from services.dispatch_recommender_service import DispatchRecommenderService

        session = self._get_session()
        svc = DispatchRecommenderService(session, self.company_id)
        rec_res = await svc.recommend(
            origin_city=origin_city,
            destination_city=destination_city,
            origin_lat=origin_lat,
            origin_lng=origin_lng,
            required_vehicle_class=required_vehicle_class,
            limit=limit,
        )

        # Single tenant-scoped batch fetch for OperationalEvent CitationPointers
        unique_uuids: set[uuid.UUID] = set()
        cit_labels: Dict[str, str] = {}
        for cand in rec_res.recommendations:
            for ev_id in cand.citation_event_ids:
                try:
                    uid = uuid.UUID(str(ev_id))
                    unique_uuids.add(uid)
                    if str(uid) not in cit_labels:
                        cit_labels[str(uid)] = f"Dispatch · {cand.vehicle_reg}"
                except (ValueError, TypeError):
                    continue

        events_by_id: Dict[str, Any] = {}
        if unique_uuids:
            ev_rows = (
                await session.execute(
                    select(
                        OperationalEvent.id,
                        OperationalEvent.event_type,
                        OperationalEvent.occurred_at,
                        OperationalEvent.verification_status,
                    ).where(
                        OperationalEvent.company_id == self.company_id,
                        OperationalEvent.id.in_(unique_uuids),
                    )
                )
            ).all()
            events_by_id = {str(r.id): r for r in ev_rows}

        citations: List[Dict[str, Any]] = []
        seen_ev_ids: set[str] = set()
        recommendations_out: List[Dict[str, Any]] = []
        dispatch_drafts: List[Dict[str, Any]] = []
        actions_out: List[Dict[str, Any]] = []

        for cand in rec_res.recommendations:
            for ev_id in cand.citation_event_ids:
                ev = events_by_id.get(str(ev_id))
                if ev is None:
                    continue
                ev_str = str(ev.id)
                if ev_str in seen_ev_ids or len(citations) >= 15:
                    continue
                seen_ev_ids.add(ev_str)
                ev_type = ev.event_type.value if hasattr(ev.event_type, "value") else str(ev.event_type)
                ver_status = (
                    ev.verification_status.value
                    if hasattr(ev.verification_status, "value")
                    else str(ev.verification_status)
                )
                citations.append({
                    "event_id": ev_str,
                    "event_type": ev_type,
                    "occurred_at": ev.occurred_at.isoformat() if ev.occurred_at else None,
                    "verification_status": ver_status,
                    "label": cit_labels.get(ev_str, f"Dispatch · {cand.vehicle_reg}")[:48],
                })

            recommendations_out.append({
                "rank": cand.rank,
                "vehicle_id": cand.vehicle_id,
                "vehicle_reg": cand.vehicle_reg,
                "driver_id": cand.driver_id,
                "driver_name": cand.driver_name,
                "total_score": cand.total_score,
                "breakdown": cand.breakdown.model_dump(mode="json"),
                "verified_event_count": len(cand.citation_event_ids),
            })

            draft_payload = {
                "type": "open_trip_modal",
                "label": f"Assign {cand.vehicle_reg} · {cand.driver_name}"[:48],
                "vehicle_id": cand.vehicle_id,
                "vehicle_reg": cand.vehicle_reg,
                "driver_id": cand.driver_id,
                "driver_name": cand.driver_name,
                "origin_city": rec_res.origin_city,
                "destination_city": rec_res.destination_city,
                "rank": cand.rank,
                "total_score": cand.total_score,
                "route": f"/dashboard/trips/new?vehicle_id={cand.vehicle_id}&driver_id={cand.driver_id}",
            }
            dispatch_drafts.append(draft_payload)
            if cand.rank == 1:
                actions_out.append(draft_payload)

        payload: Dict[str, Any] = {
            "origin_city": rec_res.origin_city,
            "destination_city": rec_res.destination_city,
            "recommendations": recommendations_out,
            "excluded_nearby": [e.model_dump(mode="json") for e in rec_res.excluded_nearby],
            "citations": citations,
            "dispatch_drafts": dispatch_drafts,
            "actions": actions_out,
        }
        return json.dumps(payload)
