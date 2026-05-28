### Lösung vom 26.08. - komplett überarbeitet ###

import logging
import math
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

def consume_agv_drive_energy(solution: Solution, agv: AGV, agv_id: str, drive_time: float) -> float:
    delta_energy = drive_time * agv.consumption_rate_driving
    # Legacy Aggregation entfernt – Tracking über EnergyRecords ist maßgeblich
    return delta_energy

def consume_uav_flight_energy(solution: Solution, uav: UAV, agv: AGV, time_unloaded: float = 0.0,
                              time_loaded: float = 0.0) -> float:
    delta_energy = time_unloaded * uav.consumption_rate_unloaded + time_loaded * uav.consumption_rate_loaded
    # Legacy Aggregation entfernt – Tracking über EnergyRecords ist maßgeblich
    return delta_energy

def apply_induction_charging(agv: AGV, uavs: Dict[str, UAV], drive_time: float):
    for uav_id in getattr(agv, "assigned_uav_ids", []):
        uav = uavs.get(uav_id)
        if not uav:
            continue
    # Ladezustand wird nicht direkt verändert, sondern nur über EnergyRecord Tracking
        pass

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

        # **NEUE LOGIK: Intelligentes Zeitfenster-Handling für Pickup**
        # Warte nur, wenn AGV VOR dem earliest_start ankommt
        if role == "pickup":
            # Hole earliest_start aus Order-Zeitfenster
            earliest_start = 0.0
            if order and hasattr(order, 'time_window') and order.time_window:
                try:
                    earliest_start = float(order.time_window[0])
                except (TypeError, IndexError, ValueError):
                    earliest_start = 0.0
            
            # Warte nur, wenn wir zu früh sind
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
                
            # Zeit für nachfolgende Sequenzen fortschreiben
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

# -----------------
# UAV-Sequenzen am Anchor
# -----------------
def _ensure_global_uav_fly_level_tracking(
    solution: Solution,
    anchor_id: str,
    max_levels: int
) -> Dict[str, List[List[Tuple[float, float]]]]:
    """
    Stellt sicher, dass das globale UAV-Fly-Level-Tracking für einen Anchor existiert.
    
    WICHTIG: Diese Funktion löst das kritische Problem, dass mehrere AGVs zur gleichen
    Zeit denselben Fly-Level am selben Anchor nutzen konnten. Durch das globale Tracking
    wird sichergestellt, dass alle UAV-Sequenzen über alle AGVs hinweg koordiniert werden.
    
    Architektur:
    -----------
    - solution._anchor_uav_fly_level_tracking: Dict[anchor_id, Dict]
    - Struktur pro Anchor:
      {
          'max_levels': int,
          'level_windows': List[List[Tuple[start, end]]]  # Pro Level: Liste von belegten Zeitfenstern
      }
    
    Analog zu AGV-Slot-Tracking (siehe _service_point() ab Zeile ~601), aber für UAV-Fly-Levels.
    
    Parameter:
    ----------
    solution : Solution
        Die Solution mit dem Tracking-Dictionary
    anchor_id : str
        ID des Anchors
    max_levels : int
        Maximale Anzahl verfügbarer Fly-Levels an diesem Anchor
    
    Returns:
    --------
    Dict mit 'max_levels' und 'level_windows' für diesen Anchor
    """
    # Initialisiere globales Tracking-Dictionary falls noch nicht vorhanden
    if not hasattr(solution, '_anchor_uav_fly_level_tracking'):
        solution._anchor_uav_fly_level_tracking = {}
    
    # Initialisiere Tracking für diesen Anchor falls noch nicht vorhanden
    if anchor_id not in solution._anchor_uav_fly_level_tracking:
        solution._anchor_uav_fly_level_tracking[anchor_id] = {
            'max_levels': max_levels,
            'level_windows': [[] for _ in range(max_levels)]  # Liste von (start, end) Tupeln pro Level
        }
    
    return solution._anchor_uav_fly_level_tracking[anchor_id]


def plan_uav_sequences_at_anchor(
    current_time: float,
    point: AGV_RoutePoint,
    solution: Solution,
    uavs: Dict[str, UAV],
    distance_matrix: pd.DataFrame,
    agvs: Dict[str, AGV],
    *,
    debug: bool = False
) -> float:
    """
    Plant alle UAV-Sequenzen an einem Anchor. Nutzt die fly_levels des AnchorPoint Objekts.
    Setzt OA.actual_pickup_time / actual_delivery_time und erfasst Energie.
    
    WICHTIG - Globales Fly-Level-Tracking:
    --------------------------------------
    Diese Funktion verwendet solution._anchor_uav_fly_level_tracking für die koordinierte
    Zuweisung von Fly-Levels über alle AGVs hinweg. Dadurch wird verhindert, dass mehrere
    UAVs zur gleichen Zeit denselben Fly-Level am selben Anchor nutzen.
    
    Das Tracking ist analog zum AGV-Slot-Tracking implementiert (siehe _service_point()).
    """
    global _OA_INDEX
    # The AGV must stay at the anchor at least as long as the longest
    # per-UAV chain consisting of:
    #   wait_until_earliest_uav_seq_start (>= 0)
    #   + sum of durations of that UAV's sequences executed at this anchor
    # Parallel UAVs do not extend the AGV stay; we take the maximum across UAVs.
    max_anchor_uav_duration = 0.0
    anchor_arrival_time = current_time

    # AnchorPoint Objekt holen
    anchor_point = solution.anchor_points.get(point.Point)
    if not anchor_point:
        raise ValueError(f"AnchorPoint {point.Point} nicht gefunden in solution.anchor_points")
    
    # ===== GLOBALES FLY-LEVEL-TRACKING INITIALISIEREN =====
    # WICHTIG: Nicht mehr lokal, sondern global über alle AGVs koordiniert!
    anchor_id = str(anchor_point.id)
    max_levels = max(1, int(getattr(anchor_point, 'max_fly_levels', 1)))
    
    # Hole oder erstelle globales Tracking für diesen Anchor
    tracking = _ensure_global_uav_fly_level_tracking(solution, anchor_id, max_levels)
    fly_level_windows = tracking['level_windows']

    # UAV-Sequenzen gruppieren nach UAV
    seq_ids = point.UAV_Sequence_ids
    
    needed_uavs: Dict[str, List[UAV_Sequence]] = {}
    
    for sid in seq_ids:
        seq = solution.uav_sequences.get(sid)
        if not seq:
            continue
        if str(seq.anchor) != str(point.Point):
            continue
        
        needed_uavs.setdefault(seq.UAV_id, []).append(seq)

    # pro UAV
    for uav_id, seqlist in needed_uavs.items():
        uav = uavs.get(uav_id)
        if not uav:
            continue
        agv = agvs.get(uav.agv_id)
        if not agv:
            continue

        # Initialer Akkustand falls noch kein Eintrag existiert
        if uav_id not in solution.UAV_energy_tracking or not solution.UAV_energy_tracking[uav_id]:
            log_uav_energy_event(solution, uav_id, current_time, current_time, uav.battery_level, uav.battery_level, "initial", point, None)


        t = current_time
        first_seq_start = None
        last_seq_end = None

        # Reorder: deliveries of same UAV prioritized by earliest (smallest) delivery deadline (order.time_window[1])
        deliveries = []
        pickups = []
        others = []
        for _s in seqlist:
            role_norm = _norm_role(getattr(_s, 'Role', ''))
            if role_norm == 'delivery':
                deliveries.append(_s)
            elif role_norm == 'pickup':
                pickups.append(_s)
            else:
                others.append(_s)

        def _delivery_deadline(seq):
            try:
                oa = getattr(seq, 'assign_order', None)
                order = getattr(oa, 'order', None)
                tw = getattr(order, 'time_window', None)
                if tw and len(tw) > 1:
                    return float(tw[1])
            except Exception:
                pass
            # Fallback: existing StartTime or large number
            return float(getattr(seq, 'StartTime', 1e9))

        deliveries.sort(key=_delivery_deadline)
        # Keep pickups order by earliest start window (order.time_window[0]) for stability
        def _pickup_earliest(seq):
            try:
                oa = getattr(seq, 'assign_order', None)
                order = getattr(oa, 'order', None)
                tw = getattr(order, 'time_window', None)
                if tw and len(tw) > 0:
                    return float(tw[0])
            except Exception:
                pass
            return float(getattr(seq, 'StartTime', t))
        pickups.sort(key=_pickup_earliest)

        # New ordered list: prioritized deliveries then remaining (pickups, others). Parallelism is handled across different UAV ids.
        ordered_seqs = deliveries + pickups + others

        if debug:
            logging.debug(f"[UAV {uav_id}] Anchor {point.Point} group start_time={t:.3f} sequences={len(seqlist)}")
        if debug and len(deliveries) > 1:
            logging.debug(f"[UAV {uav_id}] Delivery ordering at anchor {point.Point}: " + 
                          ", ".join(f"{getattr(getattr(getattr(s,'assign_order',None),'order',None),'id', '?')}@{_delivery_deadline(s):.1f}" for s in deliveries))
        if debug and pickups:
            logging.debug(f"[UAV {uav_id}] Pickup ordering at anchor {point.Point}: " + 
                          ", ".join(f"{getattr(getattr(getattr(s,'assign_order',None),'order',None),'id', '?')}@{_pickup_earliest(s):.1f}" for s in pickups))

        for seq in ordered_seqs:
            # ========================================================================
            # Sequenzstartzeit setzen mit AGV-Synchronitätsprüfung
            # ========================================================================
            # Problem: UAV-Sequenzen dürfen nur fliegen, wenn der AGV am Anchor ist.
            #          Vorher gesetzte StartTimes (z.B. aus Zeitfenstern) könnten
            #          vor der AGV-Ankunft liegen und zu Inkonsistenzen führen.
            #
            # Logik:
            # 1. t = fortlaufende Zeit innerhalb der UAV-Sequenzen dieses UAVs
            #        (am Anfang: t = current_time, dann: t = letzte seq.EndTime)
            # 2. current_time = AGV-Ankunftszeit am Anchor (konstant für diesen Point)
            # 3. predefined_start = optional vorher gesetzte StartTime (z.B. Zeitfenster)
            #
            # Ablauf:
            # - Falls predefined_start existiert und > t: Warten bis predefined_start
            # - Sicherstellen: t >= current_time (UAV kann nicht vor AGV-Ankunft starten)
            # - seq.StartTime = t
            #
            # Beispiel:
            #   current_time=10.0, t=12.0 (vorherige Sequenz endete bei 12.0)
            #   predefined_start=15.0 → Warten → t=15.0 → seq.StartTime=15.0 ✓
            #   predefined_start=8.0  → Ignorieren → t=max(12.0,10.0)=12.0 → seq.StartTime=12.0 ✓
            # ========================================================================
            # Order / OA bestimmen (MUSS VOR Zeitfenster-Check kommen!)
            ao = getattr(seq, "assign_order", None)
            if hasattr(ao, "order"):
                order = ao.order
            elif isinstance(ao, dict):
                order = ao.get("order")
            else:
                order = None
            oa = _OA_INDEX.get(getattr(order, "id", None)) if order else None
            
            # ========================================================================
            # **NEUE LOGIK: Intelligentes Zeitfenster-Handling für UAV-Pickup**
            # Warte nur, wenn UAV VOR dem earliest_start operieren würde
            # ========================================================================
            
            # Hole earliest_start aus Order-Zeitfenster
            earliest_start = 0.0
            if order and hasattr(order, 'time_window') and order.time_window:
                try:
                    earliest_start = float(order.time_window[0])
                except (TypeError, IndexError, ValueError):
                    earliest_start = 0.0
            
            # Warte nur bei Pickup wenn wir zu früh sind
            role = _norm_role(seq.Role)
            if role == "pickup" and t < earliest_start:
                if debug:
                    logging.debug(f"[UAV {uav_id}] Arrived early for pickup {getattr(order,'id','?')}: waiting {earliest_start - t:.2f}s (t={t:.2f}, earliest_start={earliest_start:.2f})")
                t = earliest_start
            
            # KRITISCH: Verhindert dass UAV vor AGV-Ankunft startet
            # Dies behebt das Problem im Gantt-Chart, wo UAV ohne AGV angezeigt wurde
            t = max(t, current_time)
            seq.StartTime = t
            
            if debug:
                logging.debug(f"[UAV {uav_id}] Seq {seq.Seq_id} role={_norm_role(seq.Role)} start={seq.StartTime:.3f}")

            # --- Idle-Charging seit letztem Historieneintrag bis Sequenzstart ---
            last_ops = solution.UAV_energy_tracking.get(uav_id, [])
            last_end_time = last_ops[-1].end_time if last_ops else t
            prev_level = last_ops[-1].battery_level_end if last_ops else uav.battery_level
            idle_time = max(0.0, seq.StartTime - last_end_time)
            
            if idle_time > 0.0:
                charged_level = min(uav.battery_capacity, prev_level + idle_time * uav.charging_rate)
                # UAV lädt
                log_uav_energy_event(solution, uav_id, last_end_time, seq.StartTime, prev_level, charged_level, "idle charging", point, None)
                # AGV liefert diese Energie induktiv
                agv_ops = solution.AGV_energy_tracking.get(agv.id, [])
                agv_prev = agv_ops[-1].battery_level_end if agv_ops else agv.battery_level
                supply = charged_level - prev_level
                agv_after = max(0.0, agv_prev - supply)
                log_agv_energy_event(solution, agv.id, last_end_time, seq.StartTime, agv_prev, agv_after, "uav induction supply", point, None)
                battery_before_flight = charged_level
            else:
                battery_before_flight = prev_level
                
            load, unload = uav.loading_time, uav.unloading_time
            v_l, v_u = uav.speed_loaded, uav.speed_unloaded
            t_unl = t_ld = 0.0
            anchor = seq.anchor
            station = seq.station

            # --- Flüge simulieren ---
            if role == "pickup":
                leg1 = calculate_travel_time(distance_matrix, anchor, station, v_u)
                t_unl += leg1
                t_ld += load
                leg2 = calculate_travel_time(distance_matrix, station, anchor, v_l)
                t_ld += leg2
                t_ld += unload
                t += t_unl + t_ld

            elif role == "delivery":
                t_ld += load
                leg1 = calculate_travel_time(distance_matrix, anchor, station, v_l)
                t_ld += leg1
                t_ld += unload
                leg2 = calculate_travel_time(distance_matrix, station, anchor, v_u)
                t_unl += leg2
                t += t_unl + t_ld

            seq.EndTime = t
            
            # UAV-Pickup: Setze actual_pickup_time auf Sequenzstart
            if role == "pickup":
                try:
                    is_uav_only_source = bool(getattr(getattr(order, 'source', None), 'uav_only', False))
                except Exception:
                    is_uav_only_source = False
                if oa and is_uav_only_source:
                    oa.actual_pickup_time = seq.StartTime
                    if debug:
                        logging.debug(f"[UAV {uav_id}] OA {getattr(order,'id',None)} pickup stamped at {oa.actual_pickup_time:.3f} (anchor={anchor})")
                    try:
                        if oa.actual_delivery_time and oa.actual_pickup_time and oa.actual_delivery_time < oa.actual_pickup_time:
                            logging.warning(f"[UAV {uav_id}] Delivery-before-Pickup detected for OA {getattr(order,'id',None)}: delivery={oa.actual_delivery_time:.3f} < pickup={oa.actual_pickup_time:.3f} at anchor {anchor}")
                    except Exception:
                        pass
            
            # UAV-Delivery: Setze actual_delivery_time auf Sequenzende
            elif role == "delivery":
                try:
                    is_uav_only_sink = bool(getattr(getattr(order, 'sink', None), 'uav_only', False))
                except Exception:
                    is_uav_only_sink = False
                if oa and is_uav_only_sink:
                    oa.actual_delivery_time = seq.EndTime
                    if debug:
                        logging.debug(f"[UAV {uav_id}] OA {getattr(order,'id',None)} delivery stamped at {oa.actual_delivery_time:.3f} (anchor={anchor})")
                    try:
                        pu = getattr(oa, 'actual_pickup_time', float('nan'))
                        if pu != pu:
                            logging.warning(f"[UAV {uav_id}] Delivery stamped before pickup exists for OA {getattr(order,'id',None)} at anchor {anchor}")
                        elif oa.actual_delivery_time and pu and oa.actual_delivery_time < pu:
                            logging.warning(f"[UAV {uav_id}] Delivery-before-Pickup detected for OA {getattr(order,'id',None)}: delivery={oa.actual_delivery_time:.3f} < pickup={pu:.3f} at anchor {anchor}")
                    except Exception:
                        pass
            if debug:
                logging.debug(f"[UAV {uav_id}] Seq {seq.Seq_id} role={_norm_role(seq.Role)} end={seq.EndTime:.3f} duration={(seq.EndTime - seq.StartTime):.3f}")
            if first_seq_start is None:
                first_seq_start = seq.StartTime
            last_seq_end = seq.EndTime

            # ===== GLOBALE FLY-LEVEL-ZUWEISUNG MIT KOORDINATION ÜBER ALLE AGVs =====
            # WICHTIG: fly_level_windows ist jetzt global und enthält alle belegten Zeitfenster
            # von allen AGVs, die diesen Anchor besuchen. Dadurch werden Konflikte verhindert.
            
            st = seq.StartTime
            et = seq.EndTime
            duration = max(0.0, et - st)
            assigned = False
            
            # Phase 1: Versuche freies Level zu finden (ohne Time-Shifting)
            for lvl_idx, windows in enumerate(fly_level_windows):
                # Prüfe ob Sequenz in alle Windows passt (keine Überlappung)
                if all((st >= w_end) or (et <= w_start) for (w_start, w_end) in windows):
                    # Level ist frei → Zuweisen
                    fly_level_id = f"{anchor_point.id}_Level_{lvl_idx+1}"
                    seq.assigned_fly_level = fly_level_id
                    windows.append((st, et))  # GLOBAL gespeichert!
                    assigned = True
                    if debug:
                        logging.debug(f"[UAV {uav_id}] Seq {seq.Seq_id} assigned to {fly_level_id} at [{st:.3f}, {et:.3f}) [GLOBAL]")
                    break
            
            # Phase 2: Time-Shifting bei Konflikt (MIT AGV-Constraint!)
            if not assigned:
                # Finde frühestes Ende aller belegten Windows (über alle AGVs!)
                earliest_end = min(
                    w_end for windows in fly_level_windows 
                    for (_s, w_end) in windows
                ) if any(windows for windows in fly_level_windows) else st
                
                # Verschiebe Sequenz, aber NICHT vor AGV-Ankunft!
                new_st = max(earliest_end, current_time)
                new_et = new_st + duration
                
                # Update Sequenz-Zeiten (Time-Shifting)
                if debug and new_st > st:
                    logging.debug(f"[UAV {uav_id}] Seq {seq.Seq_id} time-shifted from [{st:.3f}, {et:.3f}) to [{new_st:.3f}, {new_et:.3f}) [CONFLICT RESOLUTION]")
                
                seq.StartTime = new_st
                seq.EndTime = new_et
                
                # Update t für nächste Sequenz
                t = new_et
                
                # Update last_seq_end
                last_seq_end = new_et
                
                # Versuche erneut Zuweisung mit neuen Zeiten
                for lvl_idx, windows in enumerate(fly_level_windows):
                    if all((new_st >= w_end) or (new_et <= w_start) for (w_start, w_end) in windows):
                        fly_level_id = f"{anchor_point.id}_Level_{lvl_idx+1}"
                        seq.assigned_fly_level = fly_level_id
                        windows.append((new_st, new_et))  # GLOBAL gespeichert!
                        assigned = True
                        if debug:
                            logging.debug(f"[UAV {uav_id}] Seq {seq.Seq_id} assigned to {fly_level_id} after time-shift [GLOBAL]")
                        break
                
                # Phase 3: Wenn immer noch nicht zugewiesen → Validation Error
                if not assigned:
                    error_msg = f"Anchor {anchor_point.id}: Cannot assign fly-level for seq {seq.Seq_id} (UAV {uav_id}) - all {max_levels} levels occupied across ALL AGVs"
                    if not hasattr(solution, '_validation_errors'):
                        solution._validation_errors = []
                    solution._validation_errors.append(error_msg)
                    # Forciere letztes Level als Fallback (für Debugging)
                    lvl_idx = len(fly_level_windows) - 1
                    fly_level_id = f"{anchor_point.id}_Level_{lvl_idx+1}_CONFLICT"
                    seq.assigned_fly_level = fly_level_id
                    fly_level_windows[lvl_idx].append((new_st, new_et))
                    if debug:
                        logging.warning(f"[UAV {uav_id}] {error_msg}")

            # --- Flugenergie erfassen ---
            delta_energy = consume_uav_flight_energy(solution, uav, agv, t_unl, t_ld)
            battery_after_flight = max(0.0, battery_before_flight - delta_energy)
            log_uav_energy_event(solution, uav_id, seq.StartTime, seq.EndTime, battery_before_flight, battery_after_flight, "flight energy", point, order if isinstance(order, Order) else None)


        # Kein zusätzliches Anchor-Idle-Charging hier: wird beim Start der nächsten Sequenz berücksichtigt


        if debug and last_seq_end is not None:
            logging.debug(f"[UAV {uav_id}] Anchor {point.Point} group end_time={last_seq_end:.3f} total_chain={(last_seq_end - (first_seq_start or t)):.3f}")
        # Include waiting until the earliest sequence start if after AGV arrival
        if first_seq_start is not None and last_seq_end is not None:
            chain = max(0.0, last_seq_end - first_seq_start)
            wait = max(0.0, first_seq_start - anchor_arrival_time)
            # Per-UAV required duration = wait + chain
            max_anchor_uav_duration = max(max_anchor_uav_duration, wait + chain)

    # Return the minimum required AGV stay at the anchor, equal to the
    # maximum across UAVs of (waiting + their total sequence durations).
    return max_anchor_uav_duration


# -----------------
# AGV-Fahrt + Service
# -----------------
def _service_point(current_time: float, point: AGV_RoutePoint, agv: AGV, agv_id: str, solution: Solution,
                   uavs: Dict[str, UAV], agvs: Dict[str, AGV], distance_matrix: pd.DataFrame, *,
                   debug: bool) -> float:

    if getattr(point, "is_anchor", False):
        # ===== ANCHOR-HANDLING MIT AGV-SLOT-ZUWEISUNG =====
        
        # Hole AnchorPoint Objekt
        anchor_point = solution.anchor_points.get(point.Point)
        if not anchor_point:
            raise ValueError(f"AnchorPoint {point.Point} nicht gefunden")
        
        # AGV-Slot-Tracking: Initialisiere globales Tracking falls noch nicht vorhanden
        if not hasattr(solution, '_anchor_agv_slot_tracking'):
            solution._anchor_agv_slot_tracking = {}
        
        anchor_id = str(anchor_point.id)
        if anchor_id not in solution._anchor_agv_slot_tracking:
            # Initialisiere Slot-Windows pro Anchor
            max_slots = max(1, int(getattr(anchor_point, 'agv_slots', 1)))
            solution._anchor_agv_slot_tracking[anchor_id] = {
                'max_slots': max_slots,
                'slot_windows': [[] for _ in range(max_slots)]  # Liste von (start, end) Tupeln pro Slot
            }
        
        tracking = solution._anchor_agv_slot_tracking[anchor_id]
        max_slots = tracking['max_slots']
        slot_windows = tracking['slot_windows']
        
        # UAV-Sequenzen planen (bestimmt benötigte Aufenthaltsdauer)
        uav_duration = plan_uav_sequences_at_anchor(
            current_time=current_time, 
            point=point, 
            solution=solution,
            uavs=uavs, 
            agvs=agvs, 
            distance_matrix=distance_matrix,
            debug=debug
        )
        
        # Bestimme Arrival/Departure Zeiten
        arrival_time = current_time
        departure_time = arrival_time + uav_duration
        
        # ===== KRITISCHER FIX: Tatsächliche UAV-EndTimes berücksichtigen =====
        # Problem: plan_uav_sequences_at_anchor() kann UAV-Sequenzen per Time-Shifting
        #          verschieben (bei Fly-Level-Konflikten). Die zurückgegebene uav_duration
        #          basiert aber auf der ursprünglichen Planung.
        # Lösung: Finde maximale EndTime aller UAV-Sequenzen an diesem Anchor und stelle
        #         sicher, dass AGV nicht vor Abschluss aller UAV-Operationen abfährt.
        # WICHTIG: Nur UAVs prüfen, die diesem AGV zugeordnet sind!
        max_uav_end_time = arrival_time  # Minimum: AGV-Ankunft
        for seq in (solution.uav_sequences or {}).values():
            # Prüfe ob Sequenz zu diesem RoutePoint UND diesem AGV gehört
            seq_uav_id = getattr(seq, 'uav_id', None)
            seq_uav = uavs.get(seq_uav_id) if seq_uav_id else None
            seq_belongs_to_this_agv = (getattr(seq_uav, 'agv_id', None) == agv_id) if seq_uav else False
            
            if getattr(seq, 'anchor', None) == point.Point and seq_belongs_to_this_agv:
                seq_end = getattr(seq, 'EndTime', arrival_time)
                max_uav_end_time = max(max_uav_end_time, seq_end)
        
        # AGV darf erst abfahren, wenn ALLE UAV-Operationen (die diesem AGV gehören) abgeschlossen sind
        departure_time = max(departure_time, max_uav_end_time)
        
        if debug and max_uav_end_time > arrival_time + uav_duration:
            logging.debug(f"[AGV {agv_id}] Anchor {anchor_id} departure delayed: "
                         f"planned={arrival_time + uav_duration:.3f} -> actual={departure_time:.3f} "
                         f"(waiting for UAV operations)")
        # ===== END FIX =====
        
        # ===== AGV-SLOT-ZUWEISUNG =====
        assigned = False
        
        # Phase 1: Versuche freien Slot zu finden (ohne Time-Shifting)
        for slot_idx, windows in enumerate(slot_windows):
            # Prüfe ob AGV-Aufenthalt in alle Windows passt (keine Überlappung)
            if all((arrival_time >= w_end) or (departure_time <= w_start) for (w_start, w_end) in windows):
                # Slot ist frei → Zuweisen
                point.assigned_agv_slot = slot_idx
                windows.append((arrival_time, departure_time))
                assigned = True
                if debug:
                    logging.debug(f"[AGV {agv_id}] Anchor {anchor_id} assigned slot {slot_idx} at [{arrival_time:.3f}, {departure_time:.3f})")
                break
        
        # Phase 2: Time-Shifting bei Konflikt
        if not assigned:
            # Finde frühestes Ende aller belegten Windows
            earliest_end = min(
                w_end for windows in slot_windows 
                for (_s, w_end) in windows
            ) if any(windows for windows in slot_windows) else arrival_time
            
            # Verschiebe AGV-Ankunft auf diesen Zeitpunkt
            new_arrival = earliest_end
            new_departure = new_arrival + uav_duration
            
            # ===== KRITISCHER FIX: Nach AGV-Time-Shift auch UAV-EndTimes prüfen =====
            # Nach AGV-Verschiebung müssen UAV-EndTimes erneut berücksichtigt werden
            # WICHTIG: Nur UAVs prüfen, die diesem AGV zugeordnet sind!
            max_uav_end_time = new_arrival
            for seq in (solution.uav_sequences or {}).values():
                seq_uav_id = getattr(seq, 'uav_id', None)
                seq_uav = uavs.get(seq_uav_id) if seq_uav_id else None
                seq_belongs_to_this_agv = (getattr(seq_uav, 'agv_id', None) == agv_id) if seq_uav else False
                
                if getattr(seq, 'anchor', None) == point.Point and seq_belongs_to_this_agv:
                    seq_end = getattr(seq, 'EndTime', new_arrival)
                    max_uav_end_time = max(max_uav_end_time, seq_end)
            new_departure = max(new_departure, max_uav_end_time)
            # ===== END FIX =====
            
            if debug and new_arrival > arrival_time:
                logging.debug(f"[AGV {agv_id}] Anchor {anchor_id} time-shifted from [{arrival_time:.3f}, {departure_time:.3f}) to [{new_arrival:.3f}, {new_departure:.3f})")
            
            arrival_time = new_arrival
            departure_time = new_departure
            
            # Versuche erneut Zuweisung mit neuen Zeiten
            for slot_idx, windows in enumerate(slot_windows):
                if all((new_arrival >= w_end) or (new_departure <= w_start) for (w_start, w_end) in windows):
                    point.assigned_agv_slot = slot_idx
                    windows.append((new_arrival, new_departure))
                    assigned = True
                    if debug:
                        logging.debug(f"[AGV {agv_id}] Anchor {anchor_id} assigned slot {slot_idx} after time-shift")
                    break
            
            # Phase 3: Wenn immer noch nicht zugewiesen → Validation Error
            if not assigned:
                error_msg = f"Anchor {anchor_id}: Cannot assign AGV slot for AGV {agv_id} - all {max_slots} slots occupied"
                if not hasattr(solution, '_validation_errors'):
                    solution._validation_errors = []
                solution._validation_errors.append(error_msg)
                # Forciere letzten Slot als Fallback
                slot_idx = len(slot_windows) - 1
                point.assigned_agv_slot = f"Slot_{slot_idx}_CONFLICT"
                slot_windows[slot_idx].append((new_arrival, new_departure))
                if debug:
                    logging.warning(f"[AGV {agv_id}] {error_msg}")
        
        # Setze finale Zeiten
        point.ArrivalTime = arrival_time
        point.DepartureTime = departure_time
        return departure_time
    
    else:
        # Station-Handling (AGV)
        agv_duration = handle_agv_station_operations(current_time, point, solution, agvs, debug=debug)
        point.ArrivalTime = current_time #if not getattr(point, "ArrivalTime", None) else point.ArrivalTime
        point.DepartureTime = current_time + agv_duration
        return point.DepartureTime

# -----------------
# Hauptfunktion
# -----------------

def generate_timing(solution: Solution, uavs: Dict[str, UAV], agvs: Dict[str, AGV],
                    distance_matrix: pd.DataFrame,
                    debug: bool = False) -> Solution:
    import logging
    # Start-Log mit UID
    try:
        logging.info(f"Timing start | solution_uid={getattr(solution,'solution_uid','?')} orders={len(getattr(solution,'order_assignments',{}) or {})} agvs={len(getattr(solution,'agv_routes',{}) or {})}")
    except Exception:
        pass

    # Initial EnergyRecords falls noch nicht vorhanden
    for agv_id, agv in agvs.items():
        if agv_id not in solution.AGV_energy_tracking or not solution.AGV_energy_tracking[agv_id]:
            log_agv_energy_event(solution, agv_id, 0.0, 0.0, agv.battery_level, agv.battery_level, "initial", None, None)
    for uav_id, uav in uavs.items():
        if uav_id not in solution.UAV_energy_tracking or not solution.UAV_energy_tracking[uav_id]:
            log_uav_energy_event(solution, uav_id, 0.0, 0.0, uav.battery_level, uav.battery_level, "initial", None, None)

    # OA-Index
    global _OA_INDEX
    _OA_INDEX = {str(oa.order.id): oa for oa in (solution.order_assignments or {}).values() if hasattr(oa, "order")}

    for agv_id, route in (solution.agv_routes or {}).items():
        if not route:
            continue
        agv = agvs.get(agv_id)
        if not agv:
            raise ValueError(f"AGV '{agv_id}' not found.")

        route[0].ArrivalTime = 0.0
        route[0].DepartureTime = 0.0
        current_time = 0.0

        # ersten Punkt bedienen
        current_time = _service_point(current_time, route[0], agv, agv_id, solution, uavs, agvs,
                                    distance_matrix, debug=debug)

        #fahrt von AGV von RoutePoint zu RoutePoint
        for i in range(len(route) - 1):
            prev, nxt = route[i], route[i + 1]
            traveltime = calculate_travel_time(distance_matrix, prev.Point, nxt.Point, agv.speed)
            current_time += traveltime
            nxt.ArrivalTime = current_time

            # UAVs werden nicht mehr während der AGV-Fahrt geladen; Idle-Charging erfolgt beim Start der nächsten Sequenz

            # AGV Akkuverbrauch erfassen
            last_ops_agv = solution.AGV_energy_tracking.get(agv_id, [])
            battery_before = last_ops_agv[-1].battery_level_end if last_ops_agv else agv.battery_level
            delta_energy = consume_agv_drive_energy(solution, agv, agv_id, traveltime)
            battery_after = battery_before - delta_energy
            log_agv_energy_event(solution, agv_id, current_time - traveltime, current_time, battery_before, battery_after, "drive", nxt, None)

            # Service am Zielpunkt
            current_time = _service_point(current_time, nxt, agv, agv_id, solution, uavs, agvs,
                                          distance_matrix, debug=debug)

    # Summary & anomaly scan
    try:
        import math, logging
        oa_map = getattr(solution, 'order_assignments', {}) or {}
        anomalies = {
            'delivery_before_pickup': [],
            'delivery_without_pickup': [],
            'pickup_missing': [],
        }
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
            "Timing end | solution_uid=%s pickups=%d deliveries=%d anomalies(del<pu=%d, del_wo_pu=%d, pu_missing=%d)",
            getattr(solution,'solution_uid','?'),
            sum(1 for oa in oa_map.values() if getattr(oa,'actual_pickup_time', math.nan)==getattr(oa,'actual_pickup_time', math.nan)),
            sum(1 for oa in oa_map.values() if getattr(oa,'actual_delivery_time', math.nan)==getattr(oa,'actual_delivery_time', math.nan)),
            len(anomalies['delivery_before_pickup']),
            len(anomalies['delivery_without_pickup']),
            len(anomalies['pickup_missing']),
        )
        # Optional detailed anomaly lists at debug level
        if debug:
            for k,v in anomalies.items():
                if v:
                    logging.debug(f"[Timing anomalies] {k}: {v}")
    except Exception:
        pass
    return solution

    # (Unreachable currently due to return; kept for reference)
    # return solution
