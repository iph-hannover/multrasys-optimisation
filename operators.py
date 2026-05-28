# operators.py
"""
Lokale Suchoperatoren für die Optimierung.

Definiert eine einheitliche Schnittstelle für lokale Suchoperatoren
und implementiert verschiedene Strategien zur Verbesserung von Lösungen.

Hauptklassen:
- LocalSearchOperator: Abstrakte Basisklasse für alle Operatoren
- IntraAGVRelocateOperator: Verschiebt Aufträge innerhalb einer AGV-Route
- InterAGVRelocateOperator: Verschiebt Aufträge zwischen verschiedenen AGVs
- UAVReassignmentOperator: Weist Aufträge neuen UAVs zu
"""

from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Dict, Any, Optional, TYPE_CHECKING, List, Tuple
import copy

if TYPE_CHECKING:
    from models import Solution, Order, AGV, UAV, AnchorPoint
    from typing import Dict as DictType
    import pandas as pd
    import random


# =============================================================================
# HILFSFUNKTIONEN
# =============================================================================

def find_best_insert_position(
    order_id: str,
    receiver_agv_id: str,
    solution: 'Solution',
) -> int:
    """
    Findet die beste Einfügeposition für einen Auftrag in der Sequenz eines AGV.

    Strategie: Positioniere Auftrag möglichst nah an seinem earliest_start_time
    basierend auf den Zeitfenstern der Nachbar-Aufträge.

    Hinweis: Bei Intra-AGV-Relocate muss der Auftrag vor dem Aufruf bereits aus der
    Sequenz entfernt worden sein (seq.pop). Die Funktion liest die Sequenz intern aus
    solution.order_sequence[receiver_agv_id] und leitet earliest_start aus
    solution.order_assignments[order_id] ab.

    Parameter:
    ----------
    order_id : str
        ID des einzufügenden Auftrags (darf in der Sequenz bereits entfernt sein)
    receiver_agv_id : str
        AGV dessen Sequenz verwendet wird (bei Intra-Relocate dasselbe AGV)
    solution : Solution
        Aktuelle Lösung (liefert Sequenz und order_assignments)

    Rückgabe:
    ---------
    int
        Beste Einfügeposition (0 bis len(sequence))
    """
    sequence = solution.order_sequence.get(receiver_agv_id, [])
    oa = solution.order_assignments.get(order_id)
    order_earliest_start = float(oa.order.time_window[0]) if oa and oa.order and oa.order.time_window else 0.0

    if not sequence:
        return 0

    best_pos = 0
    best_score = float('inf')

    for insert_pos in range(len(sequence) + 1):
        if insert_pos == 0:
            # Am Anfang → nur rechter Nachbar
            neighbor_order_id = sequence[0]
            if neighbor_order_id in solution.order_assignments:
                neighbor_order = solution.order_assignments[neighbor_order_id].order
                neighbor_earliest = float(neighbor_order.time_window[0]) if neighbor_order and neighbor_order.time_window else 0.0
                score = abs(order_earliest_start - neighbor_earliest)
            else:
                score = 0.0
        elif insert_pos == len(sequence):
            # Am Ende → nur linker Nachbar
            neighbor_order_id = sequence[-1]
            if neighbor_order_id in solution.order_assignments:
                neighbor_order = solution.order_assignments[neighbor_order_id].order
                neighbor_earliest = float(neighbor_order.time_window[0]) if neighbor_order and neighbor_order.time_window else 0.0
                score = abs(order_earliest_start - neighbor_earliest)
            else:
                score = 0.0
        else:
            # In der Mitte → beide Nachbarn
            left_neighbor_id = sequence[insert_pos - 1]
            right_neighbor_id = sequence[insert_pos]

            left_order = solution.order_assignments[left_neighbor_id].order if left_neighbor_id in solution.order_assignments else None
            right_order = solution.order_assignments[right_neighbor_id].order if right_neighbor_id in solution.order_assignments else None
            left_earliest = float(left_order.time_window[0]) if left_order and left_order.time_window else 0.0
            right_earliest = float(right_order.time_window[0]) if right_order and right_order.time_window else 0.0

            score = (abs(order_earliest_start - left_earliest) + abs(order_earliest_start - right_earliest)) / 2

            # Bonus falls zwischen Nachbarn (chronologisch sinnvoll)
            if left_earliest <= order_earliest_start <= right_earliest:
                score *= 0.5

        if score < best_score:
            best_score = score
            best_pos = insert_pos

    return best_pos


def find_chronological_position(
    order_id: str,
    receiver_agv_id: str,
    solution: 'Solution',
) -> int:
    """
    Findet die chronologisch korrekte Einfügeposition basierend auf earliest_start_time.

    Fügt den Auftrag an der Position ein, wo sein Zeitfenster in die
    chronologische Reihenfolge der Sequenz passt.

    Hinweis: Bei Intra-AGV-Relocate muss der Auftrag vor dem Aufruf bereits aus der
    Sequenz entfernt worden sein (seq.pop). Die Funktion liest die Sequenz intern aus
    solution.order_sequence[receiver_agv_id] und leitet earliest_start aus
    solution.order_assignments[order_id] ab.

    Parameter:
    ----------
    order_id : str
        ID des einzufügenden Auftrags (darf in der Sequenz bereits entfernt sein)
    receiver_agv_id : str
        AGV dessen Sequenz verwendet wird (bei Intra-Relocate dasselbe AGV)
    solution : Solution
        Aktuelle Lösung (liefert Sequenz und order_assignments)

    Rückgabe:
    ---------
    int
        Chronologische Einfügeposition (0 bis len(sequence))

    Beispiel:
    ---------
    sequence = [ORD_A(50s), ORD_B(100s), ORD_C(180s)]
    order_earliest_start = 130s
    → return 2 (nach ORD_B, vor ORD_C)
    """
    sequence = solution.order_sequence.get(receiver_agv_id, [])
    oa = solution.order_assignments.get(order_id)
    order_earliest_start = float(oa.order.time_window[0]) if oa and oa.order and oa.order.time_window else 0.0

    if not sequence:
        return 0

    for i, seq_order_id in enumerate(sequence):
        if seq_order_id in solution.order_assignments:
            neighbor_order = solution.order_assignments[seq_order_id].order
            if neighbor_order and neighbor_order.time_window:
                neighbor_earliest = float(neighbor_order.time_window[0])
                if order_earliest_start <= neighbor_earliest:
                    return i

    return len(sequence)


def select_uavs_with_least_sequences(
    uavs: Dict[str, 'UAV'],
    solution: 'Solution',
    agv_id: str,
    count: int,
    rng: Optional['random.Random'] = None
) -> List[str]:
    """
    Wählt UAVs mit den wenigsten aktiven Sequenzen aus.
    
    Parameter:
    ----------
    uavs : Dict[str, UAV]
        Verfügbare UAVs
    solution : Solution
        Aktuelle Lösung (für uav_sequences)
    agv_id : str
        AGV-ID für die das UAV ausgewählt werden soll
    count : int
        Anzahl zu selektierender UAVs
    rng : Optional[random.Random]
        RNG für Tie-Breaking
    
    Rückgabe:
    ---------
    List[str]
        Liste von UAV-IDs mit wenigsten Sequenzen
    """
    # Zähle aktive Sequenzen pro UAV
    uav_sequence_counts = {uav_id: 0 for uav_id in uavs.keys()}
    
    for seq_id, seq in solution.uav_sequences.items():
        uav_id_in_seq = seq.UAV_id  # Attribut ist großgeschrieben!
        if uav_id_in_seq in uav_sequence_counts:
            uav_sequence_counts[uav_id_in_seq] += 1
    
    # Sortiere nach Anzahl Sequenzen (aufsteigend)
    sorted_uavs = sorted(uav_sequence_counts.items(), key=lambda x: x[1])
    
    # Filtere UAVs die zum AGV gehören (uav_agv_assignments)
    if solution.uav_agv_assignments:
        filtered_uavs = [(uav_id, count) for uav_id, count in sorted_uavs 
                        if solution.uav_agv_assignments.get(uav_id) == agv_id]
        if filtered_uavs:
            sorted_uavs = filtered_uavs
    
    # Wenn alle gleich viele haben, randomisiere
    min_count = sorted_uavs[0][1] if sorted_uavs else 0
    candidates_with_min = [uav_id for uav_id, c in sorted_uavs if c == min_count]
    
    if len(candidates_with_min) > count and rng:
        # Randomisiere Auswahl bei Gleichstand
        selected = rng.sample(candidates_with_min, count)
    else:
        # Nimm erste 'count' UAVs
        selected = [uav_id for uav_id, _ in sorted_uavs[:count]]
    
    return selected


class LocalSearchOperator(ABC):
    """
    Abstrakte Basisklasse für lokale Suchoperatoren.
    
    Jeder Operator muss die apply()-Methode implementieren, die eine
    Solution modifiziert und zurückgibt. Operatoren sind zustandsbehaftet
    und sammeln Statistiken über ihre Performance.
    
    Attribute:
    ----------
    name : str
        Name des Operators (für Logging und Reporting)
    active : bool
        Ob der Operator aktiviert ist
    applied_count : int
        Wie oft der Operator angewendet wurde
    improved_count : int
        Wie oft eine Verbesserung erzielt wurde
    worsened_count : int
        Wie oft eine Verschlechterung eintrat
    stagnant_count : int
        Wie oft keine Änderung eintrat
    invalid_count : int
        Wie oft eine invalide Lösung entstand
    """
    
    def __init__(self, name: str, active: bool = True):
        """
        Initialisiere Operator.
        
        Parameter:
        ----------
        name : str
            Name des Operators
        active : bool
            Ob der Operator standardmäßig aktiviert ist
        """
        self.name = name
        self.active = active
        
        # Statistiken (werden während der Optimierung aktualisiert)
        self.applied_count = 0
        self.improved_count = 0
        self.worsened_count = 0
        self.stagnant_count = 0
        self.invalid_count = 0
    
    @abstractmethod
    def apply(
        self,
        solution: Solution,
        *,
        orders: Dict[str, 'Order'],
        agvs: Dict[str, 'AGV'],
        uavs: Dict[str, 'UAV'],
        anchor_points: Dict[str, 'AnchorPoint'],
        distance_matrix: 'pd.DataFrame',
        rng: 'random.Random',
        selected_order_id: Optional[str] = None,
        target_agv_id: Optional[str] = None
    ) -> Solution:
        """
        Wendet den Operator auf eine Lösung an.
        
        WICHTIG: 
        - Die übergebene Solution ist eine lightweight copy (Zeitstempel auf 0)
        - Der Operator modifiziert die Struktur (Routen, Sequenzen, Zuordnungen)
        - Finalisierung (Timing, Validierung, Fitness) erfolgt NACH diesem Aufruf
        
        Parameter:
        ----------
        solution : Solution
            Die zu modifizierende Lösung (lightweight copy)
        orders : Dict[str, Order]
            Alle verfügbaren Orders
        agvs : Dict[str, AGV]
            Alle verfügbaren AGVs
        uavs : Dict[str, UAV]
            Alle verfügbaren UAVs
        anchor_points : Dict[str, AnchorPoint]
            Alle Anchor Points
        distance_matrix : pd.DataFrame
            Distanzmatrix zwischen Stationen
        rng : random.Random
            Random Number Generator
        selected_order_id : Optional[str]
            Spezifische Order für Operator (falls vorgegeben)
        target_agv_id : Optional[str]
            Spezifisches AGV für Operator (falls vorgegeben)
        
        Rückgabe:
        ---------
        Solution
            Die modifizierte Lösung (gleiche Referenz)
            
        Hinweise:
        ---------
        - Setze solution._skip_finalization = True falls keine Änderung
        - Nutze build_oa_seqs_and_routepoints für Routen-Regenerierung
        """
        pass
    
    def record_result(
        self, 
        original_fitness: float, 
        new_fitness: float, 
        is_valid: bool
    ) -> None:
        """
        Aktualisiere Operator-Statistiken basierend auf Ergebnis.
        
        Parameter:
        ----------
        original_fitness : float
            Fitness vor Operator-Anwendung
        new_fitness : float
            Fitness nach Operator-Anwendung
        is_valid : bool
            Ob die neue Lösung valide ist
        """
        self.applied_count += 1
        
        if not is_valid or new_fitness == float('inf'):
            self.invalid_count += 1
        elif new_fitness < original_fitness - 1e-6:  # Verbesserung
            self.improved_count += 1
        elif new_fitness > original_fitness + 1e-6:  # Verschlechterung
            self.worsened_count += 1
        else:  # Stagnation (keine Änderung)
            self.stagnant_count += 1
    
    def get_stats(self) -> Dict[str, Any]:
        """
        Gibt Operator-Statistiken als Dictionary zurück.
        
        Rückgabe:
        ---------
        dict
            Enthält: name, active, applied, improved, worsened, stagnant, 
                     invalid, success_rate
        """
        success_rate = (self.improved_count / max(1, self.applied_count)) * 100.0
        return {
            'name': self.name,
            'active': self.active,
            'applied': self.applied_count,
            'improved': self.improved_count,
            'worsened': self.worsened_count,
            'stagnant': self.stagnant_count,
            'invalid': self.invalid_count,
            'success_rate': f"{success_rate:.1f}%"
        }
    
    def reset_stats(self) -> None:
        """Setzt alle Statistiken zurück."""
        self.applied_count = 0
        self.improved_count = 0
        self.worsened_count = 0
        self.stagnant_count = 0
        self.invalid_count = 0


class IntraAGVRelocateOperator(LocalSearchOperator):
    """
    Intra-AGV-Relokation: Verschiebt Auftrag innerhalb seiner AGV-Route.
    
    Strategie:
    ----------
    1. Finde Auftrag mit größten Strafkosten (penalty_cost)
    2. Entferne Auftrag aus aktueller Position
    3. Evaluiere alle möglichen Einfügepositionen
    4. Wähle Position mit bestem Score (basierend auf earliest_start_time)
    5. Regeneriere Route mit neuer Reihenfolge
    
    Score-Berechnung:
    -----------------
    - Position am Anfang: Abstand zu rechtem Nachbarn
    - Position in der Mitte: Durchschnittlicher Abstand zu beiden Nachbarn
      (mit Bonus für chronologisch korrekte Reihenfolge)
    - Position am Ende: Abstand zu linkem Nachbarn
    """
    
    def __init__(self, active: bool = True):
        super().__init__(name="Intra-AGV Relocate", active=active)
    
    def apply(
        self,
        solution: Solution,
        *,
        orders: Dict[str, 'Order'],
        agvs: Dict[str, 'AGV'],
        uavs: Dict[str, 'UAV'],
        anchor_points: Dict[str, 'AnchorPoint'],
        distance_matrix: 'pd.DataFrame',
        rng: 'random.Random',
        selected_order_id: Optional[str] = None,
        target_agv_id: Optional[str] = None
    ) -> Solution:
        """
        Verschiebt den Auftrag mit den größten Strafkosten an die beste Position.
        
        Falls selected_order_id übergeben wird, wird dieser spezifische Auftrag verschoben.
        Andernfalls wird der Auftrag mit den größten Strafkosten gewählt (Legacy-Verhalten).
        """
        # === SCHRITT 1: Finde Auftrag ===
        selected_order_assignment = solution.order_assignments.get(selected_order_id) if selected_order_id else None
        if not selected_order_assignment:
            solution._skip_finalization = True
            return solution

        selected_order = selected_order_assignment.order
            
            
        # Validierung: AGV muss in Lösung sein
        if target_agv_id not in solution.order_sequence:
            solution._skip_finalization = True
            return solution
        
        # Sequenz des AGVs holen
        seq = solution.order_sequence[target_agv_id]
        
        # Validierung: Auftrag muss in Sequenz sein
        if selected_order_id not in seq:
            solution._skip_finalization = True
            return solution
        
        # Finde aktuelle Position
        current_pos = seq.index(selected_order_id)
        
        # Skip wenn Sequenz zu kurz (nichts zu verschieben)
        if len(seq) <= 1:
            solution._skip_finalization = True
            return solution
        
        # === SCHRITT 2: Entferne Auftrag aus Sequenz temporär ===
        seq.pop(current_pos)
        
        # === SCHRITT 3: Finde beste Einfügeposition ===
        # Sequenz und earliest_start werden intern von der Funktion abgeleitet
        best_pos = find_best_insert_position(selected_order_id, target_agv_id, solution)
        
        # === SCHRITT 4: Füge Auftrag an bester Position ein ===
        if best_pos == current_pos:
            seq.insert(current_pos, selected_order_id)
            solution._skip_finalization = True
            return solution
        
        seq.insert(best_pos, selected_order_id)
        print(f"         ✓ Eingefügt an Position {best_pos}")
        
        # === SCHRITT 5: Regeneriere Route nur für betroffenes AGV ===
        # Importiere benötigte Funktionen (late import um Zirkelabhängigkeit zu vermeiden)
        from solution_generator import build_oa_seqs_and_routepoints, compress_Route, build_agv_route_from_sequence
        
        # Lösche nur Sequenzen des betroffenen AGVs
        # UAV-Sequenzen: Prüfe über assign_order.agv_id
        sequences_to_delete = [seq_id for seq_id, uav_seq in solution.uav_sequences.items() 
                               if uav_seq.assign_order and uav_seq.assign_order.agv_id == target_agv_id]
        for seq_id in sequences_to_delete:
            del solution.uav_sequences[seq_id]
        
        # AGV-Sequenzen: Haben AGV_id Attribut
        sequences_to_delete = [seq_id for seq_id, agv_seq in solution.agv_sequences.items() 
                               if agv_seq.AGV_id == target_agv_id]
        for seq_id in sequences_to_delete:
            del solution.agv_sequences[seq_id]
        
        # Sequenzen für das betroffene AGV neu aufbauen
        for order_id in seq:
            existing_oa = solution.order_assignments.get(order_id)
            order_obj = existing_oa.order if existing_oa else orders.get(order_id)

            if not order_obj:
                continue

            order_earliest_start = float(order_obj.time_window[0]) if order_obj.time_window else 0.0

            new_oa, order_uav_seqs, order_agv_seqs, rp_pick, rp_del = build_oa_seqs_and_routepoints(
                order=order_obj,
                selected_agv_id=target_agv_id,
                uavs=uavs,
                anchor_points=anchor_points,
                rng=rng,
                distance_matrix=distance_matrix,
                earliest_start=order_earliest_start,
                existing_assignment=existing_oa,
            )

            solution.order_assignments[order_id] = new_oa
            solution.uav_sequences.update(order_uav_seqs)
            solution.agv_sequences.update(order_agv_seqs)

        # Route mit Batch-Logik aufbauen:
        # Pickups/Deliveries gleicher Anchors werden gebündelt → kein sinnloses Hin- und Herfahren.
        solution.agv_routes[target_agv_id] = build_agv_route_from_sequence(
            agv_id=target_agv_id,
            solution=solution,
            agvs=agvs,
            anchor_points=anchor_points,
            distance_matrix=distance_matrix,
        )

        # ── Alt (naive Einzelroute, Pickup/Delivery abwechselnd pro Order) ──────────────
        # Um zurückzuschalten: build_agv_route_from_sequence oben auskommentieren und
        # die folgenden Zeilen einkommentieren:
        # old_route = solution.agv_routes.get(target_agv_id, [])
        # start_point = copy.copy(old_route[0]) if old_route else None
        # new_route = [start_point] if start_point else []
        # if start_point: start_point.ArrivalTime = start_point.DepartureTime = 0.0
        # for oid in seq:
        #     oa = solution.order_assignments.get(oid)
        #     ...  new_route.append(rp_pick); new_route.append(rp_del)
        # solution.agv_routes[target_agv_id] = new_route
        # compress_Route(solution)
        # ─────────────────────────────────────────────────────────────────────────────────

        return solution


class InterAGVRelocateOperator(LocalSearchOperator):
    """
    Inter-AGV-Relocate: Verschiebt Aufträge zwischen verschiedenen AGVs.
    
    Strategie:
    ----------
    1. Berechne Strafkosten-Summe je AGV
    2. Prüfe ob Penalties vorhanden (sonst Abbruch)
    3. Identifiziere Donor-AGV (höchste Penalty-Summe)
    4. Identifiziere Auftrag mit höchster Penalty im Donor
    5. Identifiziere Receiver-AGV (niedrigste Penalty-Summe)
    6. Prüfe Kapazität des Receivers (sonst nächst-bestes AGV)
    7. Weise neue UAVs zu (zwingend, da andere AGVs andere UAVs haben)
    8. Füge Auftrag in Receiver-Sequenz ein (gleiche Logik wie Intra-AGV)
    9. Regeneriere Routen für betroffene AGVs (nur Donor + Receiver)
    
    Ziel:
    -----
    Ausgleich der Penalty-Last zwischen AGVs durch Umverteilung von Aufträgen.
    Nur aktiv wenn Penalties vorhanden sind (Penalty-basierte Strategie).
    """
    
    def __init__(self, active: bool = True):
        super().__init__(name="Inter-AGV Relocate", active=active)
    
    def apply(
        self,
        solution: Solution,
        *,
        orders: Dict[str, 'Order'],
        agvs: Dict[str, 'AGV'],
        uavs: Dict[str, 'UAV'],
        anchor_points: Dict[str, 'AnchorPoint'],
        distance_matrix: 'pd.DataFrame',
        rng: 'random.Random',
        selected_order_id: Optional[str] = None,
        donor_agv_id: Optional[str] = None
    ) -> Solution:
        """
        Verschiebt Auftrag vom Donor-AGV zum Receiver-AGV.
        
        Der Auftrag wird immer vorgegeben (selected_order_id und donor_agv_id sind erforderlich).
        """
        
        if not agvs or not uavs:
            print("      → Inter-AGV Relocate: Fehlende Parameter (agvs/uavs)")
            solution._skip_finalization = True
            return solution
        
        # === SCHRITT 1: Validierung der Parameter ===
        if not selected_order_id or not donor_agv_id:
            solution._skip_finalization = True
            return solution
        
        # Validierung: Donor-AGV muss in Lösung sein
        if donor_agv_id not in solution.order_sequence:
            solution._skip_finalization = True
            return solution
        
        # Validierung: Order muss existieren
        if selected_order_id not in solution.order_assignments:
            solution._skip_finalization = True
            return solution
        
        selected_order_assignment = solution.order_assignments[selected_order_id]
        order_to_transfer = selected_order_assignment.order
        
        # === SCHRITT 2: Sortiere Receiver-Kandidaten ===
        # Alle AGVs außer Donor sind Receiver-Kandidaten
        receiver_candidates = []
        for agv_id in solution.order_sequence.keys():
            if agv_id != donor_agv_id:
                # Penalty-basierte Sortierung (niedrigste zuerst)
                total_penalty = sum(
                    (solution.order_assignments[oid].penalty_cost or 0.0)
                    for oid in solution.order_sequence.get(agv_id, [])
                    if oid in solution.order_assignments
                )
                receiver_candidates.append((agv_id, total_penalty))
        
        receiver_candidates.sort(key=lambda x: x[1])  # Aufsteigend
        
        # === SCHRITT 3: Wähle Receiver mit niedrigster Penalty (oder zufällig) ===
        # Kapazitätsprüfung entfällt - wird später durch Validation übernommen
        if not receiver_candidates:
            print(f"         [DEBUG] Skip: Keine Receiver-Kandidaten gefunden")
            solution._skip_finalization = True
            return solution
        
        # Zufallsfaktor: mit Wahrscheinlichkeit RANDOM_RECEIVER_PROB einen zufälligen Receiver wählen
        RANDOM_RECEIVER_PROB = 0.3
        if rng.random() < RANDOM_RECEIVER_PROB:
            receiver_agv_id, receiver_penalty = rng.choice(receiver_candidates)
            print(f"         [DEBUG] Receiver zufällig gewählt: AGV {receiver_agv_id} (Penalty: {receiver_penalty:.2f})")
        else:
            receiver_agv_id, receiver_penalty = receiver_candidates[0]
            print(f"         [DEBUG] Receiver gefunden (beste Penalty): AGV {receiver_agv_id} (Penalty: {receiver_penalty:.2f})")
        
        # === SCHRITT 4: Entferne Auftrag aus Donor-Sequenz ===
        donor_seq = solution.order_sequence[donor_agv_id]
        if selected_order_id not in donor_seq:
            solution._skip_finalization = True
            return solution
        
        donor_seq.remove(selected_order_id)
        
        # === SCHRITT 5: UAV-Neuzuweisung ===
        # UAV muss dem Receiver-AGV zugehören (AGV.assigned_uav_ids)
        receiver_agv_obj: AGV = agvs[receiver_agv_id]
        receiver_uav_ids: List[str] = list(receiver_agv_obj.assigned_uav_ids)
        
        # Pickup-UAV: zufälliges UAV des Receiver-AGV wenn source.uav_only
        if order_to_transfer.source.uav_only and receiver_uav_ids:
            pickup_uav_id = str(rng.choice(receiver_uav_ids))
        else:
            pickup_uav_id = selected_order_assignment.pickup_uav_id
        
        # Delivery-UAV: zufälliges UAV des Receiver-AGV wenn sink.uav_only
        if order_to_transfer.sink.uav_only and receiver_uav_ids:
            delivery_uav_id = str(rng.choice(receiver_uav_ids))
        else:
            delivery_uav_id = selected_order_assignment.delivery_uav_id
        
        # Aktualisiere OrderAssignment
        selected_order_assignment.agv_id = receiver_agv_id
        selected_order_assignment.pickup_uav_id = pickup_uav_id
        selected_order_assignment.delivery_uav_id = delivery_uav_id
        
        print(f"         [DEBUG] UAVs neu zugewiesen: Pickup={pickup_uav_id}, Delivery={delivery_uav_id}")
        
        # === SCHRITT 6: Füge Auftrag in Receiver-Sequenz ein ===
        # Sequenz und earliest_start werden intern von der Funktion abgeleitet
        best_pos = find_best_insert_position(selected_order_id, receiver_agv_id, solution)
        solution.order_sequence.setdefault(receiver_agv_id, []).insert(best_pos, selected_order_id)
        
        print(f"         [DEBUG] Eingefügt an Position {best_pos} in AGV {receiver_agv_id}")
        print(f"         [DEBUG] Transfer komplett: {selected_order_id} von AGV {donor_agv_id} → AGV {receiver_agv_id}")
        
        # === SCHRITT 7: Regeneriere Routen NUR für betroffene AGVs ===
        # OPTIMIERUNG: Statt alle AGVs neu zu berechnen, nur Donor + Receiver
        from solution_generator import build_oa_seqs_and_routepoints, compress_Route, build_agv_route_from_sequence
        
        affected_agvs = {donor_agv_id, receiver_agv_id}
        
        # Lösche nur Sequenzen der betroffenen AGVs
        # UAV-Sequenzen: Prüfe über assign_order.agv_id
        sequences_to_delete = [seq_id for seq_id, uav_seq in solution.uav_sequences.items() 
                               if uav_seq.assign_order and uav_seq.assign_order.agv_id in affected_agvs]
        for seq_id in sequences_to_delete:
            del solution.uav_sequences[seq_id]
        
        # AGV-Sequenzen: Haben AGV_id Attribut
        sequences_to_delete = [seq_id for seq_id, agv_seq in solution.agv_sequences.items() 
                               if agv_seq.AGV_id in affected_agvs]
        for seq_id in sequences_to_delete:
            del solution.agv_sequences[seq_id]
        
        # Sequenzen und Routen für Donor + Receiver neu aufbauen
        for agv_id_iter in affected_agvs:
            seq_iter = solution.order_sequence.get(agv_id_iter, [])

            # Sequenzen für dieses AGV neu aufbauen
            for order_id in seq_iter:
                existing_oa = solution.order_assignments.get(order_id)
                order_obj = existing_oa.order if existing_oa else orders.get(order_id)

                if not order_obj:
                    continue

                order_earliest_start = float(order_obj.time_window[0]) if order_obj.time_window else 0.0

                new_oa, order_uav_seqs, order_agv_seqs, rp_pick, rp_del = build_oa_seqs_and_routepoints(
                    order=order_obj,
                    selected_agv_id=agv_id_iter,
                    uavs=uavs,
                    anchor_points=anchor_points,
                    rng=rng,
                    distance_matrix=distance_matrix,
                    earliest_start=order_earliest_start,
                    existing_assignment=existing_oa,
                )

                solution.order_assignments[order_id] = new_oa
                solution.uav_sequences.update(order_uav_seqs)
                solution.agv_sequences.update(order_agv_seqs)

            # Route mit Batch-Logik aufbauen
            solution.agv_routes[agv_id_iter] = build_agv_route_from_sequence(
                agv_id=agv_id_iter,
                solution=solution,
                agvs=agvs,
                anchor_points=anchor_points,
                distance_matrix=distance_matrix,
            )

        # ── Alt (naive Einzelroute) ───────────────────────────────────────────────────────
        # Um zurückzuschalten: build_agv_route_from_sequence oben auskommentieren und
        # compress_Route(solution) einkommentieren:
        # compress_Route(solution)
        # ─────────────────────────────────────────────────────────────────────────────────

        return solution



class UAVRelocateOperator(LocalSearchOperator):
    """
    UAV-Relocate: Tauscht das zugeordnete UAV für pickup oder delivery eines Auftrags.
    
    Strategie:
    ----------
    1. Prüfe ob Order per UAV transportiert wird (pickup oder delivery)
    2. Wähle zufällig pickup ODER delivery zum Tauschen
       - Wenn nur pickup: tausche pickup
       - Wenn nur delivery: tausche delivery
       - Wenn beides: 50/50 random
    3. Wähle zufällig ein anderes UAV vom selben AGV
    4. Weise neues UAV zu und regeneriere Lösung
    
    Ziel:
    -----
    Ausgleich von UAV-Lastspitzen und Reduktion von Wartezeiten
    durch Kapazitätskonflikte an Anchor Points.
    """
    
    def __init__(self, active: bool = True):
        super().__init__(name="UAV Relocate", active=active)
    
    def apply(
        self,
        solution: Solution,
        *,
        orders: Dict[str, 'Order'],
        agvs: Dict[str, 'AGV'],
        uavs: Dict[str, 'UAV'],
        anchor_points: Dict[str, 'AnchorPoint'],
        distance_matrix: 'pd.DataFrame',
        rng: 'random.Random',
        selected_order_id: Optional[str] = None,
        donor_agv_id: Optional[str] = None
    ) -> Solution:
        """
        Tauscht das UAV für pickup oder delivery eines Auftrags.
        """
        from solution_generator import build_oa_seqs_and_routepoints
        
        if not selected_order_id:
            solution._skip_finalization = True
            return solution
        
        # === SCHRITT 1: Order Assignment finden ===
        oa = solution.order_assignments.get(selected_order_id)
        if not oa:
            solution._skip_finalization = True
            return solution
        
        # === SCHRITT 2: Prüfe ob UAV-Transport vorhanden ===
        has_pickup_uav = oa.pickup_uav_id is not None and oa.pickup_uav_id != ""
        has_delivery_uav = oa.delivery_uav_id is not None and oa.delivery_uav_id != ""
        
        if not has_pickup_uav and not has_delivery_uav:
            # Kein UAV-Transport → nichts zu tun
            print(f"         [UAV-Relocate SKIP] Order {selected_order_id} nutzt kein UAV (pickup={oa.pickup_uav_id}, delivery={oa.delivery_uav_id})")
            solution._skip_finalization = True
            return solution
        
        # === SCHRITT 3: Wähle pickup oder delivery ===
        if has_pickup_uav and has_delivery_uav:
            # Beide vorhanden → 50/50 random
            swap_pickup = rng.random() < 0.5
        elif has_pickup_uav:
            swap_pickup = True
        else:
            swap_pickup = False
        
        # === SCHRITT 4: Finde verfügbare UAVs des AGVs ===
        agv_obj = agvs.get(donor_agv_id) 
        if not agv_obj or not agv_obj.assigned_uav_ids:
            solution._skip_finalization = True
            return solution
        
        # Aktuelles UAV
        current_uav_id = oa.pickup_uav_id if swap_pickup else oa.delivery_uav_id
        
        # Verfügbare alternative UAVs (alle UAVs des AGV außer dem aktuellen)
        available_uavs = [uav_id for uav_id in agv_obj.assigned_uav_ids if uav_id != current_uav_id]
        
        if not available_uavs:
            # Keine Alternativen verfügbar
            print(f"         [UAV-Relocate SKIP] Order {selected_order_id}: AGV {donor_agv_id} hat keine alternativen UAVs (nur {current_uav_id})")
            solution._skip_finalization = True
            return solution
        
        # === SCHRITT 5: Wähle zufällig ein anderes UAV ===
        new_uav_id = rng.choice(available_uavs)
        
        role = "pickup" if swap_pickup else "delivery"
        print(f"         [UAV-Relocate] Order {selected_order_id}: Tausche {role} UAV {current_uav_id} -> {new_uav_id}")
        
        # === SCHRITT 6: Modifiziere Order Assignment ===
        if swap_pickup:
            oa.pickup_uav_id = new_uav_id
        else:
            oa.delivery_uav_id = new_uav_id
        
        # === SCHRITT 7: Regeneriere Route des betroffenen AGVs ===
        from solution_generator import build_oa_seqs_and_routepoints, compress_Route, build_agv_route_from_sequence
        
        # Lösche nur Sequenzen des betroffenen AGVs
        # UAV-Sequenzen: Prüfe über assign_order.agv_id
        sequences_to_delete = [seq_id for seq_id, uav_seq in solution.uav_sequences.items() 
                               if uav_seq.assign_order and uav_seq.assign_order.agv_id == donor_agv_id]
        for seq_id in sequences_to_delete:
            del solution.uav_sequences[seq_id]
        
        # AGV-Sequenzen: Haben AGV_id Attribut
        sequences_to_delete = [seq_id for seq_id, agv_seq in solution.agv_sequences.items() 
                               if agv_seq.AGV_id == donor_agv_id]
        for seq_id in sequences_to_delete:
            del solution.agv_sequences[seq_id]
        
        # Hole Sequenz des betroffenen AGVs
        seq = solution.order_sequence.get(donor_agv_id, [])

        # Sequenzen für das betroffene AGV neu aufbauen
        for order_id in seq:
            existing_oa = solution.order_assignments.get(order_id)
            order_obj = existing_oa.order if existing_oa else orders.get(order_id)

            if not order_obj:
                continue

            order_earliest_start = float(order_obj.time_window[0]) if order_obj.time_window else 0.0

            new_oa, order_uav_seqs, order_agv_seqs, rp_pick, rp_del = build_oa_seqs_and_routepoints(
                order=order_obj,
                selected_agv_id=donor_agv_id,
                uavs=uavs,
                anchor_points=anchor_points,
                rng=rng,
                distance_matrix=distance_matrix,
                earliest_start=order_earliest_start,
                existing_assignment=existing_oa,
            )

            solution.order_assignments[order_id] = new_oa
            solution.uav_sequences.update(order_uav_seqs)
            solution.agv_sequences.update(order_agv_seqs)

        # Route mit Batch-Logik aufbauen
        solution.agv_routes[donor_agv_id] = build_agv_route_from_sequence(
            agv_id=donor_agv_id,
            solution=solution,
            agvs=agvs,
            anchor_points=anchor_points,
            distance_matrix=distance_matrix,
        )

        # ── Alt (naive Einzelroute) ───────────────────────────────────────────────────────
        # Um zurückzuschalten: build_agv_route_from_sequence oben auskommentieren und
        # compress_Route(solution) einkommentieren:
        # compress_Route(solution)
        # ─────────────────────────────────────────────────────────────────────────────────

        return solution


