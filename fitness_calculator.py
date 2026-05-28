# fitness_calculator.py
from dataclasses import is_dataclass
from typing import Tuple, Dict, List, Optional
import logging
import pandas as pd
from models import Solution, OrderAssignment, Order, AGV, UAV

logger = logging.getLogger(__name__)

class FitnessCalculator:
    def __init__(self,
        penalty_rate: float,
        *,
        energy_costs_per_kwh: float = 0.20,
        agv_voltage: float = 48.0,   # Nennspannung AGV in V (Batterie in Ah)
        uav_voltage: float = 22.2,   # Nennspannung UAV in V (Batterie in Ah)
        ):
        self.penalty_rate = float(penalty_rate)
        self.energy_costs_per_kwh = float(energy_costs_per_kwh)
        self.agv_voltage = float(agv_voltage)
        self.uav_voltage = float(uav_voltage)
        # Batteriekapazität ist immer in Ah – Wh = Spannung [V] * Ah
        
        
    ### ------------------------------------------------------------ ###
    ### ---------------------ZIELFUNKTION--------------------------- ###
    ### ------------------------------------------------------------ ###    

    def calculate_fitness(self, solution: Solution) -> float:
        """Schlanke Fitnessberechnung ohne doppelte Penalty-Schritte.

        Penalties werden einmalig über `_compute_penalties` neu gesetzt.
        Energie stammt ausschließlich aus Tracking-Ereignissen (EnergyRecords).
        Mehrfaches Aufrufen akkumuliert nichts.
        """
        #Mögliche Komponenten:
        #  - Energie der einzelnen Transportkomponenten (Wh/kWh) aus Tracking
        #  - Energie-Kosten (Energie * Kosten pro kWh)
        #  - Penalties (Verspätungskosten)
        #  - Letzter Lieferzeitpunkt (Makespan) – optional, da Penalties bereits Verspätungen berücksichtigen
        
        agv_wh, uav_wh = self._energy_wh_from_tracking(solution)  # Tracking-basierte Energie (Wh)
        total_kwh = (agv_wh + uav_wh) / 1000.0
        energy_cost = total_kwh * self.energy_costs_per_kwh
        penalties = self._compute_penalties(solution)  # gleiche Penalty-Logik
        last_delivery_time = self.get_last_delivery_time(solution)
        
        # Zielfunktion 
        total =  penalties 

        solution.fitness = total
        
        # Tracking-only Komponenten bereitstellen
        solution.fitness_components = {
            "Penalty_rate_per_s": self.penalty_rate,
        }
        
        
        return total
    
    ### ------------------------------------------------------------ ###
    
    # ------------------------------------------------------------
    # Tracking-basierte Energieauswertung (EnergyRecords)
    # ------------------------------------------------------------
    def _energy_wh_from_tracking(self, solution: Solution) -> Tuple[float, float]:
        """Leitet AGV-/UAV-Verbrauch in Wh aus den EnergyRecords ab.

        Annahmen:
          - Verbrauchsrelevante Reason-Werte:
              AGV: "drive", "uav induction supply"
              UAV: "flight energy"
          - Andere Reason-Werte ("idle charging", "initial") sind reine Lade-/Init-Events → kein Verbrauch.
          - Battery-Differenz (start - end) > 0 bedeutet Entladung (Ah). Wh = Spannung * Ah.
        """
        agv_wh = 0.0
        uav_wh = 0.0
        # UAV Tracking
        for uav_id, records in (solution.UAV_energy_tracking or {}).items():
            for rec in records:
                if rec.reason.lower() == "flight energy":
                    delta_ah = max(0.0, rec.battery_level_start - rec.battery_level_end)
                    uav_wh += self.uav_voltage * delta_ah
        # AGV Tracking
        for agv_id, records in (solution.AGV_energy_tracking or {}).items():
            for rec in records:
                r = rec.reason.lower()
                if r in ("drive", "uav induction supply"):
                    delta_ah = max(0.0, rec.battery_level_start - rec.battery_level_end)
                    agv_wh += self.agv_voltage * delta_ah
        return agv_wh, uav_wh

    def tracking_energy_cost_breakdown(self, solution: Solution) -> Dict[str, float]:
        """Kostenaufschlüsselung auf Basis der EnergyRecords statt EnergyConsumption."""
        agv_wh, uav_wh = self._energy_wh_from_tracking(solution)
        agv_kwh = agv_wh / 1000.0
        uav_kwh = uav_wh / 1000.0
        return {
            "AGV_kWh": agv_kwh,
            "UAV_kWh": uav_kwh,
            "AGV_cost": agv_kwh * self.energy_costs_per_kwh,
            "UAV_cost": uav_kwh * self.energy_costs_per_kwh,
            "Total_cost": (agv_kwh + uav_kwh) * self.energy_costs_per_kwh,
        }


    ### ------------------------------------------------------------ ###
    # Vergleichsfunktion entfernt – Tracking-only
    
     ### ------------------------------------------------------------ ###
    
    


    # Legacy EnergyConsumption-Auswertung entfernt – nur Tracking wird verwendet

    def _compute_penalties(self, solution: Solution) -> float:
        """Setzt alle penalty_cost auf 0 und berechnet Verspätungslatenz neu.

        lateness = max(0, actual_delivery_time - time_window[1]) * penalty_rate
        Liefert die Summen der Strafkosten zurück.
        """
        if not solution.order_assignments:
            return 0.0
        total = 0.0
        for oid, oa in solution.order_assignments.items():
            try:
                if is_dataclass(oa) and isinstance(oa, OrderAssignment):
                    oa.penalty_cost = 0.0
                    order = oa.order
                    tw = order.time_window if order is not None else None
                    if not (isinstance(tw, (list, tuple)) and len(tw) >= 2):
                        continue
                    latest_end = float(tw[1])
                    actual = float(oa.actual_delivery_time if oa.actual_delivery_time is not None else float("nan"))
                    if actual != actual:  # NaN
                        continue
                    lateness = max(0.0, actual - latest_end)
                    cost = lateness * self.penalty_rate
                    oa.penalty_cost = cost
                    total += cost
                elif isinstance(oa, dict):  # Fallback falls noch Dict verwendet wird
                    oa["penalty_cost"] = 0.0
                    order = oa.get("order")
                    tw = order.time_window if order is not None else None
                    if isinstance(tw, (list, tuple)) and len(tw) >= 2:
                        latest_end = float(tw[1])
                        actual = float(oa.get("actual_delivery_time", float("nan")))
                        if actual == actual:
                            lateness = max(0.0, actual - latest_end)
                            cost = lateness * self.penalty_rate
                            oa["penalty_cost"] = cost
                            total += cost
            except Exception as e:
                logger.debug(f"Penalty compute failed for {oid}: {e}")
        return total

    # ------------------------------------------------------------
    # Hilfsfunktion: letzter Lieferzeitpunkt (Makespan)
    # ------------------------------------------------------------
    def get_last_delivery_time(self, solution: Solution):
        """Gibt den größten actual_delivery_time über alle OrderAssignments zurück.

        Liefert None wenn keine gültigen Zeiten vorhanden sind.
        """
        assigns = solution.order_assignments
        if not assigns:
            return None
        last_time = None
        for oa in assigns.values():
            # kompatibel mit dataclass und dict
            if isinstance(oa, OrderAssignment):
                t = oa.actual_delivery_time
            elif isinstance(oa, dict):
                t = oa.get("actual_delivery_time")
            else:
                t = None
            if t is None:
                continue
            try:
                val = float(t)
            except Exception:
                continue
            if last_time is None or val > last_time:
                last_time = val
        return last_time


# ============================================================================
# Performance-Indikatoren (ehemals performance_indicator.py)
# ============================================================================

def _determine_makespan(solution: Solution) -> float:
    """Bestimme den Makespan der Optimierung.

    Primär: größter `actual_delivery_time` aus den OrderAssignments.
    Fallback: größtes `EndTime` aus UAV-Sequenzen bzw. `DepartureTime` aus AGV-RoutePoints.
    """
    makespan = 0.0
    # 1) OrderAssignments
    for oa in (solution.order_assignments or {}).values():
        t = oa.actual_delivery_time
        if t is None:
            continue
        try:
            val = float(t)
        except Exception:
            continue
        if val > makespan:
            makespan = val
    # 2) UAV Sequenzen – Fallback
    if makespan <= 0.0:
        for seq in (solution.uav_sequences or {}).values():
            try:
                val = float(seq.EndTime)
            except Exception:
                continue
            if val > makespan:
                makespan = val
    # 3) AGV RoutePoints – zusätzlicher Fallback
    if makespan <= 0.0:
        for route in (solution.agv_routes or {}).values():
            for rp in route or []:
                try:
                    val = float(rp.DepartureTime)
                except Exception:
                    continue
                if val > makespan:
                    makespan = val
    return makespan


def _safe_float(value) -> Optional[float]:
    if value is None:
        return None
    try:
        casted = float(value)
    except Exception:
        return None
    if casted != casted:
        return None
    return casted


def _clamp_ratio(value: float) -> float:
    try:
        num = float(value)
    except Exception:
        return 0.0
    if num < 0.0:
        return 0.0
    if num > 1.0:
        return 1.0
    return num


def compute_uav_utilization(solution: Solution) -> Dict[str, float]:
    """Berechnet die zeitliche Auslastung je UAV auf Basis der Sequenzdauer."""
    makespan = _determine_makespan(solution)
    if makespan <= 0.0:
        return {}

    per_uav_time: Dict[str, float] = {}
    for seq in (solution.uav_sequences or {}).values():
        try:
            uav_id = seq.UAV_id
            st = float(seq.StartTime)
            en = float(seq.EndTime)
            duration = max(0.0, en - st)
            if uav_id:
                per_uav_time[uav_id] = per_uav_time.get(uav_id, 0.0) + duration
        except Exception:
            continue

    return {f"UAV:{uav_id}": (tot / makespan) for uav_id, tot in per_uav_time.items()}


def _merge_intervals(intervals: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Verschmelze überlappende Zeitintervalle.

    Erwartet eine Liste von (start, end) mit start <= end.
    Liefert eine Liste nicht-überlappender Intervalle.
    """
    if not intervals:
        return []
    intervals = sorted(intervals, key=lambda x: x[0])
    merged: List[Tuple[float, float]] = [intervals[0]]
    for s, e in intervals[1:]:
        ms, me = merged[-1]
        if s <= me:
            merged[-1] = (ms, max(me, e))
        else:
            merged.append((s, e))
    return merged


def _integrate_discrete_load(events: List[Tuple[float, float]]) -> float:
    """Integriert die belegte Last über die Zeit auf Basis von Last-Events."""
    if not events:
        return 0.0

    ordered = sorted(events, key=lambda item: (item[0], 0 if item[1] < 0 else 1))
    last_t = ordered[0][0]
    active_load = 0.0
    weighted_time = 0.0

    for t, delta in ordered:
        if t > last_t and active_load > 0.0:
            weighted_time += active_load * (t - last_t)
        active_load = max(0.0, active_load + delta)
        last_t = t

    return weighted_time


def compute_agv_utilization(solution: Solution) -> Dict[str, float]:
    """Berechnet die zeitliche Auslastung je AGV über Service- und Fahrtintervalle."""
    makespan = _determine_makespan(solution)
    if makespan <= 0.0:
        return {}

    result: Dict[str, float] = {}
    for agv_id, route in (solution.agv_routes or {}).items():
        if not route:
            result[f"AGV:{agv_id}"] = 0.0
            continue
        intervals: List[Tuple[float, float]] = []
        # Punkt-Service-Intervalle
        for rp in route:
            try:
                arr = float(rp.ArrivalTime)
                dep = float(rp.DepartureTime)
            except Exception:
                continue
            if dep > arr:
                intervals.append((arr, dep))
        # Fahrten zwischen Punkten
        for i in range(len(route) - 1):
            prev = route[i]
            nxt = route[i + 1]
            try:
                dep_prev = float(prev.DepartureTime)
                arr_next = float(nxt.ArrivalTime)
            except Exception:
                continue
            if arr_next > dep_prev:
                intervals.append((dep_prev, arr_next))

        merged = _merge_intervals(intervals)
        busy = sum(max(0.0, e - s) for s, e in merged)
        result[f"AGV:{agv_id}"] = (busy / makespan)

    return result


def compute_agv_capacity_utilization(solution: Solution, agvs: Dict[str, AGV]) -> Dict[str, float]:
    """Berechnet die kapazitive Auslastung je AGV über echte Belegungszeiten."""
    makespan = _determine_makespan(solution)
    if makespan <= 0.0:
        return {}

    events_by_agv: Dict[str, List[Tuple[float, float]]] = {agv_id: [] for agv_id in agvs.keys()}

    for oa in (solution.order_assignments or {}).values():
        agv_id = getattr(oa, "agv_id", None)
        if agv_id not in events_by_agv:
            continue

        pickup_time = _safe_float(getattr(oa, "actual_pickup_time", None))
        delivery_time = _safe_float(getattr(oa, "actual_delivery_time", None))
        if pickup_time is None or delivery_time is None:
            continue
        if delivery_time <= pickup_time:
            continue

        # Standardannahme bei fehlender Feingranularität:
        # Ein Auftrag belegt einen AGV-Transportplatz ab abgeschlossenem Pickup
        # bis abgeschlossenem Delivery.
        events_by_agv[agv_id].append((pickup_time, +1.0))
        events_by_agv[agv_id].append((delivery_time, -1.0))

    result: Dict[str, float] = {}
    for agv_id, agv in agvs.items():
        capacity = _safe_float(getattr(agv, "capacity", None))
        if capacity is None or capacity <= 0.0:
            result[f"AGV:{agv_id}"] = 0.0
            continue

        occupied_slot_time = _integrate_discrete_load(events_by_agv.get(agv_id, []))
        ratio = occupied_slot_time / (makespan * capacity)
        result[f"AGV:{agv_id}"] = _clamp_ratio(ratio)

    return result


def _safe_travel_time(
    distance_matrix: pd.DataFrame,
    from_id: str,
    to_id: str,
    speed: Optional[float],
) -> Optional[float]:
    speed_val = _safe_float(speed)
    if speed_val is None or speed_val <= 0.0:
        return None
    try:
        distance = float(distance_matrix.at[from_id, to_id])
    except Exception:
        return None
    if distance < 0.0:
        return None
    return distance / speed_val


def _uav_loaded_interval_from_sequence(
    seq,
    uav: UAV,
    distance_matrix: pd.DataFrame,
) -> Optional[Tuple[float, float]]:
    # Primärquelle: Timing schreibt explizite Loaded-Fenster auf die Sequenz.
    loaded_start_stored = _safe_float(getattr(seq, "loaded_start_time", None))
    loaded_end_stored = _safe_float(getattr(seq, "loaded_end_time", None))
    if loaded_start_stored is not None and loaded_end_stored is not None and loaded_end_stored > loaded_start_stored:
        return loaded_start_stored, loaded_end_stored

    # Fallback für ältere Lösungen ohne gespeicherte Lastfenster.
    start_time = _safe_float(getattr(seq, "StartTime", None))
    end_time = _safe_float(getattr(seq, "EndTime", None))
    if start_time is None or end_time is None or end_time <= start_time:
        return None

    role = str(getattr(seq, "Role", "")).strip().lower()
    anchor = getattr(seq, "anchor", None)
    station = getattr(seq, "station", None)
    if not anchor or not station:
        return None

    loading_time = max(0.0, _safe_float(getattr(uav, "loading_time", 0.0)) or 0.0)
    unloading_time = max(0.0, _safe_float(getattr(uav, "unloading_time", 0.0)) or 0.0)

    loaded_start = None
    loaded_end = None

    if role == "pickup":
        outbound_unloaded = _safe_travel_time(
            distance_matrix, anchor, station, getattr(uav, "speed_unloaded", None)
        )
        inbound_loaded = _safe_travel_time(
            distance_matrix, station, anchor, getattr(uav, "speed_loaded", None)
        )
        if outbound_unloaded is None or inbound_loaded is None:
            return None

        # Für Pickup-Sequenzen ist die Last nach dem Erreichen der Station auf dem UAV
        # und bleibt dort bis zum abgeschlossenen Unloading am Anchor.
        loaded_start = start_time + outbound_unloaded
        loaded_end = loaded_start + loading_time + inbound_loaded + unloading_time

    elif role == "delivery":
        outbound_loaded = _safe_travel_time(
            distance_matrix, anchor, station, getattr(uav, "speed_loaded", None)
        )
        if outbound_loaded is None:
            return None

        # Für Delivery-Sequenzen startet die Lastphase zu Sequenzbeginn am Anchor
        # und endet nach dem abgeschlossenen Unloading an der Zielstation.
        loaded_start = start_time
        loaded_end = loaded_start + loading_time + outbound_loaded + unloading_time
    else:
        return None

    loaded_start = max(start_time, loaded_start)
    loaded_end = min(end_time, loaded_end)
    if loaded_end <= loaded_start:
        return None
    return loaded_start, loaded_end


def compute_uav_capacity_utilization(
    solution: Solution,
    uavs: Dict[str, UAV],
    distance_matrix: pd.DataFrame,
) -> Dict[str, float]:
    """Berechnet die kapazitive Auslastung je UAV über beladene Zeitfenster."""
    makespan = _determine_makespan(solution)
    if makespan <= 0.0:
        return {}

    per_uav_loaded_time: Dict[str, float] = {}
    for seq in (solution.uav_sequences or {}).values():
        uav_id = getattr(seq, "UAV_id", None)
        if not uav_id:
            continue
        uav = uavs.get(uav_id)
        if uav is None:
            continue

        loaded_interval = _uav_loaded_interval_from_sequence(seq, uav, distance_matrix)
        if loaded_interval is None:
            continue

        loaded_start, loaded_end = loaded_interval
        loaded_duration = max(0.0, loaded_end - loaded_start)
        if loaded_duration <= 0.0:
            continue
        per_uav_loaded_time[uav_id] = per_uav_loaded_time.get(uav_id, 0.0) + loaded_duration

    return {
        f"UAV:{uav_id}": _clamp_ratio(loaded_time / makespan)
        for uav_id, loaded_time in per_uav_loaded_time.items()
    }


def build_subsystem_utilization(
    temporal_uav: Dict[str, float],
    temporal_agv: Dict[str, float],
    capacity_uav: Dict[str, float],
    capacity_agv: Dict[str, float],
) -> Dict[str, Dict[str, float]]:
    """Führt zeitliche und kapazitive Kennzahlen in eine gemeinsame Struktur zusammen."""
    result: Dict[str, Dict[str, float]] = {}
    keys = set((temporal_uav or {}).keys())
    keys.update((temporal_agv or {}).keys())
    keys.update((capacity_uav or {}).keys())
    keys.update((capacity_agv or {}).keys())

    for key in keys:
        temporal_value = None
        if key in (temporal_uav or {}):
            temporal_value = temporal_uav[key]
        elif key in (temporal_agv or {}):
            temporal_value = temporal_agv[key]

        capacity_value = None
        if key in (capacity_uav or {}):
            capacity_value = capacity_uav[key]
        elif key in (capacity_agv or {}):
            capacity_value = capacity_agv[key]

        result[key] = {
            "temporal": _clamp_ratio(_safe_float(temporal_value) or 0.0),
            "capacity": _clamp_ratio(_safe_float(capacity_value) or 0.0),
        }

    return result


def compute_capacity_utilization_summary(
    solution: Solution,
    agvs: Dict[str, AGV],
    uavs: Dict[str, UAV],
    distance_matrix: pd.DataFrame,
) -> Dict[str, Dict]:
    """Liefert eine strukturierte Gesamtsicht der kapazitiven Auslastung."""
    agv_capacity = compute_agv_capacity_utilization(solution, agvs)
    uav_capacity = compute_uav_capacity_utilization(solution, uavs, distance_matrix)

    def _aggregate(values: Dict[str, float]) -> float:
        if not values:
            return 0.0
        ratios = [float(v) for v in values.values()]
        if not ratios:
            return 0.0
        return float(sum(ratios) / len(ratios))

    return {
        "agv": agv_capacity,
        "uav": uav_capacity,
        "aggregated": {
            "agv": _aggregate(agv_capacity),
            "uav": _aggregate(uav_capacity),
        },
    }



