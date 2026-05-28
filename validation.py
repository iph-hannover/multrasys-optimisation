# validation_rules.py
from __future__ import annotations

from typing import Dict, List, Tuple, Iterable, Optional
from math import isnan

from models import (
    Solution, OrderAssignment, AGV, UAV, AnchorPoint, AGV_RoutePoint, UAV_Sequence
)

# =============================================================================
# Kleine Hilfsfunktionen für konsistente Fehlerbehandlung an Solution
# =============================================================================

def reset_solution_errors(solution: Solution) -> None:
    """Setzt die Validierungsfehlerliste der Solution zurück (leer)."""
    solution._validation_errors = []


def attach_errors(solution: Solution, errs: List[str]) -> None:
    """Hängt Fehlermeldungen an die Solution an (no-op bei leerer Liste)."""
    if not errs:
        return
    if solution._validation_errors is None:
        solution._validation_errors = []
    solution._validation_errors.extend(errs)

# =============================================================================
# Order-Constraints
# =============================================================================
def validate_agv_uav_assignment(solution: Solution, agvs: Dict[str, AGV]) -> List[str]:
    """
    Prüft, dass Aufträge mit uav_only (source oder sink) nur an AGVs mit zugewiesenen UAVs
    zugeordnet sind. UAV-lose AGVs dürfen nur Aufträge ohne uav_only-Anforderung bekommen.
    
    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    for oa in (solution.order_assignments or {}).values():
        if not isinstance(oa, OrderAssignment):
            continue
        order = oa.order
        if not order:
            continue
        order_id = order.id
        agv_id = oa.agv_id
        if not agv_id:
            errors.append(f"Order {order_id}: no AGV assigned")
            continue
        
        agv = agvs.get(str(agv_id))
        if not agv:
            errors.append(f"Order {order_id}: AGV {agv_id} not found")
            continue
        
        # Prüfe ob Auftrag UAV braucht
        try:
            source_uav = bool(order.source.uav_only)
            sink_uav = bool(order.sink.uav_only)
            needs_uav = source_uav or sink_uav
        except Exception:
            needs_uav = False
        
        # Prüfe ob AGV UAVs hat
        has_uav = bool(agv.assigned_uav_ids and len(agv.assigned_uav_ids) > 0)
        
        if needs_uav and not has_uav:
            errors.append(
                f"Order {order_id}: requires UAV (source_uav={source_uav}, sink_uav={sink_uav}) "
                f"but assigned to AGV {agv_id} without UAVs"
            )
    
    return errors


def validate_orders_have_start_and_end(solution: Solution) -> List[str]:
    """
    Prüft, dass für jede Order (OrderAssignment) sowohl ein Start- als auch
    ein Endzeitpunkt gesetzt ist:
      - actual_pickup_time
      - actual_delivery_time

    Zeiten dürfen nicht None/NaN sein und sollten numerisch interpretierbar sein.

    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    for oa in (solution.order_assignments or {}).values():
        if not isinstance(oa, OrderAssignment):
            continue
        order_id = oa.order.id
        tp = oa.actual_pickup_time
        td = oa.actual_delivery_time

        # Einzelne, gezielte Meldungen – eindeutige Diagnose
        if _is_missing_time(tp):
            errors.append(f"Order {order_id}: missing actual_pickup_time")
        if _is_missing_time(td):
            errors.append(f"Order {order_id}: missing actual_delivery_time")

        # Optional: Numerik prüfen, falls vorhanden
        if not _is_missing_time(tp):
            try:
                _ = float(tp)
            except Exception:
                errors.append(f"Order {order_id}: non-numeric actual_pickup_time (value={tp!r})")
        if not _is_missing_time(td):
            try:
                _ = float(td)
            except Exception:
                errors.append(f"Order {order_id}: non-numeric actual_delivery_time (value={td!r})")

    return errors

def validate_pickup_before_delivery(solution: Solution) -> List[str]:
    """
    Prüft für jede Order (über OrderAssignments), dass der Pickup-Zeitpunkt
    vor dem Delivery-Zeitpunkt liegt. Zeiten müssen vorhanden sein.

    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    for oa in (solution.order_assignments or {}).values():
        if not isinstance(oa, OrderAssignment):
            continue
        order_id = oa.order.id
        tp = oa.actual_pickup_time
        td = oa.actual_delivery_time

        # Zeiten müssen gesetzt sein
        if _is_missing_time(tp) or _is_missing_time(td):
            errors.append(f"Order {order_id}: missing pickup or delivery time (pickup={tp}, delivery={td})")
            continue

        try:
            tp_f = float(tp)
            td_f = float(td)
        except Exception:
            errors.append(f"Order {order_id}: pickup/delivery not numeric (pickup={tp!r}, delivery={td!r})")
            continue

        if td_f < tp_f:
            errors.append(
                f"Order {order_id}: delivery before pickup (pickup={tp_f:.3f}, delivery={td_f:.3f})"
            )

    return errors

# =============================================================================
# Struktur-Checks UAV-Sequenzen
# =============================================================================
def validate_UAV_Sequences(solution: Solution) -> List[str]:
    """
    Prüft, dass jede UAV_Sequence sowohl einen Anchor (seq.anchor) als auch
    eine Station (seq.station) gesetzt hat. Zusätzlich – falls verfügbar –
    wird geprüft, ob der Anchor in solution.anchor_points existiert.

    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    seqs = (solution.uav_sequences or {})
    for seq_id, seq in seqs.items():
        # Anchor vorhanden?
        anchor = seq.anchor
        if anchor is None or str(anchor) == '' or str(anchor).lower() == 'nan':
            errors.append(f"UAV_Sequence {seq_id}: missing anchor")
        else:
            # Existenz in anchor_points prüfen, wenn verfügbar
            aps = solution.anchor_points
            if isinstance(aps, dict) and str(anchor) not in {str(k) for k in aps.keys()}:
                errors.append(f"UAV_Sequence {seq_id}: unknown anchor '{anchor}' (not in solution.anchor_points)")

        # Station vorhanden?
        station = seq.station
        if station is None or str(station) == '' or str(station).lower() == 'nan':
            errors.append(f"UAV_Sequence {seq_id}: missing station")

    return errors

def validate_pickup_not_before_earliest(solution: Solution) -> List[str]:
    """
    Zusätzliche Restriktion: Der tatsächliche Pickup-Zeitpunkt jeder Order
    (OrderAssignment.actual_pickup_time) darf nicht VOR der frühestmöglichen
    Abholzeit der Order liegen (untere Grenze des Zeitfensters).

    Bedingung: actual_pickup_time >= order.time_window[0]

    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    for oa in (solution.order_assignments or {}).values():
        if not isinstance(oa, OrderAssignment):
            continue
        order = oa.order
        order_id = order.id
        tp = oa.actual_pickup_time
        # Zeitfenster extrahieren
        tw = order.time_window if order is not None else None
        earliest = None
        if isinstance(tw, (tuple, list)) and len(tw) >= 1:
            earliest = tw[0]

        # Musswerte vorhanden?
        if _is_missing_time(tp):
            errors.append(f"Order {order_id}: missing actual pickup time for earliest-window check (pickup={tp})")
            continue
        if _is_missing_time(earliest):
            errors.append(f"Order {order_id}: missing earliest time in time_window for pickup-window check (time_window={tw!r})")
            continue

        try:
            tp_f = float(tp)
            earliest_f = float(earliest)
        except Exception:
            errors.append(f"Order {order_id}: non-numeric pickup/earliest (pickup={tp!r}, earliest={earliest!r})")
            continue

        if tp_f < earliest_f:
            errors.append(
                f"Order {order_id}: pickup before earliest window (pickup={tp_f:.3f} < earliest={earliest_f:.3f})"
            )

    return errors

# =============================================================================
# Ressourcen-Zuweisungs-Validierung (Prüft OB zugewiesen wurde)
# =============================================================================

def validate_uav_sequences_have_fly_levels(solution: Solution) -> List[str]:
    """
    Prüft dass ALLE UAV-Sequenzen an Anchors ein zugewiesenes Fly-Level haben.
    
    Zweck:
        Nach resource_assignment.correct_uav_fly_levels() sollte jede Sequenz
        ein assigned_fly_level haben. Diese Funktion prüft ob die Zuweisung
        stattgefunden hat.
    
    NICHT verwechseln mit:
        - validate_uav_fly_levels(): Prüft Kapazitätsüberschreitungen (Sweep)
        - resource_assignment.correct_uav_fly_levels(): WEIST die Levels ZU
    
    Rückgabe:
        Liste von Fehlermeldungen für Sequenzen ohne Zuweisung (leer = OK)
    """
    errors = []
    
    for seq_id, seq in (solution.uav_sequences or {}).items():
        assigned_level = seq.assigned_fly_level
        
        if assigned_level is None or assigned_level == "":
            anchor_id = seq.anchor
            uav_id = seq.UAV_id
            errors.append(
                f"UAV-Sequenz {seq_id} (UAV={uav_id}, Anchor={anchor_id}): "
                f"Kein Fly-Level zugewiesen (assigned_fly_level fehlt)"
            )
    
    return errors


def validate_agv_routepoints_have_slots(solution: Solution) -> List[str]:
    """
    Prüft dass ALLE AGV-RoutePoints an Anchors einen zugewiesenen Slot haben.
    
    Zweck:
        Nach resource_assignment.correct_agv_slots() sollte jeder RoutePoint
        an einem Anchor einen assigned_agv_slot haben. Diese Funktion prüft
        ob die Zuweisung stattgefunden hat.
    
    NICHT verwechseln mit:
        - validate_anchor_agv_slots(): Prüft Kapazitätsüberschreitungen (Sweep)
        - resource_assignment.correct_agv_slots(): WEIST die Slots ZU
    
    Rückgabe:
        Liste von Fehlermeldungen für RoutePoints ohne Zuweisung (leer = OK)
    """
    errors = []
    
    for agv_id, route in (solution.agv_routes or {}).items():
        for rp in route:
            # Nur Anchors haben Slots
            if not rp.is_anchor:
                continue
            
            anchor_id = str(rp.Point)
            assigned_slot = rp.assigned_agv_slot
            
            if assigned_slot is None:
                errors.append(
                    f"AGV {agv_id} an Anchor {anchor_id}: "
                    f"Kein AGV-Slot zugewiesen (assigned_agv_slot fehlt)"
                )
    
    return errors


# =============================================================================
# UAV-Fly-Level-Kapazitätsprüfung (Sweep-Line Algorithmus)
# =============================================================================
def validate_uav_fly_levels(solution: Solution) -> List[str]:
    """
    Prüft via Sweep-Line ob die Fly-Level-KAPAZITÄT überschritten wird.
    
    Zweck:
        Zählt parallel aktive UAV-Sequenzen und prüft ob mehr Sequenzen
        gleichzeitig fliegen als Fly-Levels verfügbar sind.
    
    WICHTIG: Diese Funktion prüft NUR die Kapazität, NICHT ob Levels zugewiesen wurden!
    → Für Zuweisungs-Check siehe validate_uav_sequences_have_fly_levels()
    → Für Zuweisung siehe resource_assignment.correct_uav_fly_levels()
    
    Rückgabe:
        Fehlermeldungen bei Kapazitätsüberschreitung (leer = OK)
    """
    errors = []
    for anchor_id, anchor in (solution.anchor_points or {}).items():
        seqs = [seq for seq in (solution.uav_sequences or {}).values() if str(seq.anchor) == str(anchor_id)]
        seqs.sort(key=lambda s: s.StartTime)
        intervals = [(seq.StartTime, seq.EndTime, seq) for seq in seqs]
        time_points = sorted(set([t for s, e, _ in intervals for t in (s, e)]))
        for i in range(len(time_points)-1):
            t0, t1 = time_points[i], time_points[i+1]
            active_seqs = [seq for s, e, seq in intervals if s < t1 and e > t0]
            if len(active_seqs) > anchor.max_fly_levels:
                errors.append(f"Anchor {anchor_id}: {len(active_seqs)} UAV-Sequenzen aktiv im Zeitraum {t0}-{t1}, aber nur {anchor.max_fly_levels} Fly-Levels verfügbar.")
    return errors


# =============================================================================
# Hilfsfunktionen
# =============================================================================

def _is_missing_time(t: Optional[float]) -> bool:
    """
    Prüft robust, ob ein Zeitpunkt fehlt oder NaN ist.
    """
    if t is None:
        return True
    try:
        return isnan(float(t))
    except Exception:
        return True


def _sort_events(events: List[Tuple[float, int, str]]) -> None:
    """
    Sortiert Ereignisse In-Place stabil nach (time, delta), so dass
    bei exakt gleicher Zeit zuerst -1 (Freigabe) und dann +1 (Belegung) kommt.
    Dadurch werden Kapazitätspeaks nicht künstlich überschätzt.
    """
    events.sort(key=lambda e: (e[0], e[1]))


def _sweep_capacity(
    events: List[Tuple[float, int, str]],
    capacity: int,
    resource_label: str,
) -> List[str]:
    """
    Generische Sweep-Line-Validierung.
    events: Liste von (time, delta, tag), delta in {+1, -1}
    capacity: maximal zulässige gleichzeitige Belegungen
    resource_label: erläuternder Name für Fehlermeldungen

    Rückgabe: Liste von Fehlermeldungen (leer, wenn alles ok)
    """
    errors: List[str] = []
    _sort_events(events)
    load = 0
    for t, delta, tag in events:
        load += delta
        if load > capacity:
            errors.append(
                f"{resource_label} capacity exceeded at t={t:.3f}: load={load} > cap={capacity} (ctx={tag})"
            )
    return errors


# =============================================================================
# 1) AGV-Kapazität (Aufträge gleichzeitig „on AGV“)
# =============================================================================

def validate_agv_capacity(solution: Solution, agvs: Dict[str, AGV]) -> List[str]:
    errors: List[str] = []

    # Kapazitäten direkt auslesen
    cap_map: Dict[str, int] = {agv_id: agv.capacity for agv_id, agv in agvs.items()}

    # Events je AGV aufbauen
    events_by_agv: Dict[str, List[Tuple[float, int, str]]] = {k: [] for k in cap_map.keys()}

    for oa in (solution.order_assignments or {}).values():
        if not isinstance(oa, OrderAssignment):
            continue
        agv_id = oa.agv_id
        if agv_id not in cap_map:
            continue
        tp = oa.actual_pickup_time
        td = oa.actual_delivery_time
        # Für Kapazitätsprüfung: nur valide Intervalle berücksichtigen; keine Zeit-/Reihenfolge-Fehler melden
        if _is_missing_time(tp) or _is_missing_time(td):
            continue
        try:
            tp_f = float(tp)
            td_f = float(td)
        except Exception:
            continue
        if td_f < tp_f:
            # Ungültiges Intervall für Kapazitäts-Sweep – hier nicht prüfen
            continue
        tag = f"order={oa.order.id}"
        events_by_agv[agv_id].append((tp_f, +1, tag))
        events_by_agv[agv_id].append((td_f, -1, tag))

    # Sweep je AGV
    for agv_id, events in events_by_agv.items():
        if not events:
            continue
        cap = cap_map[agv_id]
        errors.extend(_sweep_capacity(events, cap, resource_label=f"AGV {agv_id} onboard"))

    return errors



# =============================================================================
# 2) AGV-Slots am Anchor (gleichzeitig an einem Anchor stehende AGVs)
# =============================================================================

def validate_anchor_agv_slots(solution: Solution, anchors: Dict[str, AnchorPoint]) -> List[str]:
    """
    Prüft je AnchorPoint, dass die Anzahl gleichzeitig anwesender AGVs
    die dort verfügbaren 'agv_slots' nicht überschreitet.

    Grundlage: Für jeden AGV_RoutePoint mit is_anchor=True gilt das Intervall
    [ArrivalTime, DepartureTime) als Slot-Belegung am zugehörigen Anchor.
    """
    errors: List[str] = []

    # Kapazitäten je Anchor
    cap_map: Dict[str, int] = {}
    for aid, a in anchors.items():
        cap = a.agv_slots  # Direkter Zugriff auf das Attribut
        if cap is None:
            errors.append(f"Anchor {aid} has no 'agv_slots'; skipping AGV slot check for this anchor.")
            continue
        try:
            cap_map[str(aid)] = int(cap)
        except Exception:
            errors.append(f"Anchor {aid} agv_slots not an int (value={cap!r}); skipping.")
            continue

    # Events je Anchor sammeln
    events_by_anchor: Dict[str, List[Tuple[float, int, str]]] = {k: [] for k in cap_map.keys()}

    for agv_id, route in (solution.agv_routes or {}).items():
        if not route:
            continue
        for rp in route:
            if not rp.is_anchor:  # Direkter Zugriff auf das Attribut
                continue
            anchor_id = rp.Point  # Direkter Zugriff auf das Attribut
            if anchor_id not in cap_map:
                # unbekannter Anchor → ignorieren
                continue

            arr = rp.ArrivalTime  # Direkter Zugriff auf das Attribut
            dep = rp.DepartureTime  # Direkter Zugriff auf das Attribut
            if _is_missing_time(arr) or _is_missing_time(dep):
                errors.append(f"Anchor {anchor_id}: missing Arrival/Departure for AGV {agv_id}")
                continue

            arr = float(arr)
            dep = float(dep)
            if dep < arr:
                errors.append(f"Anchor {anchor_id}: Departure before Arrival for AGV {agv_id} (arr={arr:.3f}, dep={dep:.3f})")
                continue

            tag = f"AGV={agv_id}"
            events_by_anchor[anchor_id].append((arr, +1, tag))
            events_by_anchor[anchor_id].append((dep, -1, tag))

    # Sweeps
    for anchor_id, events in events_by_anchor.items():
        if not events:
            continue
        cap = cap_map[anchor_id]
        errors.extend(_sweep_capacity(events, cap, resource_label=f"Anchor {anchor_id} AGV slots"))

    return errors


def validate_anchor_agv_slot_overlaps(solution: Solution, anchors: Dict[str, AnchorPoint]) -> List[str]:
    """
    Erweiterte Diagnose für AGV-Slot-Überlappungen an Anchors.

    Liefert für jede Zeitspanne, in der die Anzahl gleichzeitig anwesender AGVs
    (ArrivalTime <= t < DepartureTime) die agv_slots überschreitet, eine detaillierte
    Fehlermeldung inkl. Liste der beteiligten AGVs und dem konkreten Zeitintervall.

    Diese Funktion ergänzt validate_anchor_agv_slots (Sweep) um konkrete Overlap-Gruppen.
    """
    messages: List[str] = []
    for aid, anchor in anchors.items():
        cap = anchor.agv_slots
        if cap is None:
            # ohne definierte Kapazität keine Overlap-Diagnose
            continue
        # Alle RoutePoints für diesen Anchor sammeln
        intervals: List[Tuple[float, float, str]] = []  # (start, end, agv_id)
        for agv_id, route in (solution.agv_routes or {}).items():
            if not route:
                continue
            for rp in route:
                if not rp.is_anchor:
                    continue
                if str(rp.Point) != str(aid):
                    continue
                st = rp.ArrivalTime
                et = rp.DepartureTime
                if _is_missing_time(st) or _is_missing_time(et):
                    continue  # Basischeck macht das schon; hier Fokus auf Overlaps
                try:
                    st_f = float(st); et_f = float(et)
                except Exception:
                    continue
                if et_f < st_f:
                    continue
                intervals.append((st_f, et_f, agv_id))

        if not intervals:
            continue
        # Sweep mit Events und gleichzeitiger Tracking-Liste
        events: List[Tuple[float, int, str]] = []  # time, delta, agv_id
        for st, et, agv_id in intervals:
            events.append((st, +1, agv_id))
            events.append((et, -1, agv_id))
        events.sort(key=lambda e: (e[0], e[1]))

        active: Dict[str, float] = {}  # agv_id -> start_time aktiv
        last_time: Optional[float] = None
        for t, delta, agv_id in events:
            # Vor dem Zustandswechsel prüfen, ob die bis hier aktive Gruppe Überlast war
            if last_time is not None and t > last_time:
                load = len(active)
                if load > cap:
                    # Detailmeldung mit Intervall und beteiligten AGVs
                    agvs_list = ', '.join(sorted(active.keys()))
                    messages.append(
                        f"Anchor {aid}: capacity {cap} exceeded ({load}) in interval [{last_time:.3f}, {t:.3f}) by AGVs: {agvs_list}"
                    )
            # Zustand aktualisieren
            if delta == +1:
                active[agv_id] = t
            else:
                active.pop(agv_id, None)
            last_time = t
        # Kein Bedarf für trailing Intervall (Endpunkte ohne Länge ignoriert)
    return messages


# =============================================================================
# 3) UAV-Fluglevels am Anchor (gleichzeitig fliegende UAVs ab einem Anchor)
# =============================================================================

def validate_anchor_fly_levels(solution: Solution, anchors: Dict[str, AnchorPoint]) -> List[str]:
    """
    Prüft je AnchorPoint, dass die Anzahl gleichzeitig fliegender UAV-Sequenzen,
    die diesem Anchor zugeordnet sind, die verfügbaren 'max_fly_levels' nicht überschreitet.

    Grundlage: Jede UAV_Sequence mit anchor_id == Anchor.id belegt im Intervall
    [StartTime, EndTime) einen Fluglevel an diesem Anchor.
    """
    errors: List[str] = []

    # Kapazität je Anchor
    cap_map: Dict[str, int] = {}
    for aid, a in anchors.items():
        cap = a.max_fly_levels  # Direkter Zugriff auf das Attribut
        if cap is None:
            errors.append(f"Anchor {aid} has no 'max_fly_levels'; skipping fly-level check for this anchor.")
            continue
        try:
            cap_map[str(aid)] = int(cap)
        except Exception:
            errors.append(f"Anchor {aid} max_fly_levels not an int (value={cap!r}); skipping.")
            continue

    # Events je Anchor
    events_by_anchor: Dict[str, List[Tuple[float, int, str]]] = {k: [] for k in cap_map.keys()}

    for seq_id, seq in (solution.uav_sequences or {}).items():
        anchor_id = str(seq.anchor)  # Direkter Zugriff auf das Attribut
        if anchor_id not in cap_map:
            continue

        st = seq.StartTime  # Direkter Zugriff auf das Attribut
        et = seq.EndTime    # Direkter Zugriff auf das Attribut
        if _is_missing_time(st) or _is_missing_time(et):
            errors.append(f"Anchor {anchor_id}: missing Start/End for UAV sequence {seq_id}")
            continue

        st = float(st)
        et = float(et)
        if et < st:
            errors.append(f"Anchor {anchor_id}: End before Start for UAV sequence {seq_id} (start={st:.3f}, end={et:.3f})")
            continue

        tag = f"SEQ={seq_id}, UAV={seq.UAV_id}"  # Direkter Zugriff auf das Attribut
        events_by_anchor[anchor_id].append((st, +1, tag))
        events_by_anchor[anchor_id].append((et, -1, tag))

    # Sweeps
    for anchor_id, events in events_by_anchor.items():
        if not events:
            continue
        cap = cap_map[anchor_id]
        errors.extend(_sweep_capacity(events, cap, resource_label=f"Anchor {anchor_id} fly levels"))

    return errors


# =============================================================================
# Gesamtvalidierung
# =============================================================================

def validate_uav_sequences_within_agv_anchor_stay(solution: Solution) -> List[str]:
    """
    Validiert die zeitliche Synchronität zwischen UAV-Sequenzen und AGV-Aufenthalt am Anchor.
    
    Zweck:
        Stellt sicher, dass UAVs nur dann fliegen, wenn ihr AGV tatsächlich am Anchor anwesend ist.
        Dies verhindert Inkonsistenzen im Gantt-Chart, bei denen UAV-Aktivitäten außerhalb des
        AGV-Aufenthaltszeitraums angezeigt werden.
    
    Kontext:
        Diese Validierung erfolgt NACH dem Timing (generate_timing) und prüft die Konsistenz
        zwischen AGV-RoutePoints und zugehörigen UAV-Sequenzen. Sie ergänzt die Funktion
        validate_routepoint_timing_alignment(), welche nur die Dauern prüft, nicht aber die
        absoluten Zeitpunkte.
    
    Validierungslogik:
        Für jeden AGV-RoutePoint mit is_anchor=True:
        1. Extrahiere AGV-Aufenthaltszeitraum [ArrivalTime, DepartureTime]
        2. Für jede zugeordnete UAV-Sequenz:
           - Prüfe: seq.StartTime >= rp.ArrivalTime - EPS
             (UAV darf nicht vor AGV-Ankunft starten)
           - Prüfe: seq.EndTime <= rp.DepartureTime + EPS
             (UAV muss vor AGV-Abfahrt fertig sein)
    
    Parameter:
        solution: Die zu validierende Lösung mit agv_routes und uav_sequences
    
    Rückgabe:
        Liste von Fehlermeldungen mit präzisen Zeitangaben (leer = valide)
        Beispiel: "UAV UAV1 sequence S001 at anchor A1 (AGV AGV1): 
                   UAV starts too early (seq_start=5.000000 < agv_arrival=10.000000)"
    
    Toleranz:
        EPS = 1e-6 (numerische Toleranz für Fließkomma-Vergleiche)
    
    Integration:
        Wird automatisch in validate_solution() aufgerufen (Schritt e7)
    """
    errors: List[str] = []
    EPS = 1e-6
    
    agv_routes = solution.agv_routes or {}
    uav_sequences = solution.uav_sequences or {}
    
    for agv_id, route in agv_routes.items():
        if not route:
            continue
        for rp in route:
            # Nur Anchors prüfen
            if not rp.is_anchor:
                continue
            
            # RoutePoint Zeiten
            arr = rp.ArrivalTime
            dep = rp.DepartureTime
            point_id = rp.Point
            
            if _is_missing_time(arr) or _is_missing_time(dep):
                errors.append(
                    f"AGV {agv_id} at anchor {point_id}: missing Arrival/Departure for UAV sync check"
                )
                continue
            
            try:
                arr_f = float(arr)
                dep_f = float(dep)
            except Exception:
                errors.append(
                    f"AGV {agv_id} at anchor {point_id}: non-numeric Arrival/Departure"
                )
                continue
            
            # Alle UAV-Sequenzen an diesem Anchor prüfen
            seq_ids = rp.UAV_Sequence_ids or []
            for sid in seq_ids:
                seq = uav_sequences.get(sid)
                if not seq:
                    continue
                
                # Nur Sequenzen betrachten, die zu diesem Anchor gehören
                if str(seq.anchor) != str(point_id):
                    continue
                
                # Sequenz-Zeiten
                seq_start = seq.StartTime
                seq_end = seq.EndTime
                uav_id = seq.UAV_id
                
                if _is_missing_time(seq_start) or _is_missing_time(seq_end):
                    errors.append(
                        f"UAV {uav_id} sequence {sid} at anchor {point_id}: missing StartTime/EndTime"
                    )
                    continue
                
                try:
                    seq_start_f = float(seq_start)
                    seq_end_f = float(seq_end)
                except Exception:
                    errors.append(
                        f"UAV {uav_id} sequence {sid} at anchor {point_id}: non-numeric StartTime/EndTime"
                    )
                    continue
                
                # Prüfe ob UAV-Sequenz innerhalb des AGV-Aufenthalts liegt
                if seq_start_f < arr_f - EPS:
                    errors.append(
                        f"UAV {uav_id} sequence {sid} at anchor {point_id} (AGV {agv_id}): "
                        f"UAV starts too early (seq_start={seq_start_f:.6f} < agv_arrival={arr_f:.6f})"
                    )
                
                if seq_end_f > dep_f + EPS:
                    errors.append(
                        f"UAV {uav_id} sequence {sid} at anchor {point_id} (AGV {agv_id}): "
                        f"UAV ends too late (seq_end={seq_end_f:.6f} > agv_departure={dep_f:.6f})"
                    )
    
    return errors


def validate_routepoint_timing_alignment(solution: Solution) -> List[str]:
    """
        Prüfung der Timing-Konsistenz zwischen Aufenthaltsdauer eines RoutePoints und zugehörigen Sequenzen.

        Regeln:
        - Anchor-Routepunkt (is_anchor=True): Für jeden UAV werden die Dauern seiner UAV_Sequences an
            diesem Anchor (EndTime-StartTime, nur wenn anchor-ID übereinstimmt) SEQUENTIELL addiert.
            Zusätzlich wird ggf. Wartezeit vor der ersten UAV-Sequenz berücksichtigt: max(0, first_seq_start - ArrivalTime).
            Die erforderliche Mindestaufenthaltsdauer ist das Maximum dieser per-UAV Summen.
            Bedingung: (Departure-Arrival) >= required_anchor - EPS.
            Parallelität verschiedener UAVs verlängert den Aufenthalt nicht; nur das längste UAV-Kettenpaket zählt.
        - Station-Routepunkt (is_anchor=False): Aufenthaltsdauer darf länger sein als die Summe aller AGV_Sequences
            (z. B. Warten bis frühester Start). Bedingung: (Departure-Arrival) >= sum(AGV-Sequenzen) - EPS.

        Meldet Fehler falls Bedingungen verfehlt (Anchor: Aufenthalt zu kurz; Station: Aufenthalt abweichend).
        Toleranz EPS = 1e-6.
    """
    errors: List[str] = []
    EPS = 1e-6

    agv_routes = solution.agv_routes or {}
    for agv_id, route in agv_routes.items():
        if not route:
            continue
        for rp in route:
            # Zeiten extrahieren
            arr = rp.ArrivalTime
            dep = rp.DepartureTime
            if _is_missing_time(arr) or _is_missing_time(dep):
                errors.append(f"AGV {agv_id} at point {rp.Point}: missing Arrival/Departure for timing alignment check")
                continue
            try:
                arr_f = float(arr); dep_f = float(dep)
            except Exception:
                errors.append(f"AGV {agv_id} at point {rp.Point}: non-numeric Arrival/Departure for timing alignment check (arr={arr!r}, dep={dep!r})")
                continue
            if dep_f < arr_f:
                # Grundcheck meldet dies bereits; hier nicht doppelt
                continue

            is_anchor = bool(rp.is_anchor)
            required_sum = 0.0
            if is_anchor:
                # Per-UAV Summen bilden und Maximum ermitteln
                per_uav_sums: Dict[str, float] = {}
                seq_ids = rp.UAV_Sequence_ids or []
                uav_seq_map = solution.uav_sequences or {}
                # Zwischenablage pro UAV für frühesten Start an diesem Anchor
                per_uav_earliest_start: Dict[str, float] = {}
                for sid in seq_ids:
                    seq = uav_seq_map.get(sid)
                    if not seq:
                        continue
                    if str(seq.anchor) != str(rp.Point):
                        continue
                    st = seq.StartTime
                    et = seq.EndTime
                    if _is_missing_time(st) or _is_missing_time(et):
                        continue
                    try:
                        st_f = float(st); et_f = float(et)
                    except Exception:
                        continue
                    if et_f < st_f:
                        continue
                    uav_id = seq.UAV_id
                    if uav_id is None:
                        continue
                    per_uav_sums[uav_id] = per_uav_sums.get(uav_id, 0.0) + (et_f - st_f)
                    # earliest start per UAV
                    if uav_id not in per_uav_earliest_start:
                        per_uav_earliest_start[uav_id] = st_f
                    else:
                        per_uav_earliest_start[uav_id] = min(per_uav_earliest_start[uav_id], st_f)
                # Wartezeit pro UAV vor erster Sequenz (falls Start nach Arrival)
                arr_f = arr_f  # already computed
                for uav_id, earliest in list(per_uav_earliest_start.items()):
                    wait = max(0.0, earliest - arr_f)
                    per_uav_sums[uav_id] = per_uav_sums.get(uav_id, 0.0) + wait
                required_anchor = max(per_uav_sums.values()) if per_uav_sums else 0.0
                stay = dep_f - arr_f
                if stay + EPS < required_anchor:
                    errors.append(
                        f"Anchor {rp.Point} (AGV {agv_id}) stay too short: stay={stay:.6f} < required_max_chain={required_anchor:.6f}"
                    )
            else:
                # Station: Summe aller AGV-Sequenzen muss exakt passen
                seq_ids = rp.AGV_Sequence_ids or []
                agv_seq_map = solution.agv_sequences or {}
                agv_sum = 0.0
                for sid in seq_ids:
                    seq = agv_seq_map.get(sid)
                    if not seq:
                        continue
                    st = seq.StartTime
                    et = seq.EndTime
                    if _is_missing_time(st) or _is_missing_time(et):
                        continue
                    try:
                        st_f = float(st); et_f = float(et)
                    except Exception:
                        continue
                    if et_f >= st_f:
                        agv_sum += (et_f - st_f)
                stay = dep_f - arr_f
                if stay + EPS < agv_sum:
                    errors.append(
                        f"Station {rp.Point} (AGV {agv_id}) stay too short: stay={stay:.6f} < required_sum={agv_sum:.6f}"
                    )

    return errors


# =============================================================================
# Energierestriktionen (R13-R16)
# =============================================================================

# HINWEIS: Diese Validierungen prüfen Energiebedingungen, die bereits während
# der Timing-Generierung (timing.py) durch das Energy-Tracking durchgesetzt werden.
# Die Funktionen dienen als zusätzliche Sicherheitsprüfung und zur Verifizierung
# der Lösungsqualität.

def validate_uav_battery_capacity(solution: Solution, uavs: Dict[str, UAV]) -> List[str]:
    """
    (R13) UAV-Batteriekapazität: Prüft dass der Batterieladestand nie negativ wird
    oder die Kapazität überschreitet.
    
    Bedingung: 0 ≤ B_u(t) ≤ B_u^max    ∀u ∈ U, t ∈ [0, C_max]
    
    HINWEIS: Diese Restriktion wird bereits in timing.py durch log_uav_energy_event()
    und die Energy-Tracking-Logik durchgesetzt. Diese Funktion dient als zusätzliche
    Verifikation der generierten Lösung.
    
    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    
    for uav_id, records in (solution.UAV_energy_tracking or {}).items():
        uav = uavs.get(str(uav_id))
        if not uav:
            continue
        
        max_capacity = uav.battery_capacity
        
        for idx, rec in enumerate(records or []):
            # Prüfe Start-Batteriestand
            level_start = rec.battery_level_start
            if level_start is not None:
                try:
                    level_start_f = float(level_start)
                    if level_start_f < 0.0:
                        errors.append(
                            f"UAV {uav_id}: Negative battery level at record {idx} start "
                            f"(time={rec.start_time:.3f}, level={level_start_f:.3f} Ah)"
                        )
                    if level_start_f > max_capacity:
                        errors.append(
                            f"UAV {uav_id}: Battery exceeds capacity at record {idx} start "
                            f"(time={rec.start_time:.3f}, level={level_start_f:.3f} > max={max_capacity:.3f} Ah)"
                        )
                except (ValueError, TypeError):
                    pass
            
            # Prüfe End-Batteriestand
            level_end = rec.battery_level_end
            if level_end is not None:
                try:
                    level_end_f = float(level_end)
                    if level_end_f < 0.0:
                        errors.append(
                            f"UAV {uav_id}: Negative battery level at record {idx} end "
                            f"(time={rec.end_time:.3f}, level={level_end_f:.3f} Ah)"
                        )
                    if level_end_f > max_capacity:
                        errors.append(
                            f"UAV {uav_id}: Battery exceeds capacity at record {idx} end "
                            f"(time={rec.end_time:.3f}, level={level_end_f:.3f} > max={max_capacity:.3f} Ah)"
                        )
                except (ValueError, TypeError):
                    pass
    
    return errors


def validate_uav_minimum_battery_level(solution: Solution, uavs: Dict[str, UAV]) -> List[str]:
    """
    (R14) UAV-Minimalbatteriestand: Prüft dass der Batterieladestand nie unter
    das definierte Minimum fällt.
    
    Bedingung: B_u(t) ≥ B_u^min    ∀u ∈ U, t ∈ [0, C_max]
    
    HINWEIS: Diese Restriktion sollte bereits in timing.py durch UAV.check_battery_level()
    durchgesetzt werden. Diese Funktion dient als zusätzliche Verifikation.
    
    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    
    for uav_id, records in (solution.UAV_energy_tracking or {}).items():
        uav = uavs.get(str(uav_id))
        if not uav:
            continue
        
        min_level = uav.min_battery_level
        
        for idx, rec in enumerate(records or []):
            # Prüfe End-Batteriestand (kritischster Punkt nach Verbrauch)
            level_end = rec.battery_level_end
            if level_end is not None:
                try:
                    level_end_f = float(level_end)
                    if level_end_f < min_level:
                        errors.append(
                            f"UAV {uav_id}: Battery below minimum at record {idx} "
                            f"(time={rec.end_time:.3f}, level={level_end_f:.3f} < min={min_level:.3f} Ah)"
                        )
                except (ValueError, TypeError):
                    pass
    
    return errors


def validate_agv_battery_capacity(solution: Solution, agvs: Dict[str, AGV]) -> List[str]:
    """
    (R15) AGV-Batteriekapazität: Prüft dass der Batterieladestand nie negativ wird
    oder die Kapazität überschreitet.
    
    Bedingung: 0 ≤ B_a(t) ≤ B_a^max    ∀a ∈ A, t ∈ [0, C_max]
    
    HINWEIS: Diese Restriktion wird bereits in timing.py durch log_agv_energy_event()
    und die Energy-Tracking-Logik durchgesetzt. Diese Funktion dient als zusätzliche
    Verifikation der generierten Lösung.
    
    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    
    for agv_id, records in (solution.AGV_energy_tracking or {}).items():
        agv = agvs.get(str(agv_id))
        if not agv:
            continue
        
        max_capacity = agv.battery_capacity
        
        for idx, rec in enumerate(records or []):
            # Prüfe Start-Batteriestand
            level_start = rec.battery_level_start
            if level_start is not None:
                try:
                    level_start_f = float(level_start)
                    if level_start_f < 0.0:
                        errors.append(
                            f"AGV {agv_id}: Negative battery level at record {idx} start "
                            f"(time={rec.start_time:.3f}, level={level_start_f:.3f} Ah)"
                        )
                    if level_start_f > max_capacity:
                        errors.append(
                            f"AGV {agv_id}: Battery exceeds capacity at record {idx} start "
                            f"(time={rec.start_time:.3f}, level={level_start_f:.3f} > max={max_capacity:.3f} Ah)"
                        )
                except (ValueError, TypeError):
                    pass
            
            # Prüfe End-Batteriestand
            level_end = rec.battery_level_end
            if level_end is not None:
                try:
                    level_end_f = float(level_end)
                    if level_end_f < 0.0:
                        errors.append(
                            f"AGV {agv_id}: Negative battery level at record {idx} end "
                            f"(time={rec.end_time:.3f}, level={level_end_f:.3f} Ah)"
                        )
                    if level_end_f > max_capacity:
                        errors.append(
                            f"AGV {agv_id}: Battery exceeds capacity at record {idx} end "
                            f"(time={rec.end_time:.3f}, level={level_end_f:.3f} > max={max_capacity:.3f} Ah)"
                        )
                except (ValueError, TypeError):
                    pass
    
    return errors


def validate_inductive_uav_charging(solution: Solution, agvs: Dict[str, AGV], uavs: Dict[str, UAV]) -> List[str]:
    """
    (R16) Induktive UAV-Ladung: Prüft dass die induktive Ladung der UAVs korrekt
    vom AGV-Batteriestand abgezogen wird.
    
    Bedingung:
    - UAV-Ladung während AGV-Aufenthalt am Anchor
    - AGV-Batteriestand reduziert um geladene UAV-Energie
    
    HINWEIS: Diese Restriktion wird bereits in timing.py durch apply_induction_charging()
    und das Energy-Tracking durchgesetzt. Diese Funktion dient als Konsistenzprüfung
    zwischen AGV- und UAV-Energy-Records.
    
    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    
    # Sammle alle UAV-Idle-Charging-Events
    uav_charging_events: List[Tuple[str, float, float, float]] = []  # (uav_id, start_time, end_time, energy_charged)
    
    for uav_id, records in (solution.UAV_energy_tracking or {}).items():
        for rec in records or []:
            reason = str(rec.reason).lower()
            if 'idle charging' in reason or 'charging' in reason:
                try:
                    start_time = float(rec.start_time)
                    end_time = float(rec.end_time)
                    level_start = float(rec.battery_level_start)
                    level_end = float(rec.battery_level_end)
                    energy_charged = max(0.0, level_end - level_start)
                    
                    if energy_charged > 0.0:
                        uav_charging_events.append((uav_id, start_time, end_time, energy_charged))
                except (ValueError, TypeError):
                    pass
    
    # Sammle alle AGV-Induction-Supply-Events
    agv_supply_events: List[Tuple[str, float, float, float]] = []  # (agv_id, start_time, end_time, energy_supplied)
    
    for agv_id, records in (solution.AGV_energy_tracking or {}).items():
        for rec in records or []:
            reason = str(rec.reason).lower()
            if 'induction' in reason or 'supply' in reason:
                try:
                    start_time = float(rec.start_time)
                    end_time = float(rec.end_time)
                    level_start = float(rec.battery_level_start)
                    level_end = float(rec.battery_level_end)
                    energy_supplied = max(0.0, level_start - level_end)
                    
                    if energy_supplied > 0.0:
                        agv_supply_events.append((agv_id, start_time, end_time, energy_supplied))
                except (ValueError, TypeError):
                    pass
    
    # Prüfe Bilanz: Gesamte UAV-Ladung sollte ~ gesamte AGV-Abgabe sein (mit Toleranz)
    total_uav_charged = sum(e[3] for e in uav_charging_events)
    total_agv_supplied = sum(e[3] for e in agv_supply_events)
    
    tolerance = 0.01 * max(total_uav_charged, total_agv_supplied, 1.0)  # 1% Toleranz
    
    if abs(total_uav_charged - total_agv_supplied) > tolerance:
        errors.append(
            f"Inductive charging imbalance: UAV charged {total_uav_charged:.3f} Ah, "
            f"AGV supplied {total_agv_supplied:.3f} Ah (diff={abs(total_uav_charged - total_agv_supplied):.3f} Ah)"
        )
    
    return errors


# =============================================================================
# Strukturelle Restriktionen
# =============================================================================

def validate_agv_route_start_position(solution: Solution, agvs: Dict[str, AGV]) -> List[str]:
    """
    (R20) Routen-Startpunkt: Prüft dass jede AGV-Route an der definierten
    Startposition des AGVs beginnt.
    
    Bedingung: l_1^a = start_position(a)    ∀a ∈ A
    
    HINWEIS: Diese Restriktion wird bereits in solution_generator.py durch
    initialize_agv_start_points() durchgesetzt. Diese Funktion dient als
    Verifikation der generierten Lösung.
    
    Rückgabe: Liste von Fehlermeldungen (leer = valide)
    """
    errors: List[str] = []
    
    for agv_id, agv in (agvs or {}).items():
        expected_start = str(agv.start_position)
        if not expected_start:
            continue
        
        route = (solution.agv_routes or {}).get(str(agv_id))
        if not route or len(route) == 0:
            errors.append(f"AGV {agv_id}: Empty route (expected start at {expected_start})")
            continue
        
        first_point = route[0]
        actual_start = str(first_point.Point)
        
        if actual_start != expected_start:
            errors.append(
                f"AGV {agv_id}: Route does not start at start_position "
                f"(expected={expected_start}, actual={actual_start})"
            )
    
    return errors


def validate_solution(
    solution: Solution,
    *,
    agvs: Dict[str, AGV],
    uavs: Optional[Dict[str, UAV]] = None,
    anchors: Optional[Dict[str, AnchorPoint]] = None,
) -> List[str]:
    """
    Finale, redundante Validierung einer Lösung.

    Dieser Check ist bewusst streng und deckt zentrale Modell-Constraints ab.
    Er sammelt alle erkannten Probleme in einer Liste (leer = valide):

    Schritte (in dieser Reihenfolge):
      0) Order-Grundbedingungen
         - Pickup nicht vor dem frühesten Zeitfenster (pickup >= time_window[0])
         - Delivery nicht vor Pickup (delivery >= pickup)
      1) AGV-Kapazität
         - Max. parallel „on AGV“ je Fahrzeug (Sweep über Pickup/Delivery-Intervalle)
      2) Anchor-AGV-Slots
         - Max. gleichzeitige AGVs pro Anchor anhand [Arrival, Departure)
      3) UAV-Fly-Levels
         - Initiale Zuweisung der Ebenen, Validierung und ggf. automatische Korrektur

    Hinweis: Es ist beabsichtigt, dass sich einzelne Checks thematisch überlappen
    (bewusste Redundanz), um Fehler möglichst früh und klar zu melden.
    """
    errors: List[str] = []
    # Fehlerliste der Solution zu Beginn zurücksetzen, anschließend schrittweise befüllen
    reset_solution_errors(solution)

    # Grundsätzliche Existenzchecks (sanity)
    if solution is None:
        return ["Solution is None"]
    if solution.agv_routes is None:
        errors.append("Solution.agv_routes missing")
    if solution.uav_sequences is None:
        errors.append("Solution.uav_sequences missing")
    if solution.order_assignments is None:
        errors.append("Solution.order_assignments missing")

    # =========================================================================
    # WICHTIG: Ressourcen-Zuweisung erfolgt VORHER in algorithm.finalize_solution()
    # via resource_assignment.correct_uav_fly_levels() / correct_agv_slots()
    # 
    # Hier nur noch Validierung:
    #   1. Prüfe OB Ressourcen zugewiesen wurden (assigned_fly_level / assigned_agv_slot)
    #   2. Prüfe Kapazitätsüberschreitungen (Sweep-Line)
    # =========================================================================
    
    # =========================================================================
    # RESSOURCEN-ZUWEISUNG VALIDIERUNG
    # =========================================================================
    # 1) UAV Fly-Levels: Prüfe OB zugewiesen + Kapazität nicht überschritten
    e_fly_level_assignment = validate_uav_sequences_have_fly_levels(solution)
    errors.extend(e_fly_level_assignment)
    attach_errors(solution, e_fly_level_assignment)
    
    e_fly_level_capacity = validate_anchor_fly_levels(solution, anchors)
    errors.extend(e_fly_level_capacity)
    attach_errors(solution, e_fly_level_capacity)

    # 2) AGV Slots: Prüfe OB zugewiesen + Kapazität nicht überschritten
    e_agv_slot_assignment = validate_agv_routepoints_have_slots(solution)
    errors.extend(e_agv_slot_assignment)
    attach_errors(solution, e_agv_slot_assignment)
    
    e_agv_slot_capacity = validate_anchor_agv_slot_overlaps(solution, anchors)
    errors.extend(e_agv_slot_capacity)
    attach_errors(solution, e_agv_slot_capacity)
    
    
    # 0) Struktur- und Order-Grundbedingungen
    e0 = validate_orders_have_start_and_end(solution)
    errors.extend(e0); attach_errors(solution, e0)
    e1 = validate_UAV_Sequences(solution)
    errors.extend(e1); attach_errors(solution, e1)
    e2 = validate_pickup_not_before_earliest(solution)
    errors.extend(e2); attach_errors(solution, e2)
    e3 = validate_pickup_before_delivery(solution)
    errors.extend(e3); attach_errors(solution, e3)
    
    # 0b) AGV-UAV-Zuordnung: UAV-only-Aufträge nur an AGVs mit UAVs
    e_uav_assign = validate_agv_uav_assignment(solution, agvs)
    errors.extend(e_uav_assign); attach_errors(solution, e_uav_assign)

    # =========================================================================
    # KAPAZITÄTS-VALIDIERUNG
    # =========================================================================
    # 3) AGV-Kapazität: Max. parallele Orders auf AGV
    e_agv_capacity = validate_agv_capacity(solution, agvs)
    errors.extend(e_agv_capacity)
    attach_errors(solution, e_agv_capacity)
    
    # =========================================================================
    # TIMING-KONSISTENZ
    # =========================================================================
    # 4) RoutePoint-Timing: Aufenthalt >= Sequenz-Dauern
    e_routepoint_timing = validate_routepoint_timing_alignment(solution)
    errors.extend(e_routepoint_timing)
    attach_errors(solution, e_routepoint_timing)
    
    # 5) UAV-AGV-Synchronität: UAV nur während AGV-Aufenthalt
    e_uav_agv_sync = validate_uav_sequences_within_agv_anchor_stay(solution)
    errors.extend(e_uav_agv_sync)
    attach_errors(solution, e_uav_agv_sync)
    
    # =========================================================================
    # ENERGIERESTRIKTIONEN (R13-R16)
    # =========================================================================
    # Hinweis: Diese werden bereits durch timing.py durchgesetzt, dienen aber
    # als zusätzliche Verifikation der Lösungsqualität
    
    if uavs:
        # R13: UAV-Batteriekapazität
        e_uav_battery = validate_uav_battery_capacity(solution, uavs)
        errors.extend(e_uav_battery)
        attach_errors(solution, e_uav_battery)
        
        # R14: UAV-Minimalbatteriestand
        e_uav_min = validate_uav_minimum_battery_level(solution, uavs)
        errors.extend(e_uav_min)
        attach_errors(solution, e_uav_min)
    
    # R15: AGV-Batteriekapazität
    e_agv_battery = validate_agv_battery_capacity(solution, agvs)
    errors.extend(e_agv_battery)
    attach_errors(solution, e_agv_battery)
    
    # R16: Induktive UAV-Ladung
    if uavs:
        e_induction = validate_inductive_uav_charging(solution, agvs, uavs)
        errors.extend(e_induction)
        attach_errors(solution, e_induction)
    
    # =========================================================================
    # STRUKTURELLE RESTRIKTIONEN
    # =========================================================================
    # R20: Routen-Startpunkt
    e_start_pos = validate_agv_route_start_position(solution, agvs)
    errors.extend(e_start_pos)
    attach_errors(solution, e_start_pos)
    
    
    # Kompatibilität: auch die Fehlerliste zurückgeben
    return errors

