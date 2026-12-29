import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { Truck, User, Calendar, MapPin, DollarSign, Activity, AlertCircle, Loader2, ShieldAlert, Route, Sparkles, Plus, X } from 'lucide-react';
import { getVehicles } from '@/api/vehicleApi';
import { getDrivers } from '@/api/driverApi';
import { createTrip, evaluateTripIntelligence, recommendTripAssets, getCorridorBenchmark } from '@/api/tripApi';
import { locationApi } from '@/api/locationApi';
import { Button } from '@/components/ui/Button';
import { Input, Select } from '@/components/ui/Input';
import { Card } from '@/components/ui/Card';
import { Modal } from '@/components/ui/Modal';

import { useToast } from '@/components/ui/Toast';
import { LocationAutocomplete } from '@/components/trip/LocationAutocomplete';
import { RouteMap } from '@/components/trip/RouteMap';
import { IntelligencePanel } from '@/components/trip/IntelligencePanel';
import { motion } from 'framer-motion';
import { cn } from '@/utils/cn';
import { isValidCoord } from '@/utils/coords';

export default function TripForm() {
  const navigate = useNavigate();
  const { success, error } = useToast();

  const [loading, setLoading] = useState(false);
  const [vehicles, setVehicles] = useState([]);
  const [drivers, setDrivers] = useState([]);
  
  // Trip Data
  const [origin, setOrigin] = useState(null);
  const [destination, setDestination] = useState(null);
  const [routeData, setRouteData] = useState(null);
  const [routeOptions, setRouteOptions] = useState([]);
  const [selectedRouteId, setSelectedRouteId] = useState(null);
  const [avoidModalOpen, setAvoidModalOpen] = useState(false);
  const [assetRecommendations, setAssetRecommendations] = useState(null);
  const [recommendingAssets, setRecommendingAssets] = useState(false);
  const [benchmark, setBenchmark] = useState(null);
  const [waypoints, setWaypoints] = useState([]);
  const [newStopLoc, setNewStopLoc] = useState(null);
  const [newStopType, setNewStopType] = useState('STOP');
  
  const [formData, setFormData] = useState({
    vehicle_id: '',
    driver_id: '',
    planned_start_time: '',
    planned_end_time: '',
    revenue: '',
    cargo_weight: '',
    cargo_category: 'GENERAL',
    required_vehicle_class: '',
    required_driver_qualification: '',
    cargo_temperature_required: false,
    receiver_name: '',
    receiver_phone: '',
    receiver_company: '',
    receiver_address: '',
    receiver_city: '',
    receiver_state: '',
    receiver_pincode: '',
    receiver_notes: ''
  });
  // Intelligence State
  const [intelligence, setIntelligence] = useState(null);
  const [evaluating, setEvaluating] = useState(false);
  const [evalError, setEvalError] = useState(null);

  useEffect(() => {
    Promise.all([getVehicles(), getDrivers()])
      .then(([v, d]) => {
        setVehicles(v);
        setDrivers(d);
      })
      .catch(() => error('Load Error', 'Failed to load master data.'));
  }, []);

  // Effect: Auto-calculate ranked route options when origin, destination, or vehicle change
  const hasValidOrigin = isValidCoord(origin?.lat, origin?.lng);
  const hasValidDestination = isValidCoord(destination?.lat, destination?.lng);

  useEffect(() => {
    if (hasValidOrigin && hasValidDestination) {
      let cancelled = false;
      const fetchRoutes = async () => {
        try {
          const optOut = await locationApi.optimizeRoutes({
            origin_lat: origin.lat,
            origin_lng: origin.lng,
            destination_lat: destination.lat,
            destination_lng: destination.lng,
            origin_address: origin.address || origin.description,
            destination_address: destination.address || destination.description,
            vehicle_id: formData.vehicle_id ? Number(formData.vehicle_id) : null,
            vehicle_class: formData.required_vehicle_class || null,
          });
          if (cancelled) return;
          const opts = (optOut.routes || []).map((r, idx) => ({
            ...r,
            id: r.id || `route-${idx}`,
            toll_estimate: r.toll_estimate ?? r.cost_estimate?.toll_estimate ?? null,
            polylineArray: locationApi.decodePolyline(r.polyline),
          }));
          setRouteOptions(opts);
          const rec = opts.find((o) => o.category === 'RECOMMENDED') || opts[0];
          if (rec) {
            setSelectedRouteId(rec.id);
            setRouteData({
              distance_km: rec.distance_km,
              duration_hours: rec.duration_hours,
              toll_estimate: rec.toll_estimate,
              source: rec.provider || optOut.provider,
              polyline: rec.polyline,
              polylineArray: rec.polylineArray,
            });
          }
        } catch (optErr) {
          // Graceful fallback to basic calculateRoute
          try {
            const res = await locationApi.calculateRoute({
              origin_lat: origin.lat,
              origin_lng: origin.lng,
              destination_lat: destination.lat,
              destination_lng: destination.lng
            });
            if (cancelled) return;
            const polylinePoints = locationApi.decodePolyline(res.polyline);
            setRouteOptions([]);
            setSelectedRouteId(null);
            setRouteData({ ...res, polylineArray: polylinePoints });
          } catch (e) {
            console.error("Routing error:", e);
          }
        }
      };
      fetchRoutes();
      return () => { cancelled = true; };
    } else {
      setRouteOptions([]);
      setSelectedRouteId(null);
      setRouteData(null);
    }
  }, [origin, destination, formData.vehicle_id, formData.required_vehicle_class]);

  const handleSelectRouteOption = (opt) => {
    setSelectedRouteId(opt.id);
    setRouteData({
      distance_km: opt.distance_km,
      duration_hours: opt.duration_hours,
      toll_estimate: opt.toll_estimate ?? opt.cost_estimate?.toll_estimate ?? null,
      source: opt.provider,
      polyline: opt.polyline,
      polylineArray: opt.polylineArray,
    });
  };

  // Effect: Debounced Progressive Intelligence Evaluation
  useEffect(() => {
    const timer = setTimeout(async () => {
      if (!origin && !destination && !formData.vehicle_id && !formData.revenue) {
        setIntelligence(null);
        return;
      }

      setEvaluating(true);
      setEvalError(null);
      try {
        const payload = {
          origin_location: origin?.address || origin?.description || origin?.main_text || null,
          origin_lat: origin?.lat,
          origin_lng: origin?.lng,
          origin_place_id: origin?.place_id,
          destination_location: destination?.address || destination?.description || destination?.main_text || null,
          destination_lat: destination?.lat,
          destination_lng: destination?.lng,
          destination_place_id: destination?.place_id,
          route_distance_km: routeData?.distance_km,
          route_duration_hours: routeData?.duration_hours,
          route_toll_estimate: routeData?.toll_estimate ?? null,
          route_polyline: routeData?.polyline || null,
          vehicle_id: formData.vehicle_id ? Number(formData.vehicle_id) : null,
          driver_id: formData.driver_id ? Number(formData.driver_id) : null,
          revenue: formData.revenue ? Number(formData.revenue) : null,
          cargo_weight: formData.cargo_weight ? Number(formData.cargo_weight) : null,
          cargo_category: formData.cargo_category || 'GENERAL',
          required_vehicle_class: formData.required_vehicle_class || null,
          required_driver_qualification: formData.required_driver_qualification || null,
          cargo_temperature_required: Boolean(formData.cargo_temperature_required),
          planned_start_time: formData.planned_start_time || null,
          planned_end_time: formData.planned_end_time || null
        };
        
        const intel = await evaluateTripIntelligence(payload);
        setIntelligence(intel);
      } catch (e) {
        setEvalError(e.message || "Failed to evaluate trip economics.");
      } finally {
        setEvaluating(false);
      }
    }, 600);

    return () => clearTimeout(timer);
  }, [origin, destination, routeData, formData]);

  useEffect(() => {
    if (hasValidOrigin && hasValidDestination) {
      getCorridorBenchmark({
        origin_lat: origin.lat,
        origin_lng: origin.lng,
        destination_lat: destination.lat,
        destination_lng: destination.lng,
      })
        .then(setBenchmark)
        .catch(() => setBenchmark(null));
    } else {
      setBenchmark(null);
    }
  }, [origin?.lat, origin?.lng, destination?.lat, destination?.lng]);

  const executeDispatch = async () => {
    setLoading(true);
    try {
      const payload = {
        ...formData,
        origin_location: origin.address || origin.description,
        origin_lat: origin.lat,
        origin_lng: origin.lng,
        origin_place_id: origin.place_id,
        origin_address: origin.address,
        destination_location: destination.address || destination.description,
        destination_lat: destination.lat,
        destination_lng: destination.lng,
        destination_place_id: destination.place_id,
        destination_address: destination.address,
        route_distance_km: routeData?.distance_km,
        route_duration_hours: routeData?.duration_hours,
        route_toll_estimate: routeData?.toll_estimate,
        route_provider: routeData?.source,
        route_polyline: routeData?.polyline,
        waypoints: waypoints.length > 0 ? waypoints : null,
        revenue: formData.revenue ? Number(formData.revenue) : null,
        cargo_weight: formData.cargo_weight ? Number(formData.cargo_weight) : null,
        cargo_category: formData.cargo_category || 'GENERAL',
        required_vehicle_class: formData.required_vehicle_class || null,
        required_driver_qualification: formData.required_driver_qualification || null,
        cargo_temperature_required: Boolean(formData.cargo_temperature_required),
        receiver_name: formData.receiver_name,
        receiver_phone: formData.receiver_phone,
        receiver_company: formData.receiver_company || null,
        receiver_address: formData.receiver_address,
        receiver_city: formData.receiver_city,
        receiver_state: formData.receiver_state || null,
        receiver_pincode: formData.receiver_pincode,
        receiver_notes: formData.receiver_notes || null,
      };
      
      const trip = await createTrip(payload);
      success('Dispatch Successful', `Trip ${trip.trip_id} created.`);
      setAvoidModalOpen(false);
      navigate(`/dashboard/trips/${trip.id}`);
    } catch (e) {
      error('Dispatch Error', e.message || 'Failed to dispatch trip.');
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!hasValidOrigin || !hasValidDestination) {
      error('Validation Error', 'Please pick valid pickup and dropoff suggestions with coordinates from the dropdown.');
      return;
    }
    if (!formData.vehicle_id || !formData.driver_id) {
      error('Validation Error', 'Please assign a vehicle and driver.');
      return;
    }
    if (!formData.receiver_name || !formData.receiver_phone || !formData.receiver_address || !formData.receiver_city || !formData.receiver_pincode) {
      error('Validation Error', 'Please fill in all required Receiver Information fields.');
      return;
    }

    if (intelligence?.recommendation === 'AVOID') {
      setAvoidModalOpen(true);
      return;
    }

    await executeDispatch();
  };

  const handleRecommendAssets = async () => {
    setRecommendingAssets(true);
    try {
      const res = await recommendTripAssets({
        origin_lat: origin?.lat ?? null,
        origin_lng: origin?.lng ?? null,
        destination_lat: destination?.lat ?? null,
        destination_lng: destination?.lng ?? null,
        route_distance_km: routeData?.distance_km ?? null,
        planned_start_time: formData.planned_start_time || null,
        planned_end_time: formData.planned_end_time || null,
        cargo_weight: formData.cargo_weight ? Number(formData.cargo_weight) : null,
        cargo_category: formData.cargo_category || 'GENERAL',
        required_vehicle_class: formData.required_vehicle_class || null,
        required_driver_qualification: formData.required_driver_qualification || null,
        cargo_temperature_required: Boolean(formData.cargo_temperature_required),
      });
      setAssetRecommendations(res);
    } catch (e) {
      error('Recommendation Failed', e.message || 'Could not compute asset recommendations.');
    } finally {
      setRecommendingAssets(false);
    }
  };

  return (
    <div className="flex flex-col gap-6 max-w-7xl mx-auto w-full mb-10">
      <div className="flex flex-col md:flex-row justify-between items-start md:items-center gap-4">
        <div>
          <h1 className="text-2xl font-bold text-content flex items-center gap-2">
            Intelligent Dispatch
            <Badge variant="brand" className="ml-2">Trip Intel 2.0</Badge>
          </h1>
          <p className="text-content-muted">Progressive evaluation powered by FleetGuard Intelligence</p>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
        
        {/* LEFT COLUMN: Inputs */}
        <div className="lg:col-span-5 space-y-6">
          <form id="trip-form" onSubmit={handleSubmit} className="space-y-6">
            
            {/* 1. Route Section */}
            <Card className="p-6">
              <h2 className="text-lg font-semibold text-content mb-4 flex items-center gap-2">
                <MapPin className="w-5 h-5 text-brand-500" />
                1. Route Selection
              </h2>
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-content mb-1">Pickup Location</label>
                  <LocationAutocomplete 
                    value={origin} 
                    onChange={setOrigin} 
                    placeholder="Search origin..." 
                  />
                  {origin && !hasValidOrigin && (
                    <p className="mt-1 text-xs text-amber-700" data-testid="origin-coords-warning">
                      Select a valid suggestion from the dropdown to set pickup coordinates.
                    </p>
                  )}
                </div>
                <div>
                  <label className="block text-sm font-medium text-content mb-1">Dropoff Location</label>
                  <LocationAutocomplete 
                    value={destination} 
                    onChange={setDestination} 
                    placeholder="Search destination..." 
                  />
                  {destination && !hasValidDestination && (
                    <p className="mt-1 text-xs text-amber-700" data-testid="destination-coords-warning">
                      Select a valid suggestion from the dropdown to set dropoff coordinates.
                    </p>
                  )}
                </div>

                {/* Multi-Stop Waypoints Editor */}
                <div className="pt-2 border-t border-border/60 space-y-2">
                  <label className="block text-xs font-medium text-content-secondary">
                    Intermediate Stops / Waypoints (Optional)
                  </label>
                  <div className="flex flex-col sm:flex-row gap-2">
                    <div className="flex-1">
                      <LocationAutocomplete
                        value={newStopLoc}
                        onChange={setNewStopLoc}
                        placeholder="Add en-route stop, fuel pump, or weighbridge..."
                      />
                    </div>
                    <select
                      value={newStopType}
                      onChange={(e) => setNewStopType(e.target.value)}
                      className="px-2 py-2 rounded-lg border border-border bg-white text-xs text-content"
                    >
                      <option value="STOP">Stop</option>
                      <option value="PICKUP">Pickup</option>
                      <option value="DROPOFF">Dropoff</option>
                      <option value="FUEL">Fuel</option>
                      <option value="WEIGHBRIDGE">Weighbridge</option>
                    </select>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      icon={<Plus className="w-3.5 h-3.5" />}
                      disabled={!isValidCoord(newStopLoc?.lat, newStopLoc?.lng)}
                      onClick={() => {
                        if (!newStopLoc) return;
                        setWaypoints((prev) => [
                          ...prev,
                          {
                            name: newStopLoc.address || newStopLoc.description || newStopLoc.main_text || 'Waypoint',
                            lat: newStopLoc.lat ?? null,
                            lng: newStopLoc.lng ?? null,
                            stop_type: newStopType,
                          },
                        ]);
                        setNewStopLoc(null);
                      }}
                    >
                      Add
                    </Button>
                  </div>
                  {waypoints.length > 0 && (
                    <div className="space-y-1.5">
                      {waypoints.map((wp, idx) => (
                        <div key={idx} className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded bg-surface-secondary border border-border text-xs">
                          <span className="truncate text-content">
                            <strong>#{idx + 1} [{wp.stop_type}]</strong> {wp.name}
                          </span>
                          <button
                            type="button"
                            className="text-content-muted hover:text-red-600"
                            onClick={() => setWaypoints((prev) => prev.filter((_, i) => i !== idx))}
                          >
                            <X className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                {hasValidOrigin && hasValidDestination && (
                  <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: 'auto' }} className="space-y-3">
                    <RouteMap 
                      origin={origin} 
                      destination={destination} 
                      routePolyline={routeData?.polylineArray}
                      waypoints={waypoints}
                      alternativePolylines={routeOptions.map((o) => ({
                        id: o.id,
                        coords: o.polylineArray,
                        isSelected: o.id === selectedRouteId,
                        label: o.category_label,
                      }))}
                    />
                    {routeOptions.length > 0 ? (
                      <div className="space-y-2">
                        <div className="text-xs font-medium text-content-secondary flex items-center gap-1.5">
                          <Route className="w-3.5 h-3.5 text-brand-600" /> Select Route Option
                        </div>
                        <div className="grid grid-cols-1 gap-2">
                          {routeOptions.map((opt) => {
                            const isSelected = opt.id === selectedRouteId;
                            return (
                              <button
                                key={opt.id}
                                type="button"
                                onClick={() => handleSelectRouteOption(opt)}
                                className={cn(
                                  "text-left p-2.5 rounded-lg border text-xs transition-all",
                                  isSelected
                                    ? "border-brand-500 bg-brand-50/70 ring-1 ring-brand-500"
                                    : "border-border hover:bg-surface-secondary"
                                )}
                              >
                                <div className="flex items-center justify-between font-semibold text-content">
                                  <span>{opt.category_label || opt.category}</span>
                                  <span>
                                    {opt.distance_km?.toFixed(0)} km • {opt.duration_hours?.toFixed(1)} hrs
                                  </span>
                                </div>
                                <div className="flex items-center justify-between text-[11px] text-content-muted mt-1">
                                  <span className="truncate pr-2">{opt.selection_reason || opt.summary}</span>
                                  {opt.cost_estimate?.direct_travel_cost != null && (
                                    <span className="font-medium text-content shrink-0">
                                      Est. ₹{Math.round(opt.cost_estimate.direct_travel_cost).toLocaleString('en-IN')}
                                    </span>
                                  )}
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    ) : routeData && (
                      <div className="flex justify-between items-center mt-3 text-sm text-content-muted px-2">
                        <span>Distance: <strong>{routeData.distance_km?.toFixed(0)} km</strong></span>
                        <span>Time: <strong>{routeData.duration_hours?.toFixed(1)} hrs</strong></span>
                      </div>
                    )}
                  </motion.div>
                )}
              </div>
            </Card>

            {/* 2. Assignment Section */}
            <Card className="p-6">
              <div className="flex items-center justify-between gap-2 mb-4">
                <h2 className="text-lg font-semibold text-content flex items-center gap-2">
                  <Truck className="w-5 h-5 text-brand-500" />
                  2. Assignment
                </h2>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  icon={<Sparkles className="w-3.5 h-3.5 text-brand-600" />}
                  onClick={handleRecommendAssets}
                  loading={recommendingAssets}
                >
                  Auto-Recommend
                </Button>
              </div>
              {assetRecommendations && (
                <div className="mb-4 p-3 rounded-lg bg-brand-50/40 border border-brand-200 space-y-3 text-xs">
                  <div>
                    <p className="font-semibold text-brand-900 mb-1.5">Top Ranked Trucks (Click to assign)</p>
                    <div className="space-y-1.5">
                      {(assetRecommendations.vehicles || []).slice(0, 3).map((rv) => (
                        <button
                          key={rv.vehicle_id}
                          type="button"
                          onClick={() => setFormData({ ...formData, vehicle_id: String(rv.vehicle_id) })}
                          className={cn(
                            "w-full text-left p-2 rounded border transition-colors flex items-center justify-between",
                            String(formData.vehicle_id) === String(rv.vehicle_id)
                              ? "border-brand-600 bg-white ring-1 ring-brand-500"
                              : "border-border bg-white/80 hover:bg-white"
                          )}
                        >
                          <div>
                            <span className="font-mono font-semibold text-content">{rv.registration_number}</span>
                            <span className="text-content-muted ml-2">
                              {rv.estimated_mileage_kmpl} km/L
                              {rv.deadhead_km != null ? ` • ${rv.deadhead_km} km away` : ''}
                            </span>
                          </div>
                          <span className={cn(
                            "px-1.5 py-0.5 rounded font-semibold",
                            rv.suitability_status === 'SUITABLE' ? "bg-emerald-100 text-emerald-700" :
                            rv.suitability_status === 'MARGINAL' ? "bg-amber-100 text-amber-700" : "bg-rose-100 text-rose-700"
                          )}>
                            {rv.score} pts
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                  <div>
                    <p className="font-semibold text-brand-900 mb-1.5">Top Ranked Drivers (Click to assign)</p>
                    <div className="space-y-1.5">
                      {(assetRecommendations.drivers || []).slice(0, 3).map((rd) => (
                        <button
                          key={rd.driver_id}
                          type="button"
                          onClick={() => setFormData({ ...formData, driver_id: String(rd.driver_id) })}
                          className={cn(
                            "w-full text-left p-2 rounded border transition-colors flex items-center justify-between",
                            String(formData.driver_id) === String(rd.driver_id)
                              ? "border-brand-600 bg-white ring-1 ring-brand-500"
                              : "border-border bg-white/80 hover:bg-white"
                          )}
                        >
                          <div>
                            <span className="font-semibold text-content">{rd.name}</span>
                            {rd.driver_score != null && (
                              <span className="text-content-muted ml-2">Score {rd.driver_score}</span>
                            )}
                          </div>
                          <span className={cn(
                            "px-1.5 py-0.5 rounded font-semibold",
                            rd.suitability_status === 'SUITABLE' ? "bg-emerald-100 text-emerald-700" :
                            rd.suitability_status === 'MARGINAL' ? "bg-amber-100 text-amber-700" : "bg-rose-100 text-rose-700"
                          )}>
                            {rd.score} pts
                          </span>
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              )}
              <div className="space-y-4">
                <div>
                  <label className="block text-sm font-medium text-content mb-1">Assign Truck</label>
                  <Select
                    value={formData.vehicle_id}
                    onChange={(e) => setFormData({...formData, vehicle_id: e.target.value})}
                  >
                    <option value="">Select Truck</option>
                    {vehicles.map(v => (
                      <option key={v.id} value={v.id}>{v.registration_number}</option>
                    ))}
                  </Select>
                </div>
                <div>
                  <label className="block text-sm font-medium text-content mb-1">Assign Driver</label>
                  <Select
                    value={formData.driver_id}
                    onChange={(e) => setFormData({...formData, driver_id: e.target.value})}
                  >
                    <option value="">Select Driver</option>
                    {drivers.length === 0 ? (
                      <option disabled value="">No eligible drivers available</option>
                    ) : (
                      drivers.map(d => (
                        <option key={d.id} value={d.id}>{d.name || d.driver_name || d.id}</option>
                      ))
                    )}
                  </Select>
                </div>
              </div>
            </Card>

            {/* 3. Freight & Timings */}
            <Card className="p-6">
              <h2 className="text-lg font-semibold text-content mb-4 flex items-center gap-2">
                <DollarSign className="w-5 h-5 text-brand-500" />
                3. Freight & Schedule
              </h2>
              <div className="space-y-4">
                <Input
                  label="Expected Freight Revenue (₹)"
                  type="number"
                  placeholder="e.g., 45000"
                  icon={<DollarSign className="w-4 h-4" />}
                  value={formData.revenue}
                  onChange={(e) => setFormData({...formData, revenue: e.target.value})}
                />
                
                <div className="grid grid-cols-2 gap-4">
                  <Input
                    label="Start Date/Time"
                    type="datetime-local"
                    icon={<Calendar className="w-4 h-4" />}
                    value={formData.planned_start_time}
                    onChange={(e) => setFormData({...formData, planned_start_time: e.target.value})}
                  />
                  <Input
                    label="Expected Delivery"
                    type="datetime-local"
                    icon={<Calendar className="w-4 h-4" />}
                    value={formData.planned_end_time}
                    onChange={(e) => setFormData({...formData, planned_end_time: e.target.value})}
                  />
                </div>
                
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <Input
                    label="Cargo Weight (Tons) - Optional"
                    type="number"
                    placeholder="e.g., 18"
                    value={formData.cargo_weight}
                    onChange={(e) => setFormData({...formData, cargo_weight: e.target.value})}
                  />
                  <div>
                    <label className="block text-sm font-medium text-content mb-1">Cargo Category</label>
                    <Select
                      value={formData.cargo_category}
                      onChange={(e) => setFormData({...formData, cargo_category: e.target.value})}
                    >
                      <option value="GENERAL">General Freight</option>
                      <option value="PERISHABLE">Perishable / Cold Chain</option>
                      <option value="HAZARDOUS">Hazardous (HAZMAT)</option>
                      <option value="LIQUID">Liquid / Tanker</option>
                      <option value="BULK">Bulk Cargo</option>
                    </Select>
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div>
                    <label className="block text-sm font-medium text-content mb-1">Required Vehicle Class</label>
                    <Select
                      value={formData.required_vehicle_class}
                      onChange={(e) => setFormData({...formData, required_vehicle_class: e.target.value})}
                    >
                      <option value="">Any Eligible Class</option>
                      <option value="LIGHT_COMMERCIAL">Light Commercial</option>
                      <option value="MEDIUM_DUTY">Medium Duty</option>
                      <option value="HEAVY_DUTY">Heavy Duty</option>
                      <option value="TRAILER">Trailer</option>
                      <option value="TANKER">Tanker</option>
                    </Select>
                  </div>
                  <div>
                    <label className="block text-sm font-medium text-content mb-1">Required Driver Qualification</label>
                    <Select
                      value={formData.required_driver_qualification}
                      onChange={(e) => setFormData({...formData, required_driver_qualification: e.target.value})}
                    >
                      <option value="">Standard License</option>
                      <option value="HGV">HGV</option>
                      <option value="HMV">HMV</option>
                      <option value="HAZMAT">HAZMAT</option>
                    </Select>
                  </div>
                </div>

                <label className="flex items-center gap-2 text-sm text-content cursor-pointer pt-1">
                  <input
                    type="checkbox"
                    checked={Boolean(formData.cargo_temperature_required)}
                    onChange={(e) => setFormData({...formData, cargo_temperature_required: e.target.checked})}
                    className="rounded border-border text-brand-600 focus:ring-brand-500"
                  />
                  <span>Requires temperature-controlled / reefer vehicle</span>
                </label>
              </div>
            </Card>

            {/* 4. Receiver Information */}
            <Card className="p-6">
              <h2 className="text-lg font-semibold text-content mb-4 flex items-center gap-2">
                <User className="w-5 h-5 text-brand-500" />
                4. Receiver Information
              </h2>
              <div className="space-y-4">
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <Input
                    label="Receiver Name *"
                    value={formData.receiver_name}
                    onChange={(e) => setFormData({...formData, receiver_name: e.target.value})}
                    required
                  />
                  <Input
                    label="Receiver Phone *"
                    type="tel"
                    value={formData.receiver_phone}
                    onChange={(e) => setFormData({...formData, receiver_phone: e.target.value})}
                    required
                  />
                </div>
                <Input
                  label="Company / Business Name (Optional)"
                  value={formData.receiver_company}
                  onChange={(e) => setFormData({...formData, receiver_company: e.target.value})}
                />
                <Input
                  label="Address *"
                  value={formData.receiver_address}
                  onChange={(e) => setFormData({...formData, receiver_address: e.target.value})}
                  required
                />
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <Input
                    label="City *"
                    value={formData.receiver_city}
                    onChange={(e) => setFormData({...formData, receiver_city: e.target.value})}
                    required
                  />
                  <Input
                    label="State (Optional)"
                    value={formData.receiver_state}
                    onChange={(e) => setFormData({...formData, receiver_state: e.target.value})}
                  />
                  <Input
                    label="Pincode *"
                    value={formData.receiver_pincode}
                    onChange={(e) => setFormData({...formData, receiver_pincode: e.target.value})}
                    required
                  />
                </div>
                <Input
                  label="Notes / Instructions (Optional)"
                  value={formData.receiver_notes}
                  onChange={(e) => setFormData({...formData, receiver_notes: e.target.value})}
                />
              </div>
            </Card>

          </form>
        </div>

        {/* RIGHT COLUMN: Intelligence */}
        <div className="lg:col-span-7">
          <div className="sticky top-6">
            <IntelligencePanel 
              intelligence={intelligence} 
              isLoading={evaluating} 
              error={evalError}
              benchmark={benchmark}
              onApplyQuote={(amt) => setFormData((prev) => ({ ...prev, revenue: String(Math.round(amt)) }))}
            />
            
            <div className="mt-6 flex justify-end gap-4">
              <Button variant="outline" onClick={() => navigate('/dashboard/trips')}>Cancel</Button>
              <Button 
                type="submit" 
                form="trip-form"
                loading={loading}
                disabled={!hasValidOrigin || !hasValidDestination || !formData.vehicle_id || !formData.driver_id}
                variant={intelligence?.recommendation === 'AVOID' ? 'destructive' : 'brand'}
              >
                Dispatch Trip
              </Button>
            </div>
          </div>
        </div>

      </div>

      {/* AVOID Override Confirmation Modal */}
      <Modal
        open={avoidModalOpen}
        onClose={() => setAvoidModalOpen(false)}
        title="High-Risk / Loss Warning (AVOID)"
        description="Pre-Trip Intelligence advises against dispatching this trip with the current configuration."
        footer={
          <>
            <Button variant="outline" onClick={() => setAvoidModalOpen(false)} disabled={loading}>
              Review Configuration
            </Button>
            <Button variant="destructive" onClick={executeDispatch} loading={loading}>
              Override & Dispatch Anyway
            </Button>
          </>
        }
      >
        <div className="space-y-3 text-sm">
          <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-800 flex items-start gap-2.5">
            <ShieldAlert className="w-5 h-5 text-rose-600 shrink-0 mt-0.5" />
            <div>
              <p className="font-semibold">Detected Risk Factors:</p>
              <ul className="list-disc list-inside mt-1 space-y-1 text-xs">
                {(intelligence?.risk_factors || []).map((rf, i) => (
                  <li key={i}><strong>{rf.factor}:</strong> {rf.description}</li>
                ))}
              </ul>
            </div>
          </div>
          {intelligence?.expected_profit != null && (
            <p className="text-xs text-content-secondary">
              Projected profit: <strong>₹{intelligence.expected_profit.toLocaleString('en-IN')}</strong>
              {intelligence.minimum_recommended_freight != null && (
                <> (Min recommended freight: <strong>₹{Math.round(intelligence.minimum_recommended_freight).toLocaleString('en-IN')}</strong>)</>
              )}
            </p>
          )}
        </div>
      </Modal>
    </div>
  );
}

// Simple Badge fallback if missing
function Badge({ children, variant, className }) {
  return (
    <span className={cn(
      "px-2 py-0.5 text-xs font-semibold rounded-full",
      variant === 'brand' ? "bg-brand-100 text-brand-800" : "bg-gray-100 text-gray-800",
      className
    )}>
      {children}
    </span>
  );
}
