"""
FleetGuard — Pre-Trip Intelligence Service

Progressive decision engine for evaluating trips before dispatch.
Multi-factor logic (Economics + Feasibility + Risk + Confidence).
"""

from typing import List, Tuple, Optional
from datetime import datetime, timezone, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from models.vehicle_domain import Vehicle, VehicleStatus
from models.driver_domain import Driver, DriverStatus
from models.expense_domain import Expense, ExpenseCategory
from models.fuel_domain import FuelTransaction
from models.trip_domain import Trip, TripStatus
from schemas.pre_trip_intelligence import (
    PreTripEvaluateRequest,
    PreTripIntelligenceResponse,
    RecommendationDecision,
    RiskLevel,
    ConfidenceLevel,
    SuitabilityStatus,
    SuitabilityAssessment,
    Assumption,
    CostComponent,
    RiskFactor,
    RecommendationReason
)
from services.trip_intelligence_config import intelligence_config, load_company_intelligence_config
from services.routing_service import RoutingService
from services.vehicle_intelligence import VehicleIntelligence
from services.driver_intelligence import DriverIntelligence
from services.dispatch_suitability_service import DispatchSuitabilityService

import logging

logger = logging.getLogger(__name__)


class PreTripIntelligenceService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.routing_service = RoutingService()
        self.vehicle_intelligence = VehicleIntelligence(db, intelligence_config)
        self.driver_intelligence = DriverIntelligence(db, intelligence_config)
        self.dispatch_suitability = DispatchSuitabilityService(db)

    async def _get_effective_fuel_price(
        self, company_id: int, default_price: Optional[float] = None
    ) -> Tuple[float, str, str, Optional[int]]:
        """Derives trailing 30-day weighted diesel price from FuelTransaction, falling back to config."""
        fallback = default_price if default_price is not None else intelligence_config.default_fuel_price_per_liter
        try:
            cutoff = datetime.now(timezone.utc) - timedelta(days=30)
            stmt = select(
                func.sum(FuelTransaction.total_cost),
                func.sum(FuelTransaction.amount_liters),
                func.count(FuelTransaction.id),
            ).where(
                FuelTransaction.company_id == company_id,
                FuelTransaction.total_cost.isnot(None),
                FuelTransaction.total_cost > 0,
                FuelTransaction.amount_liters.isnot(None),
                FuelTransaction.amount_liters > 0,
                FuelTransaction.timestamp >= cutoff,
            )
            res = await self.db.execute(stmt)
            row = res.first()
            if row and row[0] and row[1] and row[1] > 0:
                avg_price = float(row[0]) / float(row[1])
                cnt = int(row[2] or 0)
                if 40.0 <= avg_price <= 250.0:
                    conf = "HIGH" if cnt >= 5 else "MEDIUM"
                    return round(avg_price, 2), "company_fuel_transactions", conf, cnt
        except Exception as e:
            logger.debug(f"Could not derive company fuel price baseline: {e}")

        return fallback, "system_default", "LOW", None

    async def _has_scheduled_backhaul(
        self,
        company_id: int,
        vehicle_id: Optional[int],
        dest_lat: Optional[float],
        dest_lng: Optional[float],
        planned_end: Optional[datetime],
    ) -> bool:
        """Check whether the vehicle already has a follow-on trip starting near destination."""
        if not vehicle_id or dest_lat is None or dest_lng is None:
            return False
        try:
            from services.deviation_service import haversine_distance
            ref_time = planned_end or datetime.now(timezone.utc)
            if ref_time.tzinfo is None:
                ref_time = ref_time.replace(tzinfo=timezone.utc)
            window_end = ref_time + timedelta(hours=48)
            stmt = select(Trip).where(
                Trip.company_id == company_id,
                Trip.vehicle_id == vehicle_id,
                Trip.status == TripStatus.CREATED,
                Trip.origin_lat.isnot(None),
                Trip.origin_lng.isnot(None),
            )
            trips = (await self.db.execute(stmt)).scalars().all()
            for t in trips:
                t_start = t.planned_start_time
                if t_start:
                    if t_start.tzinfo is None:
                        t_start = t_start.replace(tzinfo=timezone.utc)
                    if not (ref_time - timedelta(hours=6) <= t_start <= window_end):
                        continue
                dist_m = haversine_distance(dest_lat, dest_lng, t.origin_lat, t.origin_lng)
                if dist_m <= 50000.0:
                    return True
        except Exception as e:
            logger.debug(f"Backhaul check skipped: {e}")
        return False

    async def _get_route_delay_multiplier(
        self,
        company_id: int,
        origin_lat: Optional[float],
        origin_lng: Optional[float],
        dest_lat: Optional[float],
        dest_lng: Optional[float],
    ) -> Tuple[float, int]:
        """Compute historical duration ratio (actual / planned) for completed trips on the same corridor."""
        if not (origin_lat and origin_lng and dest_lat and dest_lng):
            return 1.0, 0
        try:
            from services.deviation_service import haversine_distance
            stmt = (
                select(Trip)
                .where(
                    Trip.company_id == company_id,
                    Trip.status == TripStatus.COMPLETED,
                    Trip.actual_start_time.isnot(None),
                    Trip.actual_end_time.isnot(None),
                    Trip.origin_lat.isnot(None),
                    Trip.destination_lat.isnot(None),
                )
                .limit(50)
            )
            res = await self.db.execute(stmt)
            completed = res.scalars().all()
            ratios = []
            for t in completed:
                if (
                    haversine_distance(origin_lat, origin_lng, t.origin_lat, t.origin_lng) <= 25000
                    and haversine_distance(dest_lat, dest_lng, t.destination_lat, t.destination_lng) <= 25000
                ):
                    act_h = (t.actual_end_time - t.actual_start_time).total_seconds() / 3600.0
                    plan_h = None
                    if t.planned_start_time and t.planned_end_time:
                        plan_h = (t.planned_end_time - t.planned_start_time).total_seconds() / 3600.0
                    elif t.route_duration_hours:
                        plan_h = t.route_duration_hours
                    if plan_h and plan_h > 0 and act_h > 0:
                        ratios.append(max(0.75, min(2.0, act_h / plan_h)))
            if len(ratios) >= 2:
                return round(sum(ratios) / len(ratios), 2), len(ratios)
        except Exception as e:
            logger.debug(f"Could not compute lane delay multiplier: {e}")
        return 1.0, 0

    async def evaluate_trip(self, request: PreTripEvaluateRequest, company_id: int) -> PreTripIntelligenceResponse:
        cfg = await load_company_intelligence_config(self.db, company_id)
        self.vehicle_intelligence.config = cfg
        self.driver_intelligence.config = cfg

        # Track components
        assumptions: List[Assumption] = []
        risk_factors: List[RiskFactor] = []
        reasons: List[RecommendationReason] = []
        warnings: List[str] = []
        data_sources: set = set()
        cost_breakdown: List[CostComponent] = []

        # 1. Route Estimate (Always needed)
        route_est = await self.routing_service.estimate_route(
            origin=request.origin_location or "",
            destination=request.destination_location or "",
            planned_distance=request.planned_distance,
            origin_lat=request.origin_lat,
            origin_lng=request.origin_lng,
            destination_lat=request.destination_lat,
            destination_lng=request.destination_lng,
            pre_calculated_distance=request.route_distance_km,
            pre_calculated_duration=request.route_duration_hours,
            pre_calculated_toll=request.route_toll_estimate,
            pre_calculated_polyline=request.route_polyline,
        )
        data_sources.add(route_est.source)

        # Calibrate duration with historical corridor delay factor if available
        delay_mult, lane_samples = await self._get_route_delay_multiplier(
            company_id,
            request.origin_lat,
            request.origin_lng,
            request.destination_lat,
            request.destination_lng,
        )
        calibrated_duration_hours = (
            round(route_est.duration_hours * delay_mult, 2)
            if route_est.duration_hours
            else None
        )
        if lane_samples >= 2 and delay_mult >= 1.15 and calibrated_duration_hours:
            risk_factors.append(RiskFactor(
                factor="Corridor Congestion History",
                severity="MEDIUM",
                description=f"Past {lane_samples} trips on this corridor took ~{(delay_mult - 1) * 100:.0f}% longer than baseline (adjusted ETA: {calibrated_duration_hours:.1f}h)."
            ))
            data_sources.add("corridor_history")
        
        if route_est.confidence == "INSUFFICIENT":
            warnings.append("Insufficient location data to determine route distance.")
            risk_factors.append(RiskFactor(factor="Missing Route Data", severity="HIGH", description="Distance is required for fuel and cost estimates."))
            distance_km = 0.0
        else:
            distance_km = route_est.distance_km or 0.0
            assumptions.append(Assumption(
                metric="Route Distance", value=round(distance_km, 2), unit="km",
                source=route_est.source, confidence=route_est.confidence
            ))
            if calibrated_duration_hours:
                assumptions.append(Assumption(
                    metric="Route Duration",
                    value=round(calibrated_duration_hours, 2),
                    unit="hours",
                    source="corridor_history" if lane_samples >= 2 and delay_mult >= 1.15 else route_est.source,
                    confidence=route_est.confidence,
                    sample_size=lane_samples if lane_samples >= 2 else None,
                ))

        # 2. Fetch Entities (if provided)
        vehicle = None
        if request.vehicle_id:
            vehicle = await self.db.get(Vehicle, request.vehicle_id)
            if vehicle and vehicle.company_id != company_id:
                vehicle = None
                
        driver = None
        if request.driver_id:
            driver = await self.db.get(Driver, request.driver_id)
            if driver and driver.company_id != company_id:
                driver = None

        # 3. Suitability Checks
        v_suit = None
        d_suit = None
        c_suit = None
        q_suit = None
        
        suit_res = await self.dispatch_suitability.evaluate_dispatch_suitability(
            company_id=company_id,
            vehicle_id=request.vehicle_id,
            driver_id=request.driver_id,
            planned_start=request.planned_start_time,
            planned_end=request.planned_end_time,
            route_distance_km=distance_km,
            cargo_weight=request.cargo_weight,
            cargo_category=request.cargo_category,
            required_vehicle_class=request.required_vehicle_class,
            required_driver_qualification=request.required_driver_qualification,
            cargo_temperature_required=request.cargo_temperature_required,
            enable_compliance_hard_block=cfg.enable_compliance_hard_block,
        )

        for w in suit_res.warnings:
            if w not in warnings:
                warnings.append(w)

        if vehicle:
            v_suit = suit_res.vehicle_suitability
            if v_suit.status != SuitabilityStatus.SUITABLE:
                severity = "HIGH" if v_suit.status == SuitabilityStatus.UNSUITABLE else "MEDIUM"
                risk_factors.append(RiskFactor(factor="Vehicle Suitability", severity=severity, description=" ".join(v_suit.reasons)))
                reasons.append(RecommendationReason(factor_type="negative", description=" ".join(v_suit.reasons)))

            c_suit = suit_res.cargo_suitability
            if c_suit.status != SuitabilityStatus.SUITABLE:
                severity = "HIGH" if c_suit.status == SuitabilityStatus.UNSUITABLE else "MEDIUM"
                risk_factors.append(RiskFactor(factor="Cargo Capability", severity=severity, description=" ".join(c_suit.reasons)))
                reasons.append(RecommendationReason(factor_type="negative", description=" ".join(c_suit.reasons)))

        if driver:
            d_suit = suit_res.driver_suitability
            if d_suit.status != SuitabilityStatus.SUITABLE:
                severity = "HIGH" if d_suit.status == SuitabilityStatus.UNSUITABLE else "MEDIUM"
                risk_factors.append(RiskFactor(factor="Driver Suitability", severity=severity, description=" ".join(d_suit.reasons)))
                reasons.append(RecommendationReason(factor_type="negative", description=" ".join(d_suit.reasons)))

            q_suit = suit_res.qualification_suitability
            if q_suit.status != SuitabilityStatus.SUITABLE:
                severity = "HIGH" if q_suit.status == SuitabilityStatus.UNSUITABLE else "MEDIUM"
                risk_factors.append(RiskFactor(factor="Driver Qualification", severity=severity, description=" ".join(q_suit.reasons)))
                reasons.append(RecommendationReason(factor_type="negative", description=" ".join(q_suit.reasons)))

        # 4. Economics Calculation
        expected_fuel_liters = 0.0
        expected_fuel_cost = 0.0
        expected_toll = 0.0
        driver_cost = 0.0
        wear_cost = 0.0
        
        if distance_km > 0:
            if vehicle:
                mileage, assumption = await self.vehicle_intelligence.get_mileage_estimate(
                    vehicle.id,
                    cargo_weight=request.cargo_weight,
                    vehicle=vehicle,
                )
                assumptions.append(assumption)
                data_sources.add(assumption.source)
            else:
                # No specific vehicle selected yet; check if required vehicle class was specified
                from services.routing.cost_service import DEFAULT_MILEAGE_BY_CLASS
                req_class = request.required_vehicle_class.upper() if request.required_vehicle_class else None
                if req_class and req_class in DEFAULT_MILEAGE_BY_CLASS:
                    mileage = DEFAULT_MILEAGE_BY_CLASS[req_class]
                    assumptions.append(Assumption(
                        metric="Fuel Efficiency", value=mileage, unit="km/L",
                        source=f"benchmark_{req_class.lower()}", confidence="MEDIUM"
                    ))
                    data_sources.add("vehicle_class_benchmark")
                else:
                    # System default fleet average
                    mileage = cfg.default_fuel_efficiency_kmpl
                    assumptions.append(Assumption(
                        metric="Fuel Efficiency", value=mileage, unit="km/L",
                        source="system_default", confidence="LOW"
                    ))
                    data_sources.add("system_default")
                
            effective_fuel_price, price_source, price_conf, price_samples = await self._get_effective_fuel_price(
                company_id, default_price=cfg.default_fuel_price_per_liter
            )
            assumptions.append(Assumption(
                metric="Fuel Price",
                value=effective_fuel_price,
                unit="INR/L",
                source=price_source,
                confidence=price_conf,
                sample_size=price_samples,
            ))
            if price_source != "system_default":
                data_sources.add(price_source)

            expected_fuel_liters = distance_km / mileage if mileage > 0 else 0.0
            expected_fuel_cost = expected_fuel_liters * effective_fuel_price
            
            cost_breakdown.append(CostComponent(
                category="FUEL", label="Expected Fuel Cost", amount=round(expected_fuel_cost, 2), source="calculated"
            ))
            
            # Tolls
            expected_toll = route_est.toll_estimate
            if expected_toll is None:
                # Fallback to config
                expected_toll = distance_km * cfg.default_toll_rate_per_km
                cost_breakdown.append(CostComponent(
                    category="TOLL", label="Estimated Tolls", amount=round(expected_toll, 2), source="estimated"
                ))
            else:
                cost_breakdown.append(CostComponent(
                    category="TOLL", label="Toll Cost", amount=round(expected_toll, 2), source=route_est.source
                ))
                
            # Driver Cost (use calibrated duration when available)
            eff_duration = calibrated_duration_hours or route_est.duration_hours
            driver_cost = cfg.default_driver_cost_per_day
            if eff_duration and eff_duration > 12:
                driver_cost = driver_cost * (eff_duration / 12.0)
                
            cost_breakdown.append(CostComponent(
                category="DRIVER", label="Driver Allowance/Cost", amount=round(driver_cost, 2), source="estimated"
            ))
            
            # Maintenance / Wear & Tear (slightly scaled by cargo load factor if known)
            wear_multiplier = 1.0
            if request.cargo_weight and vehicle and getattr(vehicle, "payload_capacity_tonnes", None):
                cap = vehicle.payload_capacity_tonnes
                if cap and cap > 0:
                    load_ratio = max(0.0, min(1.2, request.cargo_weight / cap))
                    wear_multiplier = 1.0 + max(0.0, (load_ratio - 0.5)) * 0.25
            wear_cost = distance_km * cfg.default_operating_cost_per_km * wear_multiplier
            cost_breakdown.append(CostComponent(
                category="MAINTENANCE", label="Vehicle Wear & Tear", amount=round(wear_cost, 2), source="estimated"
            ))
            
            expected_total_cost = expected_fuel_cost + expected_toll + driver_cost + wear_cost
            
        else:
            # Cannot calculate economics without distance
            expected_total_cost = request.planned_cost or 0.0
            if expected_total_cost > 0:
                cost_breakdown.append(CostComponent(
                    category="TOTAL", label="User Provided Cost", amount=expected_total_cost, source="user_input"
                ))
                
        # 5. Profitability & Margin + Empty Return Analysis
        expected_revenue = request.revenue
        expected_profit = None
        expected_margin_pct = None
        min_freight = None
        has_backhaul: Optional[bool] = None
        empty_return_cost: Optional[float] = None
        round_trip_breakeven: Optional[float] = None
        
        if expected_total_cost > 0:
            target_ratio = cfg.target_margin_pct / 100.0
            if 0 < target_ratio < 0.9:
                min_freight = round(expected_total_cost / (1.0 - target_ratio), 2)
            else:
                min_freight = round(expected_total_cost * (1 + target_ratio), 2)

        if (
            cfg.enable_empty_return_analysis
            and distance_km >= 150
            and request.destination_lat is not None
            and request.destination_lng is not None
        ):
            has_backhaul = await self._has_scheduled_backhaul(
                company_id=company_id,
                vehicle_id=vehicle.id if vehicle else None,
                dest_lat=request.destination_lat,
                dest_lng=request.destination_lng,
                planned_end=request.planned_end_time,
            )
            if not has_backhaul and expected_total_cost > 0:
                # Empty return repositioning cost (empty mileage ~10% better, reduced wear)
                empty_fuel = (distance_km / (mileage * 1.1)) * effective_fuel_price if mileage > 0 else 0.0
                empty_wear = distance_km * cfg.default_operating_cost_per_km * 0.7
                empty_return_cost = round(empty_fuel + (expected_toll or 0.0) + empty_wear, 2)
                round_trip_breakeven = round(expected_total_cost + empty_return_cost, 2)
                risk_factors.append(RiskFactor(
                    factor="No Return Load Scheduled",
                    severity="LOW",
                    description=(
                        f"No backhaul trip found near destination. Unpaired empty return could add "
                        f"~₹{empty_return_cost:,.0f} (round-trip breakeven: ₹{round_trip_breakeven:,.0f})."
                    ),
                ))
            
        if expected_revenue is not None and expected_total_cost > 0:
            expected_profit = expected_revenue - expected_total_cost
            expected_margin_pct = (expected_profit / expected_revenue) * 100 if expected_revenue > 0 else 0.0
            
            if expected_margin_pct < cfg.review_margin_pct:
                risk_factors.append(RiskFactor(
                    factor="Low Margin", 
                    severity="HIGH" if expected_margin_pct < 0 else "MEDIUM",
                    description=f"Expected margin is {expected_margin_pct:.1f}% (target: {cfg.target_margin_pct}%)."
                ))
                if expected_margin_pct < 0:
                     reasons.append(RecommendationReason(factor_type="negative", description="Trip results in a financial loss."))
                else:
                     reasons.append(RecommendationReason(factor_type="negative", description="Trip margin is below acceptable threshold."))
            elif expected_margin_pct < cfg.take_margin_pct:
                risk_factors.append(RiskFactor(
                    factor="Moderate Margin",
                    severity="MEDIUM",
                    description=f"Expected margin ({expected_margin_pct:.1f}%) is below TAKE threshold ({cfg.take_margin_pct}%)."
                ))
                reasons.append(RecommendationReason(factor_type="negative", description=f"Margin ({expected_margin_pct:.1f}%) requires review against {cfg.take_margin_pct}% target."))
            else:
                reasons.append(RecommendationReason(factor_type="positive", description=f"Healthy expected margin of {expected_margin_pct:.1f}%."))

        # Check long-haul fatigue risk
        if distance_km > 750 or (route_est.duration_hours and route_est.duration_hours > 14):
            risk_factors.append(RiskFactor(
                factor="Long-Haul Fatigue Risk",
                severity="MEDIUM",
                description=f"Long-haul route ({distance_km:.0f} km) requires mandatory driver rest stops or co-driver."
            ))
            if "Ensure driver rest schedules or relief driver are arranged for long-haul transit." not in warnings:
                warnings.append("Ensure driver rest schedules or relief driver are arranged for long-haul transit.")

        # 6. Overall Confidence and Risk Level
        conf_level = ConfidenceLevel.HIGH
        overall_risk = RiskLevel.LOW
        conf_reasons = []

        if not distance_km:
            conf_level = ConfidenceLevel.INSUFFICIENT
            overall_risk = RiskLevel.HIGH
            conf_reasons.append("Missing distance calculation.")
        elif not vehicle:
            conf_level = ConfidenceLevel.MEDIUM
            overall_risk = RiskLevel.MEDIUM
            conf_reasons.append("No vehicle selected, using fleet average mileage.")
        else:
            conf_reasons.append("Using vehicle-specific data.")
            
        if not expected_revenue:
            conf_level = ConfidenceLevel.MEDIUM
            conf_reasons.append("No revenue provided, cannot calculate profitability.")

        has_high_risk = any(r.severity == "HIGH" for r in risk_factors)
        has_med_risk = any(r.severity == "MEDIUM" for r in risk_factors)

        if has_high_risk:
            overall_risk = RiskLevel.HIGH
        elif has_med_risk:
             overall_risk = RiskLevel.MEDIUM

        # 7. Final Recommendation Decision
        rec = RecommendationDecision.TAKE
        
        if overall_risk == RiskLevel.HIGH:
            rec = RecommendationDecision.AVOID
        elif overall_risk == RiskLevel.MEDIUM:
            rec = RecommendationDecision.REVIEW
            
        # Hard overrides
        if expected_margin_pct is not None and expected_margin_pct < 0:
            rec = RecommendationDecision.AVOID

        if suit_res.hard_failures or not suit_res.is_dispatchable:
            if vehicle or driver:
                rec = RecommendationDecision.AVOID
                overall_risk = RiskLevel.HIGH

        if not vehicle and rec == RecommendationDecision.TAKE:
            rec = RecommendationDecision.REVIEW # Can't blindly take without seeing the vehicle assigned

        if not reasons and rec == RecommendationDecision.TAKE:
            reasons.append(RecommendationReason(factor_type="positive", description="All factors are favorable."))

        # Check for progressive inputs missing warning
        if not request.origin_location or not request.destination_location:
            warnings.append("Enter pickup and destination to calculate route.")
        if not vehicle:
            warnings.append("Select a truck to calculate vehicle-specific profitability.")
        if not request.revenue:
            warnings.append("Enter expected freight revenue to evaluate profitability.")

        return PreTripIntelligenceResponse(
            recommendation=rec,
            recommendation_reasons=reasons,
            expected_distance=distance_km if distance_km > 0 else None,
            expected_duration_hours=calibrated_duration_hours or route_est.duration_hours,
            route_polyline=route_est.polyline,
            expected_fuel_liters=expected_fuel_liters if expected_fuel_liters > 0 else None,
            expected_fuel_cost=expected_fuel_cost if expected_fuel_cost > 0 else None,
            expected_toll=expected_toll if expected_toll and expected_toll > 0 else None,
            expected_driver_cost=driver_cost if distance_km > 0 else None,
            expected_other_cost=wear_cost if distance_km > 0 else None,
            expected_total_cost=expected_total_cost if expected_total_cost > 0 else None,
            expected_revenue=expected_revenue,
            expected_profit=expected_profit,
            expected_margin_pct=expected_margin_pct,
            minimum_recommended_freight=min_freight,
            has_backhaul_scheduled=has_backhaul,
            estimated_empty_return_cost=empty_return_cost,
            round_trip_breakeven_freight=round_trip_breakeven,
            cost_breakdown=cost_breakdown,
            risk_level=overall_risk,
            risk_factors=risk_factors,
            confidence_level=conf_level,
            confidence_reasons=conf_reasons,
            vehicle_suitability=v_suit,
            driver_suitability=d_suit,
            cargo_suitability=c_suit,
            qualification_suitability=q_suit,
            assumptions=assumptions,
            data_sources=list(data_sources),
            warnings=warnings,
            intelligence_version=intelligence_config.intelligence_version,
            calculated_at=datetime.now(timezone.utc)
        )
