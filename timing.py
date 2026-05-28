### LÃ¶sung vom 26.08. - komplett Ã¼berarbeitet ###
### Globales Event-basiertes Timing (nicht mehr AGV-sequentiell) ###

import heapq
import logging
import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import pandas as pd
from models import Solution, Order, AGV, UAV, AnchorPoint, AGV_RoutePoint, AGV_Sequence, UAV_Sequence, OrderAssignment, EnergyRecord





# -----------------
# Utils
# -----------------
def _norm_role(role: Optional[str]) -> str:
    return (role or "").strip().lower()

def calculate_travel_distance(distance_matrix: pd.DataFrame, from_id: str, to_id: str) -> float:
    try:
        return float(distance_matrix.at[from_id, to_id])
    except KeyError as e:
        raise ValueError(f"Distance between {from_id} and {to_id} not found!") from e

def calculate_travel_time(distance_matrix: pd.DataFrame, from_id: str, to_id: str, speed: float) -> float:
    if speed <= 0:
        return float("inf")
    return calculate_travel_distance(distance_matrix, from_id, to_id) / float(speed)

def update_order_status_and_location(entry: dict, *, status: Optional[str] = None, location: Optional[str] = None) -> None:
    # Support both dict and dataclass (OrderAssignment etc.)
    if hasattr(entry, "order"):
        order = entry.order
    elif isinstance(entry, dict):
        order = entry.get("order")
    else:
        return
    if order is None:
        return
    if status is not None:
        setattr(order, "status", status)
    if location is not None:
        setattr(order, "location", location)
        



# -----------------
# Energie / Akkustand
# -----------------
def _log_energy_event(solution: Solution,
                      tracker: str,
                      vehicle_id: str,
                      start_time: float,
                      end_time: float,
                      battery_before: float,
                      battery_after: float,
                      reason: str,
                      point: Optional[AGV_RoutePoint] = None,
                      order: Optional[Order] = None) -> None:
    """Generic helper to append an EnergyRecord to the selected tracking dict."""
    if tracker == 'UAV':
        if vehicle_id not in solution.UAV_energy_tracking:
            solution.UAV_energy_tracking[vehicle_id] = []
        lst = solution.UAV_energy_tracking[vehicle_id]
    else:
        if vehicle_id not in solution.AGV_energy_tracking:
            solution.AGV_energy_tracking[vehicle_id] = []
        lst = solution.AGV_energy_tracking[vehicle_id]
    rec = EnergyRecord(
        start_time=start_time,
        battery_level_start=battery_before,
        end_time=end_time,
        battery_level_end=battery_after,
        point=point,
        order=order,
        reason=reason,
    )
    lst.append(rec)

def log_uav_energy_event(solution: Solution, uav_id: str, start_time: float, end_time: float,
                         battery_before: float, battery_after: float, reason: str,
                         point: Optional[AGV_RoutePoint] = None, order: Optional[Order] = None):
    _log_energy_event(solution, 'UAV', uav_id, start_time, end_time, battery_before, battery_after, reason, point, order)

def log_agv_energy_event(solution: Solution, agv_id: str, start_time: float, end_time: float,
                         battery_before: float, battery_after: float, reason: str,
                         point: Optional[AGV_RoutePoint] = None, order: Optional[Order] = None):
    _log_energy_event(solution, 'AGV', agv_id, start_time, end_time, battery_before, battery_after, reason, point, order)

def consume_agv_drive_energy(agv: AGV, drive_time: float) -> float:
    return drive_time * agv.consumption_rate_driving

def consume_uav_flight_energy(uav: UAV, time_unloaded: float = 0.0,
                              time_loaded: float = 0.0) -> float:
    return time_unloaded * uav.consumption_rate_unloaded + time_loaded * uav.consumption_rate_loaded

# -----------------
# Station-Handling (AGV)
# -----------------
def handle_agv_station_operations(
    current_time: float,
    point: AGV_RoutePoint,
    solution: Solution,
    agvs: Dict[str, AGV],
    *,
    debug: bool = False
) -> float:
    
    global _OA_INDEX
    
    
    # Sequenz-IDs am Punkt
    agv_seq_ids = point.AGV_Sequence_ids if hasattr(point, 'AGV_Sequence_ids') else []

    # Lokale Zeit (Start = Arrival/aktuelles current_time)
    start_reference = current_time

    for sid in agv_seq_ids:
        seq = solution.agv_sequences.get(sid)
        if not seq:
            continue
        agv_id = getattr(seq, "AGV_id", None)
        agv = agvs.get(agv_id)
        if not agv:
            continue

        # Order / OA bestimmen
        ao = getattr(seq, 'assign_order', None)
        if hasattr(ao, 'order'):
            order = ao.order
        elif isinstance(ao, dict):
            order = ao.get('order')
        else:
            order = None
        oa = _OA_INDEX.get(getattr(order, 'id', None)) if order else None

    # AGV-Sequenzen nutzen Rollen 'pickup'/'delivery' (nicht die UAV-Bezeichnungen)
    
        # Rolle normalisieren (lowercase) damit Vergleiche funktionieren
        role = getattr(seq, 'Role', '').lower()
        loading_time = getattr(agv, 'loading_time', 0.0)
        unloading_time = getattr(agv, 'unloading_time', 0.0)

        # **NEUE LOGIK: Intelligentes Zeitfenster-Handling fÃ¼r Pickup**
        # Warte nur, wenn AGV VOR dem earliest_start ankommt
        if role == "pickup":
            # Hole earliest_start aus Order-Zeitfenster
            earliest_start = 0.0
            if order and hasattr(order, 'time_window') and order.time_window:
                try:
                    earliest_start = float(order.time_window[0])
                except (TypeError, IndexError, ValueError):
                    earliest_start = 0.0
            
            # Warte nur, wenn wir zu frÃ¼h sind
            if current_time < earliest_start:
                if debug:
                    logging.debug(f"[AGV {agv_id}] Arrived early at {point.Point} for {getattr(order,'id','?')}: waiting {earliest_start - current_time:.2f}s (arrival={current_time:.2f}, earliest_start={earliest_start:.2f})")
                current_time = earliest_start
            
            # Start erfolgt jetzt (entweder sofort oder nach Warten)
            seq.StartTime = current_time
            # Bearbeitungsende
            seq.EndTime = current_time + loading_time
            # Status & Zeitstempel
            if order is not None:
                update_order_status_and_location(ao, status="in_bearbeitung", location=f"on AGV {agv_id}")
            # AGV setzt Pickup-Zeit NUR, wenn Quelle nicht UAV-only ist
            try:
                is_uav_only_source = bool(getattr(getattr(order, 'source', None), 'uav_only', False))
            except Exception:
                is_uav_only_source = False
            if oa and not is_uav_only_source:
                
                # Begin der Ladephase als Pickup-Zeit #
                oa.actual_pickup_time = seq.StartTime  
                if debug:
                    logging.debug(f"[AGV {agv_id}] OA {getattr(order,'id',None)} pickup stamped at {oa.actual_pickup_time:.3f} (point={point.Point})")
                try:
                    if oa.actual_delivery_time and oa.actual_pickup_time and oa.actual_delivery_time < oa.actual_pickup_time:
                        logging.warning(f"[AGV {agv_id}] Delivery-before-Pickup detected for OA {getattr(order,'id',None)}: delivery={oa.actual_delivery_time:.3f} < pickup={oa.actual_pickup_time:.3f} at point {point.Point}")
                except Exception:
                    pass
                
            # Zeit fÃ¼r nachfolgende Sequenzen fortschreiben
            current_time = seq.EndTime
            
        elif role == "delivery":
            # Delivery: Keine Wartezeit-Logik (AGV ist bereits am Punkt angekommen)
            seq.StartTime = current_time
            seq.EndTime = current_time + unloading_time
            if order is not None:
                update_order_status_and_location(ao, status="abgeschlossen", location=f"at {order.sink_id}")
            # AGV setzt Delivery-Zeit NUR, wenn Ziel nicht UAV-only ist
            try:
                is_uav_only_sink = bool(getattr(getattr(order, 'sink', None), 'uav_only', False))
            except Exception:
                is_uav_only_sink = False
            if oa and not is_uav_only_sink:
                
                # Begin der Ladephase als Delivery-Zeit #
                oa.actual_delivery_time = seq.EndTime
                if debug:
                    logging.debug(f"[AGV {agv_id}] OA {getattr(order,'id',None)} delivery stamped at {oa.actual_delivery_time:.3f} (point={point.Point})")
                try:
                    # Pickup missing (NaN) or later than delivery
                    pu = getattr(oa, 'actual_pickup_time', float('nan'))
                    if pu != pu:
                        logging.warning(f"[AGV {agv_id}] Delivery stamped before pickup exists for OA {getattr(order,'id',None)} at point {point.Point}")
                    elif oa.actual_delivery_time and pu and oa.actual_delivery_time < pu:
                        logging.warning(f"[AGV {agv_id}] Delivery-before-Pickup detected for OA {getattr(order,'id',None)}: delivery={oa.actual_delivery_time:.3f} < pickup={pu:.3f} at point {point.Point}")
                except Exception:
                    pass
            current_time = seq.EndTime
            
        else:
            # Nicht-Pickup/Delivery: einfach sofort verarbeiten (0 Dauer)
            seq.StartTime = current_time
            seq.EndTime = current_time
            print("Hier ist quatsch passiert")

    # Dauer am Punkt = current_time - start_reference
    return max(0.0, current_time - start_reference)

# =============================================================================
# GLOBALES RESSOURCEN-TRACKING
# =============================================================================

class GlobalResourceTracker:
    """
    Zentrale Verwaltung aller Fly-Level- und AGV-Slot-Ressourcen Ã¼ber alle AGVs.
    Ersetzt die alten lazy-initialisierten Dicts auf dem Solution-Objekt.
    
    Kernmethode find_earliest_free_time() behebt den min(w_end)-Bug:
    Sie sucht echte LÃ¼cken in der Belegungsliste statt das frÃ¼heste Fenster-Ende.
    """

    def __init__(self, anchor_points: Dict) -> None:
        # Fly-Level-Windows: {anchor_id: [[windows_level_0], [windows_level_1], ...]}
        self.fly_level_windows: Dict[str, List[List[Tuple[float, float]]]] = {}
        # AGV-Slot-Windows: {anchor_id: [[windows_slot_0], [windows_slot_1], ...]}
        self.agv_slot_windows: Dict[str, List[List[Tuple[float, float]]]] = {}
        # UAV-Belegungsregister: {uav_id: [(start, end), ...]}
        self.uav_busy_windows: Dict[str, List[Tuple[float, float]]] = {}
        self.max_fly_levels: Dict[str, int] = {}
        self.max_agv_slots: Dict[str, int] = {}

        for aid, ap in (anchor_points or {}).items():
            anchor_id = str(aid)
            max_levels = max(1, int(getattr(ap, 'max_fly_levels', 1)))
            max_slots  = max(1, int(getattr(ap, 'agv_slots', 1)))
            self.fly_level_windows[anchor_id] = [[] for _ in range(max_levels)]
            self.agv_slot_windows[anchor_id]  = [[] for _ in range(max_slots)]
            self.max_fly_levels[anchor_id] = max_levels
            self.max_agv_slots[anchor_id]  = max_slots

    # ------------------------------------------------------------------
    def find_earliest_free_time(
        self,
        windows: List[Tuple[float, float]],
        after_time: float,
        duration: float
    ) -> float:
        """
        FrÃ¼hester Zeitpunkt >= after_time, zu dem ein Fenster der LÃ¤nge 'duration' frei ist.
        Behebt den alten Bug (min(w_end) findet nicht zwingend den ersten FREIEN Slot).
        """
        candidate = after_time
        for (w_start, w_end) in sorted(windows, key=lambda w: w[0]):
            if candidate + duration <= w_start:
                # LÃ¼cke vor diesem Fenster ist groÃŸ genug
                return candidate
            if candidate < w_end:
                # Candidate liegt innerhalb oder direkt vor dem Fenster â†’ dahinter schieben
                candidate = w_end
        return candidate

    # ------------------------------------------------------------------
    def allocate_agv_slot(
        self,
        anchor_id: str,
        desired_arrival: float,
        desired_departure: float
    ) -> Tuple[int, float, float]:
        """
        Weist den frÃ¼hestmÃ¶glichen AGV-Slot zu.
        Gibt (slot_idx, actual_arrival, actual_departure) zurÃ¼ck.
        actual_arrival >= desired_arrival (Time-Shift wenn Slot belegt).
        """
        slots = self.agv_slot_windows.get(anchor_id, [[]])
        duration = max(0.0, desired_departure - desired_arrival)

        # Phase 1: Direktzuweisung ohne Verschiebung
        for slot_idx, windows in enumerate(slots):
            if all((desired_arrival >= w_end) or (desired_departure <= w_start)
                   for (w_start, w_end) in windows):
                windows.append((desired_arrival, desired_departure))
                return (slot_idx, desired_arrival, desired_departure)

        # Phase 2: Time-Shifting â€“ frÃ¼hester freier Slot Ã¼ber alle Slots
        best_slot_idx = 0
        best_start = float('inf')
        for slot_idx, windows in enumerate(slots):
            free_time = self.find_earliest_free_time(windows, desired_arrival, duration)
            if free_time < best_start:
                best_start = free_time
                best_slot_idx = slot_idx

        actual_arrival   = best_start
        actual_departure = actual_arrival + duration
        slots[best_slot_idx].append((actual_arrival, actual_departure))
        return (best_slot_idx, actual_arrival, actual_departure)

    # ------------------------------------------------------------------
    def allocate_fly_level(
        self,
        anchor_id: str,
        uav_id: str,
        desired_start: float,
        desired_end: float
    ) -> Tuple[int, float, float]:
        """
        Weist das frühestmögliche Fly-Level zu.
        Berücksichtigt zusätzlich das UAV-Belegungsregister, damit ein UAV
        nicht zwei Sequenzen gleichzeitig zugewiesen bekommt.
        Gibt (level_idx, actual_start, actual_end) zurück.
        """
        duration = max(0.0, desired_end - desired_start)

        # SCHRITT 1: Früheste Zeit ab der das UAV selbst verfügbar ist
        uav_windows = self.uav_busy_windows.get(uav_id, [])
        uav_free_from = self.find_earliest_free_time(uav_windows, desired_start, duration)
        effective_start = uav_free_from
        effective_end   = effective_start + duration

        levels = self.fly_level_windows.get(anchor_id, [[]])

        # Phase 1: Direktzuweisung ab effective_start
        for lvl_idx, windows in enumerate(levels):
            if all((effective_start >= w_end) or (effective_end <= w_start)
                   for (w_start, w_end) in windows):
                windows.append((effective_start, effective_end))
                self.uav_busy_windows.setdefault(uav_id, []).append((effective_start, effective_end))
                return (lvl_idx, effective_start, effective_end)

        # Phase 2: Time-Shifting – frühestes freies Level ab effective_start
        best_lvl_idx = 0
        best_start   = float('inf')
        for lvl_idx, windows in enumerate(levels):
            free_time = self.find_earliest_free_time(windows, effective_start, duration)
            if free_time < best_start:
                best_start   = free_time
                best_lvl_idx = lvl_idx

        actual_start = best_start
        actual_end   = actual_start + duration
        levels[best_lvl_idx].append((actual_start, actual_end))
        self.uav_busy_windows.setdefault(uav_id, []).append((actual_start, actual_end))
        return (best_lvl_idx, actual_start, actual_end)

    # ------------------------------------------------------------------
    def update_slot_departure(
        self,
        anchor_id: str,
        slot_idx: int,
        old_arrival: float,
        old_departure: float,
        new_departure: float
    ) -> None:
        """
        Aktualisiert die Departure-Zeit eines bereits zugewiesenen Slots
        (falls UAV-Operationen den Aufenthalt verlÃ¤ngern).
        """
        slots = self.agv_slot_windows.get(anchor_id, [])
        if slot_idx >= len(slots):
            return
        windows = slots[slot_idx]
        for i, (ws, we) in enumerate(windows):
            if abs(ws - old_arrival) < 1e-9 and abs(we - old_departure) < 1e-9:
                windows[i] = (old_arrival, new_departure)
                return
        # Fallback â€“ sollte nicht vorkommen
        windows.append((old_arrival, new_departure))


# =============================================================================
# HILFSFUNKTIONEN FÃœR DAS NEUE TIMING
# =============================================================================

def _estimate_anchor_duration(
    point: AGV_RoutePoint,
    solution: Solution,
    uavs: Dict[str, UAV],
    distance_matrix: pd.DataFrame
) -> float:
    """
    SchÃ¤tzt Gesamtaufenthaltsdauer am Anchor (fÃ¼r Slot-GrÃ¶ÃŸen-Anforderung).
    Nur Fahrzeiten + Lade-/Entladezeiten, KEINE Ressourcenzuweisung.
    Parallele UAVs werden berÃ¼cksichtigt (Maximum, nicht Summe).
    """
    # Summe pro UAV (serielle Abarbeitung innerhalb eines UAVs),
    # dann Maximum über alle UAVs (parallele Ausführung verschiedener UAVs).
    uav_durations: Dict[str, float] = {}
    for sid in (getattr(point, 'UAV_Sequence_ids', []) or []):
        seq = (solution.uav_sequences or {}).get(sid)
        if not seq or str(seq.anchor) != str(point.Point):
            continue
        uav = uavs.get(seq.UAV_id)
        if not uav:
            continue
        role = _norm_role(getattr(seq, 'Role', ''))
        anchor, station = seq.anchor, seq.station
        v_l, v_u = uav.speed_loaded, uav.speed_unloaded
        load, unload = uav.loading_time, uav.unloading_time
        if role == 'pickup':
            dur = (calculate_travel_time(distance_matrix, anchor, station, v_u)
                   + load
                   + calculate_travel_time(distance_matrix, station, anchor, v_l)
                   + unload)
        elif role == 'delivery':
            dur = (load
                   + calculate_travel_time(distance_matrix, anchor, station, v_l)
                   + unload
                   + calculate_travel_time(distance_matrix, station, anchor, v_u))
        else:
            dur = 0.0
        uav_durations[seq.UAV_id] = uav_durations.get(seq.UAV_id, 0.0) + dur
    return max(uav_durations.values(), default=0.0)


def _group_uav_sequences_at_anchor(
    point: AGV_RoutePoint,
    solution: Solution
) -> Dict[str, List]:
    """Gruppiert UAV-Sequenzen am Anchor nach UAV-ID (nur Sequenzen dieses Anchors)."""
    needed_uavs: Dict[str, list] = {}
    for sid in (getattr(point, 'UAV_Sequence_ids', []) or []):
        seq = (solution.uav_sequences or {}).get(sid)
        if not seq or str(seq.anchor) != str(point.Point):
            continue
        needed_uavs.setdefault(seq.UAV_id, []).append(seq)
    return needed_uavs


def _sort_uav_sequences(seqlist: list, anchor_arrival: float) -> list:
    """
    Sortiert UAV-Sequenzen unter Beachtung der Pickup-vor-Delivery-Abhängigkeit.

    Regeln:
    1. Pickup MUSS immer vor der zugehörigen Delivery desselben Orders kommen.
       (Auch wenn beide am selben Anchor liegen.)
    2. "Freie" Deliveries (Pickup war an anderem Anchor) kommen zuerst (nach Deadline).
    3. Dann Pickups (nach earliest_start), jeweils gefolgt von der zugehörigen
       Delivery desselben Orders (falls vorhanden am selben Anchor).
    4. Sonstige Sequenzen am Ende.
    """
    def _order_id(seq):
        try:
            return getattr(getattr(getattr(seq, 'assign_order', None), 'order', None), 'id', None)
        except Exception:
            return None

    def _deadline(seq):
        try:
            tw = getattr(getattr(getattr(seq, 'assign_order', None), 'order', None), 'time_window', None)
            if tw and len(tw) > 1: return float(tw[1])
        except Exception: pass
        return float(getattr(seq, 'StartTime', 1e9))

    def _earliest(seq):
        try:
            tw = getattr(getattr(getattr(seq, 'assign_order', None), 'order', None), 'time_window', None)
            if tw and len(tw) > 0: return float(tw[0])
        except Exception: pass
        return float(getattr(seq, 'StartTime', anchor_arrival))

    # Klassifiziere Sequenzen
    deliveries_by_oid: Dict[str, object] = {}   # order_id → delivery-Sequenz
    pickups_by_oid: Dict[str, object] = {}      # order_id → pickup-Sequenz
    others = []

    for s in seqlist:
        r = _norm_role(getattr(s, 'Role', ''))
        oid = _order_id(s)
        if r == 'delivery' and oid:
            deliveries_by_oid[oid] = s
        elif r == 'pickup' and oid:
            pickups_by_oid[oid] = s
        else:
            others.append(s)

    # "Gepaarte" Orders: Pickup UND Delivery am selben Anchor
    paired_oids = set(pickups_by_oid.keys()) & set(deliveries_by_oid.keys())

    # "Freie" Deliveries: Pickup war an anderem Anchor (nur Delivery hier)
    free_delivery_oids = set(deliveries_by_oid.keys()) - paired_oids
    # "Freie" Pickups: Delivery ist an anderem Anchor (nur Pickup hier)
    free_pickup_oids = set(pickups_by_oid.keys()) - paired_oids

    # Sortierung: freie Deliveries (nach Deadline)
    free_deliveries = sorted(
        [deliveries_by_oid[oid] for oid in free_delivery_oids],
        key=_deadline
    )

    # Gepaarte Orders: nach earliest_start sortieren, Pickup vor Delivery
    paired_sorted = sorted(paired_oids, key=lambda oid: _earliest(pickups_by_oid[oid]))
    paired_seqs = []
    for oid in paired_sorted:
        paired_seqs.append(pickups_by_oid[oid])     # Pickup zuerst
        paired_seqs.append(deliveries_by_oid[oid])   # Delivery direkt danach

    # Freie Pickups (nach earliest_start)
    free_pickups = sorted(
        [pickups_by_oid[oid] for oid in free_pickup_oids],
        key=_earliest
    )

    # Reihenfolge: freie Deliveries → gepaarte (P+D) → freie Pickups → sonstige
    return free_deliveries + paired_seqs + free_pickups + others


def _compute_flight_duration(
    seq, uav: UAV, distance_matrix: pd.DataFrame
) -> Tuple[float, float, float]:
    """
    Berechnet Flugdauer einer UAV-Sequenz.
    RÃ¼ckgabe: (total_duration, time_unloaded, time_loaded)
    """
    role = _norm_role(getattr(seq, 'Role', ''))
    anchor, station = seq.anchor, seq.station
    load, unload = uav.loading_time, uav.unloading_time
    v_l, v_u  = uav.speed_loaded, uav.speed_unloaded
    t_unl = t_ld = 0.0

    if role == 'pickup':
        leg1   = calculate_travel_time(distance_matrix, anchor, station, v_u)
        leg2   = calculate_travel_time(distance_matrix, station, anchor, v_l)
        t_unl += leg1
        t_ld  += load + leg2 + unload
    elif role == 'delivery':
        leg1   = calculate_travel_time(distance_matrix, anchor, station, v_l)
        leg2   = calculate_travel_time(distance_matrix, station, anchor, v_u)
        t_ld  += load + leg1 + unload
        t_unl += leg2

    return (t_unl + t_ld, t_unl, t_ld)


def _set_uav_load_state_windows(seq, role: str, unloaded_duration: float, loaded_duration: float) -> None:
    """Setzt beladene und unbeladene Zeitfenster auf finaler Sequenzbasis.

    Die Felder werden immer mit den finalen Start/End-Zeiten der Sequenz gesetzt,
    also nach eventuellen Time-Shifts durch Slot-/Level-Zuweisungen.
    """
    seq.loaded_start_time = None
    seq.loaded_end_time = None
    seq.unloaded_start_time = None
    seq.unloaded_end_time = None
    seq.loaded_duration = 0.0
    seq.unloaded_duration = 0.0

    try:
        start = float(getattr(seq, 'StartTime', 0.0))
        end = float(getattr(seq, 'EndTime', 0.0))
    except Exception:
        return

    if end <= start:
        return

    total = end - start
    unl = max(0.0, float(unloaded_duration))
    ld = max(0.0, float(loaded_duration))
    if unl + ld <= 0.0:
        return

    # Skaliere bei numerischer Drift auf die tatsächliche Sequenzdauer.
    scale = total / (unl + ld)
    unl *= scale
    ld *= scale

    role_norm = _norm_role(role)
    if role_norm == 'pickup':
        # Pickup: erst unbeladen zum Auftrag, danach beladene Transportphase.
        unloaded_start = start
        unloaded_end = min(end, unloaded_start + unl)
        loaded_start = unloaded_end
        loaded_end = min(end, loaded_start + ld)
    elif role_norm == 'delivery':
        # Delivery: beladene Transportphase zuerst, Rückweg unbeladen.
        loaded_start = start
        loaded_end = min(end, loaded_start + ld)
        unloaded_start = loaded_end
        unloaded_end = min(end, unloaded_start + unl)
    else:
        return

    if loaded_end > loaded_start:
        seq.loaded_start_time = loaded_start
        seq.loaded_end_time = loaded_end
        seq.loaded_duration = loaded_end - loaded_start
    if unloaded_end > unloaded_start:
        seq.unloaded_start_time = unloaded_start
        seq.unloaded_end_time = unloaded_end
        seq.unloaded_duration = unloaded_end - unloaded_start


def _stamp_order_times(
    seq, oa, order, role: str, agv_id: str, uav_id: str, debug: bool
) -> None:
    """Setzt actual_pickup_time / actual_delivery_time auf dem OA."""
    if not oa:
        return
    if role == 'pickup':
        try:
            is_uav_only = bool(getattr(getattr(order, 'source', None), 'uav_only', False))
        except Exception:
            is_uav_only = False
        if is_uav_only:
            oa.actual_pickup_time = seq.StartTime
            if debug:
                logging.debug(f"[UAV {uav_id}] OA {getattr(order,'id',None)} pickup stamped "
                              f"at {oa.actual_pickup_time:.3f}")
    elif role == 'delivery':
        try:
            is_uav_only = bool(getattr(getattr(order, 'sink', None), 'uav_only', False))
        except Exception:
            is_uav_only = False
        if is_uav_only:
            oa.actual_delivery_time = seq.EndTime
            if debug:
                logging.debug(f"[UAV {uav_id}] OA {getattr(order,'id',None)} delivery stamped "
                              f"at {oa.actual_delivery_time:.3f}")


def _log_uav_idle_charge(
    solution: Solution, uav: UAV, uav_id: str, agv: AGV, seq_start: float, point
) -> float:
    """
    Loggt Idle-Charging seit letztem UAV-Energy-Event bis seq_start.
    Gibt battery_level nach dem Laden zurÃ¼ck.
    """
    last_ops  = solution.UAV_energy_tracking.get(uav_id, [])
    last_end  = last_ops[-1].end_time            if last_ops else seq_start
    prev_lvl  = last_ops[-1].battery_level_end   if last_ops else uav.battery_level
    idle_time = max(0.0, seq_start - last_end)

    if idle_time > 0.0:
        charged   = min(uav.battery_capacity, prev_lvl + idle_time * uav.charging_rate)
        log_uav_energy_event(solution, uav_id, last_end, seq_start,
                             prev_lvl, charged, 'idle charging', point, None)
        agv_ops  = solution.AGV_energy_tracking.get(agv.id, [])
        agv_prev = agv_ops[-1].battery_level_end if agv_ops else agv.battery_level
        supply   = charged - prev_lvl
        log_agv_energy_event(solution, agv.id, last_end, seq_start,
                             agv_prev, max(0.0, agv_prev - supply), 'uav induction supply', point, None)
        return charged
    return prev_lvl


# =============================================================================
# ANCHOR-VERARBEITUNG (KernstÃ¼ck)
# =============================================================================

def _process_anchor_event(
    actual_arrival: float,
    point: AGV_RoutePoint,
    agv_id: str,
    solution: Solution,
    agv: AGV,
    uavs: Dict[str, UAV],
    agvs: Dict[str, AGV],
    distance_matrix: pd.DataFrame,
    resource_tracker: GlobalResourceTracker,
    *,
    debug: bool = False,
) -> Tuple[float, float]:
    """
    Verarbeitet einen Anchor-Besuch eines AGVs:
      1. Schätze benötigte Aufenthaltsdauer
      2. Weise AGV-Slot zu  → bestimmt tatsächliche Ankunftszeit (Time-Shifting möglich)
      3. Plane UAV-Sequenzen basierend auf tatsächlicher Ankunftszeit
      4. Weise Fly-Levels zu (GlobalResourceTracker, korrekte find_earliest_free_time)
      5. Bestimme finale Departure = max(Slot-Ende, max UAV-EndTime)
      6. Aktualisiere Slot-Departure falls UAVs länger brauchen
    Gibt (agv_anchor_arrival, departure_time) zurück.
    agv_anchor_arrival = Slot-Ankunftszeit (kann > actual_arrival sein bei Time-Shift).
    """
    global _OA_INDEX

    anchor_point = solution.anchor_points.get(point.Point)
    if not anchor_point:
        raise ValueError(f'AnchorPoint {point.Point} nicht gefunden in solution.anchor_points')
    anchor_id = str(anchor_point.id)

    #  1. SchÃ¤tze Aufenthaltsdauer
    estimated_dur = _estimate_anchor_duration(point, solution, uavs, distance_matrix)

    # 2. AGV-Slot zuweisen
    slot_idx, slot_arrival, slot_departure = resource_tracker.allocate_agv_slot(
        anchor_id, actual_arrival, actual_arrival + estimated_dur
    )
    point.assigned_agv_slot = slot_idx

    if debug and slot_arrival > actual_arrival:
        logging.debug(
            f'[AGV {agv_id}] Anchor {anchor_id}: Slot time-shifted '
            f'[{actual_arrival:.3f}, {actual_arrival + estimated_dur:.3f}) '
            f'â†’ [{slot_arrival:.3f}, {slot_departure:.3f})'
        )

    # TatsÃ¤chliche AGV-Ankunft = wenn Slot verfÃ¼gbar
    agv_anchor_arrival = slot_arrival

    # 3+4. UAV-Sequenzen planen und Fly-Levels zuweisen
    max_uav_end = agv_anchor_arrival   # Minimum: AGV-Ankunft

    needed_uavs = _group_uav_sequences_at_anchor(point, solution)

    for uav_id, seqlist in needed_uavs.items():
        uav = uavs.get(uav_id)
        if not uav:
            continue
        uav_agv = agvs.get(uav.agv_id)
        if not uav_agv:
            continue

        # Initiales Energy-Record falls noch nicht vorhanden
        if uav_id not in solution.UAV_energy_tracking or not solution.UAV_energy_tracking[uav_id]:
            log_uav_energy_event(solution, uav_id, agv_anchor_arrival, agv_anchor_arrival,
                                 uav.battery_level, uav.battery_level, 'initial', point, None)

        # Sequenzen sortieren: Deliveries zuerst, dann Pickups
        ordered_seqs = _sort_uav_sequences(seqlist, agv_anchor_arrival)

        t = agv_anchor_arrival   # Fortlaufende Zeit fÃ¼r dieses UAV

        if debug:
            logging.debug(f'[UAV {uav_id}] Anchor {anchor_id} start={t:.3f} seqs={len(ordered_seqs)}')

        for seq in ordered_seqs:
            # Order / OA bestimmen 
            ao    = getattr(seq, 'assign_order', None)
            order = (ao.order if hasattr(ao, 'order')
                     else (ao.get('order') if isinstance(ao, dict) else None))
            oa    = _OA_INDEX.get(getattr(order, 'id', None)) if order else None
            role  = _norm_role(getattr(seq, 'Role', ''))

            # Zeitfenster-Wartelogik (nur Pickup) 
            earliest_start = 0.0
            if order and getattr(order, 'time_window', None):
                try:
                    earliest_start = float(order.time_window[0])
                except (TypeError, IndexError, ValueError):
                    earliest_start = 0.0
            if role == 'pickup' and t < earliest_start:
                if debug:
                    logging.debug(f'[UAV {uav_id}] Pickup {getattr(order,"id","?")}: '
                                  f'waiting until {earliest_start:.3f} (t={t:.3f})')
                t = earliest_start

            # UAV darf nie vor AGV-Ankunft am Slot starten
            t = max(t, agv_anchor_arrival)
            seq.StartTime = t

            if debug:
                logging.debug(f'[UAV {uav_id}] Seq {seq.Seq_id} role={role} start={t:.3f}')

            # Idle-Charging seit letztem Energy-Event
            battery_before = _log_uav_idle_charge(solution, uav, uav_id, uav_agv, seq.StartTime, point)

            # Flugdauer berechnen 
            total_dur, t_unl, t_ld = _compute_flight_duration(seq, uav, distance_matrix)
            t += total_dur
            seq.EndTime = t

            # Fly-Level zuweisen (inkl. UAV-Belegungsregister)
            lvl_idx, lvl_start, lvl_end = resource_tracker.allocate_fly_level(
                anchor_id, uav_id, seq.StartTime, seq.EndTime
            )
            fly_level_id = f'{anchor_point.id}_Level_{lvl_idx + 1}'
            seq.assigned_fly_level = fly_level_id

            # Falls Fly-Level Time-Shift stattfand: Sequenz-Zeiten anpassen
            if lvl_start > seq.StartTime:
                if debug:
                    logging.debug(
                        f'[UAV {uav_id}] Seq {seq.Seq_id} fly-level time-shifted '
                        f'[{seq.StartTime:.3f}, {seq.EndTime:.3f}) â†’ [{lvl_start:.3f}, {lvl_end:.3f})'
                    )
                # Idle-Charging für die zusätzliche Wartezeit (seq.StartTime → lvl_start)
                # Ein Aufruf: loggt Wartezeit UND gibt aktuellen Akkustand zurück
                battery_before = _log_uav_idle_charge(solution, uav, uav_id, uav_agv, lvl_start, point)
                seq.StartTime = lvl_start
                seq.EndTime   = lvl_end
                t             = lvl_end

            if debug:
                logging.debug(f'[UAV {uav_id}] Seq {seq.Seq_id} assigned {fly_level_id} '
                              f'[{seq.StartTime:.3f}, {seq.EndTime:.3f})')

            # Lastzustands-Fenster auf finalen Sequenzzeiten setzen
            _set_uav_load_state_windows(seq, role, t_unl, t_ld)

            # OA-Zeitstempel
            _stamp_order_times(seq, oa, order, role, agv_id, uav_id, debug)

            # Flugenergie loggen 
            unloaded_for_energy = max(0.0, float(getattr(seq, 'unloaded_duration', 0.0)))
            loaded_for_energy = max(0.0, float(getattr(seq, 'loaded_duration', 0.0)))
            delta_e = consume_uav_flight_energy(uav, unloaded_for_energy, loaded_for_energy)
            battery_after = max(0.0, battery_before - delta_e)
            log_uav_energy_event(
                solution, uav_id, seq.StartTime, seq.EndTime,
                battery_before, battery_after, 'flight energy', point,
                order if isinstance(order, Order) else None
            )

        # Update max UAV EndTime Ã¼ber alle UAVs
        if ordered_seqs:
            max_uav_end = max(max_uav_end, ordered_seqs[-1].EndTime)

    # 5. Finale Departure
    final_departure = max(slot_departure, max_uav_end)

    # ── 6. Slot-Departure aktualisieren falls UAVs länger brauchen
    if final_departure > slot_departure:
        resource_tracker.update_slot_departure(
            anchor_id, slot_idx, slot_arrival, slot_departure, final_departure
        )
        if debug:
            logging.debug(
                f'[AGV {agv_id}] Anchor {anchor_id}: departure extended '
                f'{slot_departure:.3f} → {final_departure:.3f} (UAV operations)'
            )

    # Rückgabe: (tatsächliche Ankunft am Slot, Abfahrtszeit)
    # agv_anchor_arrival = slot_arrival (kann später als physische Fahrzeit-Ankunft sein)
    return (agv_anchor_arrival, final_departure)


# =============================================================================
# STATIONS-VERARBEITUNG
# =============================================================================

def _process_station_event(
    actual_arrival: float,
    point: AGV_RoutePoint,
    solution: Solution,
    agvs: Dict[str, AGV],
    *,
    debug: bool = False,
) -> float:
    """
    Verarbeitet einen Stations-Besuch (AGV-Pickup/-Delivery).
    Wrapper um die bestehende handle_agv_station_operations().
    Stationen haben keine globalen Ressourcen, daher keine Koordination nÃ¶tig.
    """
    agv_duration = handle_agv_station_operations(
        actual_arrival, point, solution, agvs, debug=debug
    )
    return actual_arrival + agv_duration


# =============================================================================
# HAUPTFUNKTION â€“ GLOBALES EVENT-BASIERTES TIMING
# =============================================================================

# Globaler OA-Index (wird in generate_timing() gesetzt, von handle_agv_station_operations genutzt)
_OA_INDEX: Dict[str, object] = {}


def generate_timing(
    solution: Solution,
    uavs: Dict[str, UAV],
    agvs: Dict[str, AGV],
    distance_matrix: pd.DataFrame,
    debug: bool = False,
) -> Solution:
    """
    Globales Event-basiertes Timing (nicht mehr AGV-sequentiell).

    Ablauf:
    -------
    1. Initialisierung: Energy-Records, OA-Index, GlobalResourceTracker
    2. Event-Queue: alle AGVs starten mit Event (t=0, agv_id, idx=0)
    3. Chronologische Verarbeitung:
       - Anchor: AGV-Slot ZUERST zuweisen â†’ Fly-Levels basierend auf tatsÃ¤chlicher Ankunft
       - Station: handle_agv_station_operations (unverÃ¤ndert)
       - Nach Verarbeitung: nÃ¤chsten RoutePoint als neues Event einreihen
    4. Anomalie-Scan

    Der heapq ordnet Events nach geschÃ¤tzter Ankunftszeit, sodass
    der frÃ¼hest ankommende AGV als erster Ressourcen zugeteilt bekommt.
    """
    global _OA_INDEX

    # Log 
    try:
        logging.info(
            f'Timing start (global event) | solution_uid={getattr(solution,"solution_uid","?")} '
            f'orders={len(getattr(solution,"order_assignments",{}) or {})} '
            f'agvs={len(getattr(solution,"agv_routes",{}) or {})}'
        )
    except Exception:
        pass

    # Initiale Energy-Records 
    for agv_id, agv in agvs.items():
        if agv_id not in solution.AGV_energy_tracking or not solution.AGV_energy_tracking[agv_id]:
            log_agv_energy_event(solution, agv_id, 0.0, 0.0,
                                 agv.battery_level, agv.battery_level, 'initial', None, None)
    for uav_id, uav in uavs.items():
        if uav_id not in solution.UAV_energy_tracking or not solution.UAV_energy_tracking[uav_id]:
            log_uav_energy_event(solution, uav_id, 0.0, 0.0,
                                 uav.battery_level, uav.battery_level, 'initial', None, None)

    # OA-Index 
    _OA_INDEX = {
        str(oa.order.id): oa
        for oa in (solution.order_assignments or {}).values()
        if hasattr(oa, 'order')
    }

    # Globaler Resource Tracker
    resource_tracker = GlobalResourceTracker(solution.anchor_points)

    # Event-Queue initialisieren 
    # Tupel: (estimated_arrival, tiebreak, agv_id, routepoint_idx)
    # tiebreak = zufällige Zahl → bei gleicher Ankunftszeit KEINE systematische
    # Bevorzugung eines bestimmten AGVs (verhindert AGV-1-First-Bias)
    import random as _rng_mod
    _tiebreak_rng = _rng_mod.Random(42)   # deterministisch aber fair
    event_queue: List[Tuple[float, int, str, int]] = []
    for agv_id, route in (solution.agv_routes or {}).items():
        if not route:
            continue
        if not agvs.get(agv_id):
            raise ValueError(f"AGV '{agv_id}' not found.")
        heapq.heappush(event_queue, (0.0, _tiebreak_rng.randint(0, 999_999), agv_id, 0))

    # Chronologische Event-Verarbeitung
    while event_queue:
        (est_arrival, _tb, agv_id, idx) = heapq.heappop(event_queue)

        route = solution.agv_routes[agv_id]
        rp    = route[idx]
        agv   = agvs[agv_id]

        # TatsÃ¤chliche Ankunft = Abfahrt des VorgÃ¤ngers + Fahrzeit
        if idx == 0:
            actual_arrival = 0.0
        else:
            prev_rp  = route[idx - 1]
            travel   = calculate_travel_time(
                distance_matrix, prev_rp.Point, rp.Point, agv.speed
            )
            actual_arrival = prev_rp.DepartureTime + travel

            # AGV-Fahrenergie loggen
            last_agv  = solution.AGV_energy_tracking.get(agv_id, [])
            bat_before = last_agv[-1].battery_level_end if last_agv else agv.battery_level
            delta_e    = consume_agv_drive_energy(agv, travel)
            bat_after  = bat_before - delta_e
            log_agv_energy_event(
                solution, agv_id,
                prev_rp.DepartureTime, actual_arrival,
                bat_before, bat_after, 'drive', rp, None
            )

        # â”€â”€ Verarbeitung: Anchor oder Station â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        if getattr(rp, 'is_anchor', False):
            # _process_anchor_event gibt (slot_arrival, departure) zurück
            # slot_arrival kann nach physischer Fahrzeit liegen (Warten auf freien Slot)
            anchor_arrival, departure = _process_anchor_event(
                actual_arrival=actual_arrival,
                point=rp,
                agv_id=agv_id,
                solution=solution,
                agv=agv,
                uavs=uavs,
                agvs=agvs,
                distance_matrix=distance_matrix,
                resource_tracker=resource_tracker,
                debug=debug,
            )
            rp.ArrivalTime   = anchor_arrival   # Slot-Ankunftszeit (nach etwaigem Wait)
            rp.DepartureTime = departure
        else:
            departure = _process_station_event(
                actual_arrival=actual_arrival,
                point=rp,
                solution=solution,
                agvs=agvs,
                debug=debug,
            )
            rp.ArrivalTime   = actual_arrival
            rp.DepartureTime = departure

        # â”€â”€ NÃ¤chsten RoutePoint als Event einreihen â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
        if idx + 1 < len(route):
            next_rp      = route[idx + 1]
            travel_next  = calculate_travel_time(
                distance_matrix, rp.Point, next_rp.Point, agv.speed
            )
            next_arrival = departure + travel_next
            heapq.heappush(event_queue, (next_arrival, _tiebreak_rng.randint(0, 999_999), agv_id, idx + 1))

    # â”€â”€ Anomalie-Scan â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
    try:
        oa_map = getattr(solution, 'order_assignments', {}) or {}
        anomalies = {'delivery_before_pickup': [], 'delivery_without_pickup': [], 'pickup_missing': []}
        for oid, oa in oa_map.items():
            pu = getattr(oa, 'actual_pickup_time', math.nan)
            de = getattr(oa, 'actual_delivery_time', math.nan)
            pu_nan = pu != pu
            de_nan = de != de
            if not pu_nan and not de_nan and de < pu:
                anomalies['delivery_before_pickup'].append(oid)
            if de_nan and not pu_nan:
                anomalies['delivery_without_pickup'].append(oid)
            if pu_nan and not de_nan:
                anomalies['pickup_missing'].append(oid)
        logging.info(
            'Timing end | solution_uid=%s pickups=%d deliveries=%d '
            'anomalies(del<pu=%d, del_wo_pu=%d, pu_missing=%d)',
            getattr(solution, 'solution_uid', '?'),
            sum(1 for oa in oa_map.values()
                if getattr(oa, 'actual_pickup_time', math.nan) == getattr(oa, 'actual_pickup_time', math.nan)),
            sum(1 for oa in oa_map.values()
                if getattr(oa, 'actual_delivery_time', math.nan) == getattr(oa, 'actual_delivery_time', math.nan)),
            len(anomalies['delivery_before_pickup']),
            len(anomalies['delivery_without_pickup']),
            len(anomalies['pickup_missing']),
        )
        if debug:
            for k, v in anomalies.items():
                if v:
                    logging.debug(f'[Timing anomalies] {k}: {v}')
    except Exception:
        pass

    return solution
