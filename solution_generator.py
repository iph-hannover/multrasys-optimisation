#### Lösung mit shuffle of Orders, nearest_Anker und kapazitätsbewusste Startlösungen (18.08.2025) ####
# solution_generation.py
from __future__ import annotations
import random
from collections import defaultdict
from typing import Dict, List, Tuple, Optional, Iterable, Set, NamedTuple
from models import (
    Solution, Order, AGV, UAV, AnchorPoint, Station,
    UAV_Sequence, AGV_Sequence, AGV_RoutePoint, OrderAssignment
)

import logging
logger = logging.getLogger(__name__)



# =============================================================================
# Anchor-Auswahl (neu)
# =============================================================================

def initialize_agv_start_points(
    agv_routes: Dict[str, List[AGV_RoutePoint]],
    agvs: Dict[int, AGV],
    anchor_points: Dict[str, AnchorPoint],
    stations: Dict[str, Station],
    *,
    ensure_at_head: bool = False,
) -> None:
    """
    Fügt für jedes AGV einen initialen RoutePoint basierend auf `AGV.start_position` hinzu.

    Regeln:
    - Wenn `start_position` einem Anchor entspricht → `is_anchor=True`, `max_fly_levels` aus AnchorPoint.
    - Wenn `start_position` einer Station entspricht → `is_anchor=False`, `max_fly_levels=None`.
    - Listenfelder werden leer initialisiert; Zeiten auf 0.0 gesetzt.

    Hebt einen ValueError aus, wenn die Startposition weder als Anchor noch als Station existiert.
    """
    for agv_id, agv in agvs.items():
        start_pos = str(agv.start_position or "").strip()
        if not start_pos:
            raise ValueError(f"AGV '{agv_id}' hat keine gültige start_position.")

        # Build start route point
        if start_pos in anchor_points:
            ap = anchor_points[start_pos]
            rp_base = AGV_RoutePoint(
                Point=start_pos,
                is_anchor=True,
                assigned_orders=[],
                UAV_Sequence_ids=[],
                AGV_Sequence_ids=[],
                ArrivalTime=0.0,
                DepartureTime=0.0,
                max_fly_levels=ap.max_fly_levels or 0,
                agv_slots=ap.agv_slots or 0,
                assigned_agv_slot=None,  # Wird später zugewiesen
            )
        elif start_pos in stations:
            rp_base = AGV_RoutePoint(
                Point=start_pos,
                is_anchor=False,
                assigned_orders=[],
                UAV_Sequence_ids=[],
                AGV_Sequence_ids=[],
                ArrivalTime=0.0,
                DepartureTime=0.0,
                max_fly_levels=None,
                agv_slots=0,
                assigned_agv_slot=None,
            )
        else:
            raise ValueError(
                f"AGV '{agv_id}' start_position='{start_pos}' ist weder Anchor noch Station bekannt."
            )

        def clone_rp(src: AGV_RoutePoint) -> AGV_RoutePoint:
            return AGV_RoutePoint(
                Point=src.Point,
                is_anchor=src.is_anchor,
                assigned_orders=list(src.assigned_orders),
                UAV_Sequence_ids=list(src.UAV_Sequence_ids),
                AGV_Sequence_ids=list(src.AGV_Sequence_ids),
                ArrivalTime=src.ArrivalTime,
                DepartureTime=src.DepartureTime,
                max_fly_levels=src.max_fly_levels,
                agv_slots=src.agv_slots,
                assigned_agv_slot=src.assigned_agv_slot,
            )

        # Decide where to place based on mode and existing keys
        str_key = str(agv_id)
        keys_present = [k for k in (str_key, agv_id) if k in agv_routes]

        if ensure_at_head:
            # Ensure start at head for existing routes; if none exist, create under string key
            if not keys_present:
                agv_routes[str_key] = [clone_rp(rp_base)]
                logger.debug("Inserted start RoutePoint post-build | agv=%s point=%s", str_key, start_pos)
            else:
                for idx, key in enumerate(keys_present):
                    rp = rp_base if idx == 0 else clone_rp(rp_base)
                    route = agv_routes[key]
                    if route and str(route[0].Point) == start_pos:
                        continue
                    route.insert(0, rp)
                    logger.debug("Ensured start at head | agv=%s point=%s", key, start_pos)
        else:
            # Early mode: only touch the int key route (defaultdict ensures existence)
            route = agv_routes[agv_id]
            if route and str(route[0].Point) == start_pos:
                continue
            route.insert(0, clone_rp(rp_base))
            logger.debug(
                "Initial RoutePoint added | agv=%s point=%s is_anchor=%s",
                agv_id, rp_base.Point, rp_base.is_anchor,
            )
    return agv_routes  # Return the updated routes


    



    

# =============================================================================
# Routen-Kompression & Reihenfolge-Validierung
# =============================================================================


def compress_Route(solution: Solution) -> None:
    """
    Komprimiert AGV-Routen in-place mit einer einfachen Regel:
    - Wenn zwei aufeinanderfolgende RoutePoints "gleich" sind (selbes Point-Label und gleicher Anchor-Status),
      werden ALLE Sequenzlisten und assigned_orders des zweiten auf den ersten übertragen (ohne Deduplikation/Prüfungen),
      und der zweite Punkt wird aus der Route entfernt.
    - Danach wird direkt wieder gegen den nun folgenden Punkt geprüft (i bleibt stehen), bis keine Gleichheit mehr vorliegt.

    Hinweis:
    - Zeiten (Arrival/Departure) des ersten Punktes bleiben unverändert.
    - Listen werden bei Bedarf auf leere Listen initialisiert, um .extend() sicher auszuführen.
    """
    if not solution.agv_routes:
        return

    for agv_id, route in (solution.agv_routes or {}).items():
        if not route:
            continue
        i = 0
        # In-place Merge: solange benachbarte Punkte gleich sind, merge und entferne den zweiten
        while i < len(route) - 1:
            cur = route[i]
            nxt = route[i + 1]

            cur_is_anchor = bool(cur.is_anchor)
            nxt_is_anchor = bool(nxt.is_anchor)
            same_point = (str(cur.Point) == str(nxt.Point))
            same_kind = (cur_is_anchor == nxt_is_anchor)

            if same_point and same_kind:
                # Sicherstellen, dass Listen existieren
                if cur.UAV_Sequence_ids is None:
                    cur.UAV_Sequence_ids = []
                if cur.AGV_Sequence_ids is None:
                    cur.AGV_Sequence_ids = []
                if cur.assigned_orders is None:
                    cur.assigned_orders = []

                if nxt.UAV_Sequence_ids is None:
                    nxt.UAV_Sequence_ids = []
                if nxt.AGV_Sequence_ids is None:
                    nxt.AGV_Sequence_ids = []
                if nxt.assigned_orders is None:
                    nxt.assigned_orders = []

                # Ohne Prüfung/Deduplikation: einfach übertragen
                cur.UAV_Sequence_ids.extend(nxt.UAV_Sequence_ids)
                cur.AGV_Sequence_ids.extend(nxt.AGV_Sequence_ids)
                cur.assigned_orders.extend(nxt.assigned_orders)

                # CRITICAL FIX: Reset ALL timestamps beim Zusammenführen
                # Alte Timestamps können von vorherigen Solutions übernommen sein
                # Bei Merge IMMER auf 0 zurücksetzen, damit timing.py sauber neu berechnet
                cur.ArrivalTime = 0.0
                cur.DepartureTime = 0.0
                
                # Entferne den nächsten Punkt
                del route[i + 1]
                # i unverändert lassen, erneut mit neuem Nachfolger prüfen
                continue
            else:
                # keine Gleichheit → weiter
                i += 1


def build_agv_route_from_sequence(
    agv_id: str,
    solution: Solution,
    agvs: Dict,
    anchor_points: Dict[str, AnchorPoint],
    distance_matrix=None,
) -> List[AGV_RoutePoint]:
    """
    Baut die vollständige AGV-Route aus der Order-Sequenz auf (PDPTW-Batch-Logik).

    Kernidee
    --------
    Orders mit demselben Pickup-Punkt werden zu einem gemeinsamen Pickup-RoutePoint
    gebündelt (bis die AGV-Kapazität erreicht ist). Erst dann fährt das AGV zu den
    Delivery-Stops und entlädt alle geladenen Orders — gruppiert nach Delivery-Punkt.

    Dieses Muster entspricht dem aus der Praxis bekannten Pickup-Delivery-Batching:

        Alt (naive, pro Order wechselnd):
            C1 → T2(O1) → T1(O1) → T2(O2) → T1(O2) → T2(O3) → T1(O3) → ...
            → 2×n Stops, AGV fährt ständig hin und her

        Neu (Batch-Logik):
            C1 → T2(O1, O2, O3)  ← alle Pickups zusammen
               → T1(O1, O2, O3)  ← alle Deliveries zusammen
            → 2 Stops pro Batch, AGV nutzt Kapazität voll aus

    Trigger für neuen Batch
    -----------------------
    Ein neuer Pickup-Batch beginnt wenn:
      (a) Die AGV-Kapazität mit dem nächsten Auftrag überschritten würde, oder
      (b) Der nächste Auftrag einen anderen Pickup-Punkt hat.

    Delivery-Reihenfolge
    --------------------
    Wenn mehrere Delivery-Anchors im Batch enthalten sind, werden diese nach
    Entfernung zum Pickup-Anchor sortiert (nächster zuerst), falls eine
    distance_matrix übergeben wird. Ohne distance_matrix: Reihenfolge wie im Batch.

    Sequenz-IDs
    -----------
    UAV-Sequenzen:  "<order_id>-UAV-Pickup"  /  "<order_id>-UAV-Delivery"
    AGV-Sequenzen:  "<order_id>-AGV-Pickup"  /  "<order_id>-AGV-Delivery"

    Parameter
    ---------
    agv_id          : ID des AGV (entspricht Schlüssel in solution.order_sequence)
    solution        : Aktuelle Lösung — liefert order_sequence, order_assignments,
                      uav_sequences, agv_sequences
    agvs            : Dict aller AGV-Objekte (für Kapazität und Startposition)
    anchor_points   : Dict aller Anchor-Punkte (für RoutePoint-Metadaten)
    distance_matrix : Optional — pandas DataFrame; sortiert Delivery-Stops nach Nähe

    Rückgabe
    --------
    Vollständige Liste von AGV_RoutePoint-Objekten, bereit für timing.py.
    Alle Zeitstempel (ArrivalTime, DepartureTime) sind 0.0 — timing.py setzt sie.
    """

    # ─────────────────────────────────────────────────────────────────────
    # Metadaten des AGV holen
    # ─────────────────────────────────────────────────────────────────────
    # agvs kann int- oder str-Schlüssel haben — beide Varianten probieren
    agv_obj = agvs.get(agv_id) or agvs.get(int(agv_id) if str(agv_id).isdigit() else None)
    capacity  = int(agv_obj.capacity) if agv_obj else 9999
    start_pos = str(agv_obj.start_position or "").strip() if agv_obj else ""
    order_seq = solution.order_sequence.get(agv_id, [])

    # ─────────────────────────────────────────────────────────────────────
    # Hilfsfunktion: einen AGV_RoutePoint für einen Stop erzeugen
    # ─────────────────────────────────────────────────────────────────────
    def make_routepoint(
        point_id: str,
        is_anchor: bool,
        order_ids: List[str],
        seq_type: str,          # "Pickup" oder "Delivery"
    ) -> AGV_RoutePoint:
        """
        Erzeugt einen RoutePoint für einen Pickup- oder Delivery-Stop.

        Sammelt alle zugehörigen UAV- und AGV-Sequenz-IDs aus der Solution
        und trägt alle OrderAssignment-Objekte in assigned_orders ein.
        """
        # UAV-Sequenzen die zu diesen Orders und diesem Stop-Typ gehören
        uav_seq_ids = [
            f"{oid}-UAV-{seq_type}"
            for oid in order_ids
            if f"{oid}-UAV-{seq_type}" in solution.uav_sequences
        ]

        # AGV-Sequenzen die zu diesen Orders und diesem Stop-Typ gehören
        agv_seq_ids = [
            f"{oid}-AGV-{seq_type}"
            for oid in order_ids
            if f"{oid}-AGV-{seq_type}" in solution.agv_sequences
        ]

        # OrderAssignment-Objekte (nicht nur IDs) für assigned_orders
        assigned_oas = [
            solution.order_assignments[oid]
            for oid in order_ids
            if oid in solution.order_assignments
        ]

        # Anchor-Metadaten (None wenn kein Anchor)
        ap = anchor_points.get(point_id) if is_anchor else None

        return AGV_RoutePoint(
            Point            = point_id,
            is_anchor        = is_anchor,
            assigned_orders  = assigned_oas,
            UAV_Sequence_ids = uav_seq_ids,
            AGV_Sequence_ids = agv_seq_ids,
            ArrivalTime      = 0.0,
            DepartureTime    = 0.0,
            max_fly_levels   = ap.max_fly_levels if ap else None,
            agv_slots        = ap.agv_slots      if ap else 0,
            assigned_agv_slot = None,
        )

    # ─────────────────────────────────────────────────────────────────────
    # Startpunkt der Route
    # ─────────────────────────────────────────────────────────────────────
    route: List[AGV_RoutePoint] = []

    if start_pos:
        ap             = anchor_points.get(start_pos)
        start_is_anchor = start_pos in anchor_points

        route.append(AGV_RoutePoint(
            Point            = start_pos,
            is_anchor        = start_is_anchor,
            assigned_orders  = [],
            UAV_Sequence_ids = [],
            AGV_Sequence_ids = [],
            ArrivalTime      = 0.0,
            DepartureTime    = 0.0,
            max_fly_levels   = ap.max_fly_levels if ap else None,
            agv_slots        = ap.agv_slots      if ap else 0,
            assigned_agv_slot = None,
        ))

    # ─────────────────────────────────────────────────────────────────────
    # Hauptschleife: Batch-weise Pickups sammeln, dann Deliveries ausführen
    # ─────────────────────────────────────────────────────────────────────
    idx = 0  # Zeiger in order_seq

    while idx < len(order_seq):

        # ── Schritt 1: Bestimme Pickup-Punkt des aktuellen Batches ───────
        first_oa = solution.order_assignments.get(order_seq[idx])
        if not first_oa:
            idx += 1
            continue

        # Pickup-Punkt: Anchor wenn uav_only, sonst direkte Station
        if first_oa.pickup_anchor:
            pickup_point    = first_oa.pickup_anchor
            pickup_is_anchor = True
        else:
            pickup_point    = first_oa.order.source_id
            pickup_is_anchor = False

        # ── Schritt 2: Batch füllen ───────────────────────────────────────
        # Sammle alle aufeinanderfolgenden Orders mit demselben Pickup-Punkt,
        # bis die Kapazität des AGV erreicht ist.
        batch: List[str] = []

        while idx < len(order_seq) and len(batch) < capacity:
            oa = solution.order_assignments.get(order_seq[idx])
            if not oa:
                idx += 1
                continue

            # Pickup-Punkt dieser Order bestimmen
            this_pickup = oa.pickup_anchor if oa.pickup_anchor else oa.order.source_id

            # Anderer Pickup-Punkt → dieser Auftrag gehört in den nächsten Batch
            if this_pickup != pickup_point:
                break

            batch.append(order_seq[idx])
            idx += 1

        if not batch:
            continue  # Sicherheitsabbruch, sollte nicht vorkommen

        # ── Schritt 3: Pickup-RoutePoint für den gesamten Batch ──────────
        route.append(make_routepoint(pickup_point, pickup_is_anchor, batch, "Pickup"))

        # ── Schritt 4: Delivery-RoutePoints — gruppiert nach Delivery-Punkt
        # Ein Batch kann Orders mit verschiedenen Delivery-Anchors enthalten.
        # Diese werden zu separaten RoutePoints zusammengefasst.

        # Gruppen aufbauen: {delivery_point: (is_anchor, [order_ids])}
        delivery_groups: Dict[str, tuple] = {}
        for oid in batch:
            oa = solution.order_assignments[oid]

            if oa.delivery_anchor:
                d_point    = oa.delivery_anchor
                d_is_anchor = True
            else:
                d_point    = oa.order.sink_id
                d_is_anchor = False

            if d_point not in delivery_groups:
                delivery_groups[d_point] = (d_is_anchor, [])
            delivery_groups[d_point][1].append(oid)

        # Delivery-Stops sortieren: nächster Anchor zuerst (minimaler Umweg)
        delivery_stops = list(delivery_groups.items())

        if distance_matrix is not None and len(delivery_stops) > 1:
            try:
                delivery_stops.sort(
                    key=lambda entry: float(distance_matrix.at[pickup_point, entry[0]])
                )
            except Exception:
                pass  # Fallback: Reihenfolge wie im Batch

        # Einen RoutePoint pro Delivery-Stop
        for d_point, (d_is_anchor, d_order_ids) in delivery_stops:
            route.append(make_routepoint(d_point, d_is_anchor, d_order_ids, "Delivery"))

    return route



# =============================================================================
# Order-Reihenfolgen (neu)
# =============================================================================

def to_order_list(orders: Dict[int, Order]) -> List[Order]:
    """Hilfsfunktion: Dict[int, Order] -> List[Order] (stabile Reihenfolge nach Schlüssel)."""
    return [orders[k] for k in sorted(orders.keys())]


def shuffle_orders(orders: Dict[int, Order], rng: Optional[random.Random] = None) -> List[Order]:
    """
    Mischt die Aufträge zufällig. Nutze rng für Reproduzierbarkeit.
    """
    rng = rng or random
    lst = to_order_list(orders)
    rng.shuffle(lst)
    return lst


def sort_orders_by_earliest_start(orders: Dict[int, Order]) -> List[Order]:
    """
    Liefert Orders aufsteigend nach frühestem Start (time_window[0]).
    """
    return sorted(orders.values(), key=lambda o: o.time_window[0])


def sort_orders_by_earliest_end(orders: Dict[int, Order]) -> List[Order]:
    """
    Liefert Orders aufsteigend nach spätestem Abgabetermin (time_window[1]).
    (entspricht zuvor 'sort_orders_by_earliest_delivery')
    """
    return sorted(orders.values(), key=lambda o: o.time_window[1])



# =============================================================================
# Gemeinsame Bausteine für OrderAssignment, Sequenzen und RoutePoints
# =============================================================================

def build_oa_seqs_and_routepoints(
    *,
    order: Order,
    selected_agv_id: str,
    uavs: Dict[int, UAV],
    anchor_points: Dict[str, AnchorPoint],
    rng: Optional[random.Random],
    #topk: int,
    distance_matrix,
    earliest_start: float,
    existing_assignment: Optional[OrderAssignment] = None,
) -> Tuple[OrderAssignment, Dict[str, UAV_Sequence], Dict[str, AGV_Sequence], AGV_RoutePoint, AGV_RoutePoint]:
    """
    Erzeugt für einen Auftrag das OrderAssignment, die zugehörigen UAV/AGV-Sequenzen
    und die beiden AGV_RoutePoints (Pickup/Delivery). Die Anchor-Zuordnung wird direkt
    aus station.anchor_id gelesen. Rückgabe sind neue Dicts für
    Sequenzen (zum Merge) sowie die zwei RoutePoints.
    
    Parameter:
    ----------
    existing_assignment : OrderAssignment, optional
        Falls übergeben, werden bestehende UAV/Anchor-Zuordnungen beibehalten
        (für lokale Optimierung). Sonst werden neue zufällig gewählt.
    """
    rng = rng or random

    # UAV-Kandidaten auf demselben AGV
    candidate_uavs = [u for u in uavs.values() if str(u.agv_id) == str(selected_agv_id)]

    # Falls existing_assignment übergeben wurde → bestehende Zuordnungen beibehalten
    if existing_assignment is not None:
        # Verwende bestehende UAV-IDs
        pickup_uav = None
        if existing_assignment.pickup_uav_id:
            pickup_uav_id = int(existing_assignment.pickup_uav_id) if existing_assignment.pickup_uav_id.isdigit() else existing_assignment.pickup_uav_id
            pickup_uav = uavs.get(pickup_uav_id)
        
        delivery_uav = None
        if existing_assignment.delivery_uav_id:
            delivery_uav_id = int(existing_assignment.delivery_uav_id) if existing_assignment.delivery_uav_id.isdigit() else existing_assignment.delivery_uav_id
            delivery_uav = uavs.get(delivery_uav_id)
        
        # Verwende bestehende Anchors
        pickup_anchor = existing_assignment.pickup_anchor or ""
        delivery_anchor = existing_assignment.delivery_anchor or ""
    else:
        # Neue zufällige Zuordnung (Original-Verhalten)
        pickup_uav = candidate_uavs and order.source.uav_only and rng.choice(candidate_uavs) or None
        delivery_uav = candidate_uavs and order.sink.uav_only and rng.choice(candidate_uavs) or None
        
        # Anchor direkt aus Station (fest zugeordnet über anchor_id)
        pickup_anchor = order.source.anchor_id if order.source.uav_only else ""
        delivery_anchor = order.sink.anchor_id if order.sink.uav_only else ""

    # OrderAssignment bauen
    oa = OrderAssignment(
        order=order,
        pickup_uav_id=str(pickup_uav.id) if pickup_uav else "",
        delivery_uav_id=str(delivery_uav.id) if delivery_uav else "",
        agv_id=str(selected_agv_id),
        pickup_anchor=pickup_anchor or "",
        actual_pickup_time=float("nan"),
        delivery_anchor=delivery_anchor or "",
        actual_delivery_time=float("nan"),
        penalty_cost=0.0,
    )
    logger.debug(
        "OA created | order=%s agv=%s pickup[uav=%s anchor=%s] delivery[uav=%s anchor=%s]",
        order.id,
        selected_agv_id,
        oa.pickup_uav_id or "-",
        oa.pickup_anchor or (order.source_id if not order.source.uav_only else ""),
        oa.delivery_uav_id or "-",
        oa.delivery_anchor or (order.sink_id if not order.sink.uav_only else ""),
    )
    # Sequenzen bauen
    new_uav_sequences: Dict[str, UAV_Sequence] = {}
    new_agv_sequences: Dict[str, AGV_Sequence] = {}

    # IDs getrennt nach Pickup/Delivery, damit RoutePoints nur relevante Sequenzen tragen
    uav_seq_ids_pick: List[str] = []
    uav_seq_ids_del: List[str] = []
    if pickup_uav and pickup_anchor:
        pu_id = f"{order.id}-UAV-Pickup"
        new_uav_sequences[pu_id] = UAV_Sequence(
            Seq_id=pu_id,
            UAV_id=str(pickup_uav.id),
            anchor=pickup_anchor,
            station=order.source_id,
            assign_order=oa,
            Role="Pickup",
            StartTime=0,  # Wird dynamisch in timing.py gesetzt basierend auf Ankunftszeit + Zeitfenster
            EndTime=0,
            assigned_fly_level=None,
        )
        uav_seq_ids_pick.append(pu_id)
    if delivery_uav and delivery_anchor:
        du_id = f"{order.id}-UAV-Delivery"
        new_uav_sequences[du_id] = UAV_Sequence(
            Seq_id=du_id,
            UAV_id=str(delivery_uav.id),
            anchor=delivery_anchor,
            station=order.sink_id,
            assign_order=oa,
            Role="Delivery",
            StartTime=0,
            EndTime=0,
            assigned_fly_level=None,
        )
        uav_seq_ids_del.append(du_id)

    agv_seq_ids_pick: List[str] = []
    agv_seq_ids_del: List[str] = []
    if not order.source.uav_only:
        agv_pu_id = f"{order.id}-AGV-Pickup"
        new_agv_sequences[agv_pu_id] = AGV_Sequence(
            Seq_id=agv_pu_id,
            AGV_id=str(selected_agv_id),
            assign_order=oa,
            station=order.source_id,
            Role="Pickup",
            StartTime=0,  # Wird dynamisch in timing.py gesetzt basierend auf Ankunftszeit + Zeitfenster
            EndTime=0,
        )
        agv_seq_ids_pick.append(agv_pu_id)
    if not order.sink.uav_only:
        agv_del_id = f"{order.id}-AGV-Delivery"
        new_agv_sequences[agv_del_id] = AGV_Sequence(
            Seq_id=agv_del_id,
            AGV_id=str(selected_agv_id),
            assign_order=oa,
            station=order.sink_id,
            Role="Delivery",
            StartTime=0,
            EndTime=0,
        )
        agv_seq_ids_del.append(agv_del_id)

    # RoutePoints bauen
    pickup_point_id = pickup_anchor if order.source.uav_only else order.source_id
    pickup_is_anchor = bool(order.source.uav_only)
    max_fly_levels_pick = pickup_is_anchor and pickup_point_id in anchor_points and anchor_points[pickup_point_id].max_fly_levels or 0
    agv_slots_pick = pickup_is_anchor and pickup_point_id in anchor_points and anchor_points[pickup_point_id].agv_slots or 0
    rp_pick = AGV_RoutePoint(
        Point=pickup_point_id,
        is_anchor=pickup_is_anchor,
        assigned_orders=[oa],
        UAV_Sequence_ids=uav_seq_ids_pick,
        AGV_Sequence_ids=agv_seq_ids_pick,
        max_fly_levels=max_fly_levels_pick if max_fly_levels_pick else None,
        agv_slots=agv_slots_pick,
        assigned_agv_slot=None,  # Wird später während Timing zugewiesen
        ArrivalTime=0.0,
        DepartureTime=0.0,
    )
    logger.debug(
        "RoutePoint(Pickup) created | agv=%s point=%s is_anchor=%s orders=%s uav_seq_ids=%s agv_seq_ids=%s",
        selected_agv_id,
        rp_pick.Point,
        rp_pick.is_anchor,
        [oa.order.id for oa in (rp_pick.assigned_orders or [])],
        list(uav_seq_ids_pick),
        list(agv_seq_ids_pick),
    )

    delivery_point_id = delivery_anchor if order.sink.uav_only else order.sink_id
    delivery_is_anchor = bool(order.sink.uav_only)
    max_fly_levels_del = delivery_is_anchor and delivery_point_id in anchor_points and anchor_points[delivery_point_id].max_fly_levels or 0
    agv_slots_del = delivery_is_anchor and delivery_point_id in anchor_points and anchor_points[delivery_point_id].agv_slots or 0
    rp_del = AGV_RoutePoint(
        Point=delivery_point_id,
        is_anchor=delivery_is_anchor,
        assigned_orders=[oa],
        UAV_Sequence_ids=uav_seq_ids_del,
        AGV_Sequence_ids=agv_seq_ids_del,
        max_fly_levels=max_fly_levels_del if max_fly_levels_del else None,
        agv_slots=agv_slots_del,
        assigned_agv_slot=None,  # Wird später während Timing zugewiesen
        ArrivalTime=0.0,
        DepartureTime=0.0,
    )
    logger.debug(
        "RoutePoint(Delivery) created | agv=%s point=%s is_anchor=%s orders=%s uav_seq_ids=%s agv_seq_ids=%s",
        selected_agv_id,
        rp_del.Point,
        rp_del.is_anchor,
        [oa.order.id for oa in (rp_del.assigned_orders or [])],
        list(uav_seq_ids_del),
        list(agv_seq_ids_del),
    )

    return oa, new_uav_sequences, new_agv_sequences, rp_pick, rp_del


# =============================================================================
# Generator
# =============================================================================

def generate_random_solution(
    orders: Dict[int, Order],
    uavs: Dict[int, UAV],
    agvs: Dict[int, AGV],
    anchor_points: Dict[str, AnchorPoint],
    stations: Dict[str, Station],
    *,
    order_list: Optional[List[Order]] = None,
    order_policy: str = "earliest_end",   # "shuffle" | "earliest_start" | "earliest_end"
    rng: Optional[random.Random] = None,
    distance_matrix=None,
) -> Solution:
    """Erzeugt eine zufällige Lösung und setzt Sequenz-Startzeiten auf frühestes Auftragsstartfenster (time_window[0])."""
    rng = rng or random

    # Reihenfolge bestimmen
    if order_list is not None:
        sorted_orders = list(order_list)
    else:
        policy = (order_policy or "earliest_end").lower()
        if policy == "shuffle":
            sorted_orders = shuffle_orders(orders, rng)
        elif policy == "earliest_start":
            sorted_orders = sort_orders_by_earliest_start(orders)
        else:  # default earliest_end
            sorted_orders = sort_orders_by_earliest_end(orders)

    agv_routes: Dict[str, List[AGV_RoutePoint]] = defaultdict(list)
    # Startpunkte für alle AGVs setzen
    initialize_agv_start_points(agv_routes, agvs, anchor_points, stations)
    uav_sequences: Dict[str, UAV_Sequence] = {}
    agv_sequences: Dict[str, AGV_Sequence] = {}
    order_assignments: Dict[str, OrderAssignment] = {}

    for order in sorted_orders:
        earliest_start = float(order.time_window[0]) if getattr(order, "time_window", None) else 0.0
        selected_agv_id = rng.choice(list(agvs.keys()))

        oa, new_uav_seqs, new_agv_seqs, rp_pick, rp_del = build_oa_seqs_and_routepoints(
            order=order,
            selected_agv_id=str(selected_agv_id),
            uavs=uavs,
            anchor_points=anchor_points,
            rng=rng,
            distance_matrix=distance_matrix,
            earliest_start=earliest_start,
        )
        order_assignments[order.id] = oa
        uav_sequences.update(new_uav_seqs)
        agv_sequences.update(new_agv_seqs)

        # Random: Pickup/Delivery nicht zwingend benachbart platzieren.
        # Wähle zwei Insert-Slots i < j in der aktuellen Route dieses AGV.
        # Index 0 ist für den Startpunkt reserviert → Einfügen ab Index 1.
        route = agv_routes[selected_agv_id]
        n = len(route)
        i_pick = rng.randint(1, n)          # Insert-Slot für Pickup (nach dem Startpunkt)
        j_deliv = rng.randint(i_pick + 1, n + 1)  # Insert-Slot für Delivery (nach Pickup)

        # Zuerst Pickup einfügen, dann Delivery unter Korrektur des Index-Verschubs
        route.insert(i_pick, rp_pick)
        j_idx = j_deliv + 1 if j_deliv > i_pick else j_deliv
        route.insert(j_idx, rp_del)

    # Erstelle order_sequence: AGV_id -> Liste von Order IDs in Reihenfolge der RoutePoints
    # WICHTIG: Enthält ALLE Orders die von diesem AGV bedient werden (inkl. UAV-Transport an Anchors)
    order_sequence = {}
    for agv_id, route in agv_routes.items():
        order_seq = []
        seen_orders = set()
        for rp in route:
            # AGV-Sequenzen (direkter AGV-Transport)
            for seq_id in rp.AGV_Sequence_ids:
                agv_seq = agv_sequences.get(seq_id)
                if agv_seq and agv_seq.assign_order and agv_seq.assign_order.order:
                    order_id = agv_seq.assign_order.order.id
                    if order_id not in seen_orders:
                        order_seq.append(order_id)
                        seen_orders.add(order_id)
            # UAV-Sequenzen (UAV-Transport an diesem RoutePoint/Anchor)
            for seq_id in rp.UAV_Sequence_ids:
                uav_seq = uav_sequences.get(seq_id)
                if uav_seq and uav_seq.assign_order and uav_seq.assign_order.order:
                    order_id = uav_seq.assign_order.order.id
                    if order_id not in seen_orders:
                        order_seq.append(order_id)
                        seen_orders.add(order_id)
        order_sequence[agv_id] = order_seq

    solution = Solution(
        agv_routes=agv_routes,
        uav_sequences=uav_sequences,
        agv_sequences=agv_sequences,
        order_assignments=order_assignments,
        uav_agv_assignments={},
        EnergyConsumption={},
        anchor_points=anchor_points,
        fitness=float("inf"),
        solution_uid=None,
        order_sequence=order_sequence,
    )

    # Routen aller AGVs mit Batch-Logik aufbauen:
    # Pickups/Deliveries gleicher Anchors werden gebündelt → kein sinnloses Hin- und Herfahren.
    for agv_id in list(solution.order_sequence.keys()):
        solution.agv_routes[agv_id] = build_agv_route_from_sequence(
            agv_id=agv_id,
            solution=solution,
            agvs=agvs,
            anchor_points=anchor_points,
            distance_matrix=distance_matrix,
        )
    # ── Alt: compress_Route(solution)  ← ersetzt durch build_agv_route_from_sequence ──

    # Zusammenfassung fürs Logging
    total_rps = sum(len(r) for r in solution.agv_routes.values())
    logger.info(
        "Solution generated (random) | orders=%d agvs=%d uavs=%d route_points=%d uav_seq=%d agv_seq=%d",
        len(order_assignments),
        len(agv_routes),
        len(uavs),
        total_rps,
        len(uav_sequences),
        len(agv_sequences),
    )
    return solution


# =============================================================================
# Neu: Kapazitätsbewusste Startlösungen
# =============================================================================

class _InsertChoice(NamedTuple):
    agv_id: str
    i_pick: int
    j_deliv: int


def _requires_uav_support(order: Order) -> bool:
    """Prüft, ob der Auftrag UAV-Unterstützung braucht (source oder sink ist uav_only)."""
    try:
        source_uav = bool(getattr(getattr(order, 'source', None), 'uav_only', False))
        sink_uav = bool(getattr(getattr(order, 'sink', None), 'uav_only', False))
        return source_uav or sink_uav
    except Exception:
        return False


def _agv_has_uav(agv: AGV) -> bool:
    """Prüft, ob das AGV mindestens ein zugewiesenes UAV hat."""
    return bool(getattr(agv, 'assigned_uav_ids', None) and len(agv.assigned_uav_ids) > 0)


def capacity_aware_agv_matching(
        order: Order,
        agvs: Dict[int, AGV],
        agv_routes: Dict[str, List[AGV_RoutePoint]],
        rng: Optional[random.Random] = None,
) -> _InsertChoice:
        """
        Findet für den gegebenen Auftrag eine AGV-Wahl und Einfügepositionen (i_pick, j_deliv)
        so, dass die AGV-Kapazität möglichst nicht überschritten wird.
        
        WICHTIG: Filtert AGVs basierend auf UAV-Verfügbarkeit:
        - Aufträge mit uav_only (source oder sink) dürfen NUR an AGVs mit zugewiesenen UAVs.
        - Aufträge ohne uav_only können an beliebige AGVs zugewiesen werden.

        Rückgabe:
            _InsertChoice(agv_id, i_pick, j_deliv)

        Vorgehen:
            1) AGVs nach UAV-Verfügbarkeit filtern und zufällig permutieren.
            2) Für jedes AGV: ermittle eine erste zulässige Einfügeposition mittels
                 _find_feasible_insertion_for_order(route, cap). Dabei wird die aktuelle Route
                 hypothetisch um ein Pickup/Delivery-Paar erweitert und die maximale Onboard-
                 Belegung simuliert.
            3) Wenn ein zulässiger Slot gefunden wird, verwenden wir den sofort.
            4) Falls kein AGV/Kombination zulässig ist: Fallback → wähle das AGV mit der
                 kürzesten Route (len(route)) und hänge Pickup/Delivery ans Ende (i, i+1).

        Hinweise:
            - Kapazität: Es wird korrekt AGV.capacity genutzt (nicht das nicht existente 'agv_capacity').
            - Die Funktion trifft KEINE Anchor-/UAV-Entscheidungen; sie kümmert sich nur um die
                AGV-Wahl und Indizes für die AGV-Route. Anchor-/UAV-Wahl erfolgt separat.
        """
        rng = rng or random

        # 1) AGVs filtern: UAV-only-Aufträge dürfen nur an AGVs mit UAVs
        needs_uav = _requires_uav_support(order)
        eligible_agv_ids = [
            aid for aid in agvs.keys()
            if not needs_uav or _agv_has_uav(agvs[aid])
        ]
        
        if not eligible_agv_ids:
            raise ValueError(
                f"Kein geeignetes AGV für Auftrag {getattr(order, 'id', '?')}: "
                f"needs_uav={needs_uav}, aber kein AGV mit UAV verfügbar."
            )
        
        # 2) AGVs in zufälliger Reihenfolge prüfen
        rng.shuffle(eligible_agv_ids)
        agv_ids = eligible_agv_ids

        for agv_id in agv_ids:
                agv = agvs[agv_id]                                   # aktuelles AGV-Objekt
                route = agv_routes[agv_id]                           # aktuelle (evtl. noch leere) Route dieses AGV
                # Kapazität aus dem AGV-Objekt lesen. Falls nicht gesetzt → unendlich (sehr großzügig).
                cap = agv.capacity if getattr(agv, "capacity", None) is not None else float("inf")

                # 3) Zulässige Einfügeposition suchen
                ins = _find_feasible_insertion_for_order(route, cap)
                if ins is not None:
                        # 4) Erste passende Kombination verwenden
                        return _InsertChoice(agv_id=str(agv_id), i_pick=ins.i_pick, j_deliv=ins.j_deliv)

        # 5) Fallback: Kein AGV hatte eine zulässige Position → 
        #    wähle das AGV mit der kürzesten Route und hänge (i, i+1) hinten an.
        if agv_ids:
                best_agv_id = min(agv_ids, key=lambda aid: len(agv_routes[aid]))
                i_pick = len(agv_routes[best_agv_id])
                j_deliv = i_pick + 1
                return _InsertChoice(agv_id=str(best_agv_id), i_pick=i_pick, j_deliv=j_deliv)

        # Sollte nie passieren nach Filterung oben, aber zur Vollständigkeit:
        raise RuntimeError("capacity_aware_agv_matching: Keine geeigneten AGVs verfügbar.")


def _route_onboard_max_with_hypothetical(
    route_points: List[AGV_RoutePoint],
    i_pick: int,
    j_deliv: int,
) -> int:
    """
    Ermittelt die maximale Onboard-Belegung, wenn wir (hypothetisch) an Index i_pick
    einen Pickup (+1) und an Index j_deliv einen Delivery (-1) hinzufügen.
    - i_pick und j_deliv sind Einfügepositionen im Sinn von list.insert()
    - j_deliv > i_pick
    """
    # Precompute real deltas per existing route point based on first/second occurrence
    deltas: List[int] = [0] * len(route_points)
    seen: Set[str] = set()
    for idx, rp in enumerate(route_points):
        for oa in getattr(rp, "assigned_orders", []) or []:
            oid = getattr(getattr(oa, "order", None), "id", None)
            if not oid:
                continue
            if oid not in seen:
                deltas[idx] += 1  # first occurrence → pickup
                seen.add(oid)
            else:
                deltas[idx] -= 1  # second occurrence → delivery

    active = 0
    max_active = 0
    nslots = len(route_points) + 1  # Insert-Slots: 0..len(route)
    for slot in range(nslots):
        if slot == i_pick:
            active += 1
        if slot == j_deliv:
            active -= 1
        if slot < len(route_points):
            active += deltas[slot]
        if active > max_active:
            max_active = active
    return max_active


def _find_feasible_insertion_for_order(
    route_points: List[AGV_RoutePoint],
    agv_capacity: int,
) -> Optional[_InsertChoice]:
    """
    Sucht eine Paar-Position (i_pick, j_deliv) mit j > i, bei der die
    maximale Onboard-Belegung <= agv_capacity bleibt.
    Rückgabe: _InsertChoice oder None
    """
    n = len(route_points)
    for i in range(0, n + 1):
        for j in range(i + 1, n + 2):
            max_onboard = _route_onboard_max_with_hypothetical(route_points, i, j)
            if max_onboard <= agv_capacity:
                return _InsertChoice(agv_id="", i_pick=i, j_deliv=j)
    return None



def generate_capacity_aware_solution(
    orders: Dict[int, Order],
    uavs: Dict[int, UAV],
    agvs: Dict[int, AGV],
    anchor_points: Dict[str, AnchorPoint],
    stations: Dict[str, Station],
    *,
    order_list: Optional[List[Order]] = None,
    order_policy: str = "earliest_end",
    rng: Optional[random.Random] = None,
    distance_matrix=None,
) -> Solution:
    """
    Erzeugt eine initiale Lösung nach dem Vorbild von generate_random_solution,
    aber kapazitätsbewusst: Die Einfügepositionen für Pickup/Delivery werden so gewählt,
    dass die AGV-Kapazität nicht überschritten wird.
    """
    rng = rng or random

    # Reihenfolge der Aufträge bestimmen
    if order_list is not None:
        sorted_orders: List[Order] = list(order_list)
    else:
        policy = (order_policy or "latest_end").lower()
        if policy == "shuffle":
            sorted_orders = shuffle_orders(orders, rng)
        elif policy == "earliest_start":
            sorted_orders = sort_orders_by_earliest_start(orders)
        elif policy == "earliest_end":
            sorted_orders = sort_orders_by_earliest_end(orders)
        else:
            sorted_orders = sort_orders_by_earliest_end(orders)

    agv_routes = defaultdict(list)
    
    uav_sequences: Dict[str, UAV_Sequence] = {}
    agv_sequences: Dict[str, AGV_Sequence] = {}
    order_assignments: Dict[str, OrderAssignment] = {}
    
    for order in sorted_orders:
        # Kapazitätsbewusste AGV-Auswahl und Einfügeposition (ausgelagert)
        choice = capacity_aware_agv_matching(order, agvs, agv_routes, rng)
        selected_agv_id = choice.agv_id
        i_pick = choice.i_pick
        j_deliv = choice.j_deliv
        
        # Sequenzen und RoutePoints über den gemeinsamen Helper erstellen
        earliest_start = float(order.time_window[0]) if getattr(order, "time_window", None) else 0.0
        oa, new_uav_seqs, new_agv_seqs, rp_pick, rp_del = build_oa_seqs_and_routepoints(
            order=order,
            selected_agv_id=str(selected_agv_id),
            uavs=uavs,
            anchor_points=anchor_points,
            rng=rng,
            distance_matrix=distance_matrix,
            earliest_start=earliest_start,
        )
        order_assignments[order.id] = oa
        uav_sequences.update(new_uav_seqs)
        agv_sequences.update(new_agv_seqs)

        # Pickup/Delivery an kapazitätsbewusste Positionen einfügen
        route = agv_routes[selected_agv_id]
        route.insert(i_pick, rp_pick)
        j_idx = j_deliv + 1 if j_deliv > i_pick else j_deliv
        route.insert(j_idx, rp_del)
    
    # Nach vollständiger Routenbildung: Startpunkte vorn sicherstellen
    initialize_agv_start_points(agv_routes, agvs, anchor_points, stations, ensure_at_head=True)

    # Erstelle order_sequence: AGV_id -> Liste von Order IDs in Reihenfolge der RoutePoints
    # WICHTIG: Enthält ALLE Orders die von diesem AGV bedient werden (inkl. UAV-Transport an Anchors)
    order_sequence = {}
    for agv_id, route in agv_routes.items():
        order_seq = []
        seen_orders = set()
        for rp in route:
            # AGV-Sequenzen (direkter AGV-Transport)
            for seq_id in rp.AGV_Sequence_ids:
                agv_seq = agv_sequences.get(seq_id)
                if agv_seq and agv_seq.assign_order and agv_seq.assign_order.order:
                    order_id = agv_seq.assign_order.order.id
                    if order_id not in seen_orders:
                        order_seq.append(order_id)
                        seen_orders.add(order_id)
            # UAV-Sequenzen (UAV-Transport an diesem RoutePoint/Anchor)
            for seq_id in rp.UAV_Sequence_ids:
                uav_seq = uav_sequences.get(seq_id)
                if uav_seq and uav_seq.assign_order and uav_seq.assign_order.order:
                    order_id = uav_seq.assign_order.order.id
                    if order_id not in seen_orders:
                        order_seq.append(order_id)
                        seen_orders.add(order_id)
        order_sequence[agv_id] = order_seq

    solution = Solution(
        agv_routes=agv_routes,
        uav_sequences=uav_sequences,
        agv_sequences=agv_sequences,
        order_assignments=order_assignments,
        uav_agv_assignments={},
        EnergyConsumption={},
        anchor_points=anchor_points,
        fitness=float("inf"),
        solution_uid=None,
        order_sequence=order_sequence,
    )

    # Routen aller AGVs mit Batch-Logik aufbauen:
    # Pickups/Deliveries gleicher Anchors werden gebündelt → kein sinnloses Hin- und Herfahren.
    for agv_id in list(solution.order_sequence.keys()):
        solution.agv_routes[agv_id] = build_agv_route_from_sequence(
            agv_id=agv_id,
            solution=solution,
            agvs=agvs,
            anchor_points=anchor_points,
            distance_matrix=distance_matrix,
        )
    # ── Alt: compress_Route(solution)  ← ersetzt durch build_agv_route_from_sequence ──

    total_rps = sum(len(r) for r in solution.agv_routes.values())
    logger.info(
        "Solution generated (capacity-aware) | orders=%d agvs=%d uavs=%d route_points=%d uav_seq=%d agv_seq=%d",
        len(order_assignments),
        len(agv_routes),
        len(uavs),
        total_rps,
        len(uav_sequences),
        len(agv_sequences),
    )
    return solution

