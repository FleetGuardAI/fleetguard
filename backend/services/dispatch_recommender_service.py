"""
FleetGuard — Dispatch Asset Recommender Service
Ranks eligible vehicles and drivers for a candidate trip based on suitability,
proximity (deadhead km), fuel efficiency, and driver score.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models.driver_domain import Driver, DriverStatus
from models.location_tracking import VehicleCurrentLocation
from models.vehicle_domain import Vehicle, VehicleStatus
from schemas.pre_trip_intelligence import (
    AssetRecommendationResponse,
    AssetRecommendRequest,
    DriverRecommendationItem,
    SuitabilityStatus,
    VehicleRecommendationItem,
)
from services.deviation_service import haversine_distance
from services.dispatch_suitability_service import DispatchSuitabilityService
from services.trip_intelligence_config import load_company_intelligence_config
from services.vehicle_intelligence import VehicleIntelligence

logger = logging.getLogger("fleetguard.dispatch_recommender")


class DispatchRecommenderService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.suitability = DispatchSuitabilityService(db)

    async def recommend_assets(
        self, req: AssetRecommendRequest, company_id: int
    ) -> AssetRecommendationResponse:
        cfg = await load_company_intelligence_config(self.db, company_id)
        veh_intel = VehicleIntelligence(self.db, cfg)

        # Resolve effective fuel price once
        from services.pre_trip_intelligence import PreTripIntelligenceService
        pti = PreTripIntelligenceService(self.db)
        eff_fuel_price, _, _, _ = await pti._get_effective_fuel_price(company_id, default_price=cfg.default_fuel_price_per_liter)

        # Fetch all active vehicles and drivers for company
        v_res = await self.db.execute(
            select(Vehicle).where(Vehicle.company_id == company_id, Vehicle.status == VehicleStatus.ACTIVE)
        )
        vehicles = list(v_res.scalars().all())

        d_res = await self.db.execute(
            select(Driver).where(Driver.company_id == company_id, Driver.status == DriverStatus.ACTIVE)
        )
        drivers = list(d_res.scalars().all())

        # Fetch live locations for deadhead calculation
        v_locs: dict[int, tuple[float, float]] = {}
        if vehicles and req.origin_lat is not None and req.origin_lng is not None:
            loc_res = await self.db.execute(
                select(VehicleCurrentLocation).where(
                    VehicleCurrentLocation.vehicle_id.in_([v.id for v in vehicles])
                )
            )
            for vl in loc_res.scalars().all():
                if vl.latitude is not None and vl.longitude is not None:
                    v_locs[vl.vehicle_id] = (vl.latitude, vl.longitude)

        vehicle_items: List[VehicleRecommendationItem] = []
        for v in vehicles:
            suit = await self.suitability.evaluate_dispatch_suitability(
                company_id=company_id,
                vehicle_id=v.id,
                planned_start=req.planned_start_time,
                planned_end=req.planned_end_time,
                route_distance_km=req.route_distance_km,
                cargo_weight=req.cargo_weight,
                cargo_category=req.cargo_category,
                required_vehicle_class=req.required_vehicle_class,
                cargo_temperature_required=req.cargo_temperature_required,
                enable_compliance_hard_block=cfg.enable_compliance_hard_block,
            )

            # Combined vehicle readiness status (operational + cargo)
            v_status = suit.vehicle_suitability.status
            c_status = suit.cargo_suitability.status
            if v_status == SuitabilityStatus.UNSUITABLE or c_status == SuitabilityStatus.UNSUITABLE:
                combined_status = SuitabilityStatus.UNSUITABLE
            elif v_status == SuitabilityStatus.MARGINAL or c_status == SuitabilityStatus.MARGINAL:
                combined_status = SuitabilityStatus.MARGINAL
            else:
                combined_status = SuitabilityStatus.SUITABLE

            reasons = list(dict.fromkeys(suit.vehicle_suitability.reasons + suit.cargo_suitability.reasons))

            mileage, _ = await veh_intel.get_mileage_estimate(v.id, cargo_weight=req.cargo_weight, vehicle=v)
            est_mileage = mileage or cfg.default_fuel_efficiency_kmpl
            est_fuel_cost = (
                round((req.route_distance_km / est_mileage) * eff_fuel_price, 2)
                if req.route_distance_km and est_mileage > 0
                else None
            )

            deadhead_km: Optional[float] = None
            if v.id in v_locs and req.origin_lat is not None and req.origin_lng is not None:
                deadhead_m = haversine_distance(v_locs[v.id][0], v_locs[v.id][1], req.origin_lat, req.origin_lng)
                deadhead_km = round(deadhead_m / 1000.0, 1)

            # Composite score (0-100)
            score = 100.0 if combined_status == SuitabilityStatus.SUITABLE else (
                65.0 if combined_status == SuitabilityStatus.MARGINAL else 15.0
            )
            if deadhead_km is not None:
                # Penalize deadhead distance up to 25 points (e.g. 250km deadhead = -25)
                score -= min(25.0, deadhead_km * 0.1)
            # Reward better mileage slightly (+0 to +10)
            score += min(10.0, max(0.0, (est_mileage - 3.0) * 2.0))
            score = round(max(0.0, min(100.0, score)), 1)

            vehicle_items.append(
                VehicleRecommendationItem(
                    vehicle_id=v.id,
                    registration_number=v.registration_number,
                    vehicle_class=v.vehicle_class,
                    suitability_status=combined_status,
                    score=score,
                    deadhead_km=deadhead_km,
                    estimated_mileage_kmpl=round(est_mileage, 2),
                    estimated_fuel_cost=est_fuel_cost,
                    reasons=reasons[:3],
                )
            )

        vehicle_items.sort(key=lambda x: x.score, reverse=True)

        driver_items: List[DriverRecommendationItem] = []
        for d in drivers:
            suit = await self.suitability.evaluate_dispatch_suitability(
                company_id=company_id,
                driver_id=d.id,
                planned_start=req.planned_start_time,
                planned_end=req.planned_end_time,
                route_distance_km=req.route_distance_km,
                cargo_category=req.cargo_category,
                required_driver_qualification=req.required_driver_qualification,
                enable_compliance_hard_block=cfg.enable_compliance_hard_block,
            )

            d_status = suit.driver_suitability.status
            q_status = suit.qualification_suitability.status
            if d_status == SuitabilityStatus.UNSUITABLE or q_status == SuitabilityStatus.UNSUITABLE:
                combined_status = SuitabilityStatus.UNSUITABLE
            elif d_status == SuitabilityStatus.MARGINAL or q_status == SuitabilityStatus.MARGINAL:
                combined_status = SuitabilityStatus.MARGINAL
            else:
                combined_status = SuitabilityStatus.SUITABLE

            reasons = list(dict.fromkeys(suit.driver_suitability.reasons + suit.qualification_suitability.reasons))
            base = 80.0 if combined_status == SuitabilityStatus.SUITABLE else (
                50.0 if combined_status == SuitabilityStatus.MARGINAL else 10.0
            )
            drv_score = float(getattr(d, "driver_score", 85.0) or 85.0)
            score = round(max(0.0, min(100.0, base + (drv_score - 50.0) * 0.4)), 1)

            driver_items.append(
                DriverRecommendationItem(
                    driver_id=d.id,
                    name=d.name,
                    driver_score=round(drv_score, 1),
                    suitability_status=combined_status,
                    score=score,
                    reasons=reasons[:3],
                )
            )

        driver_items.sort(key=lambda x: x.score, reverse=True)

        return AssetRecommendationResponse(
            vehicles=vehicle_items[:5],
            drivers=driver_items[:5],
        )
