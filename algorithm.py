# algorithm.py
from __future__ import annotations
import copy
import logging
import random
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from collections import Counter, defaultdict
import pandas as pd
import numpy as np
from models import Solution, Order, AGV, UAV, AnchorPoint, Station, Generation, AlgorithmPerformance, IterationPerformance, LocalSearchResult
from solution_generator import generate_random_solution, compress_Route,generate_capacity_aware_solution, build_oa_seqs_and_routepoints
from timing import generate_timing
from validation import validate_solution
from fitness_calculator import (
    FitnessCalculator,
    compute_uav_utilization,
    compute_agv_utilization,
    compute_uav_capacity_utilization,
    compute_agv_capacity_utilization,
    build_subsystem_utilization,
)
from visualization import plot_orders_by_agv
from performance_tracking import PerformanceTracker, print_performance_summary
from operators import (
    LocalSearchOperator,
    IntraAGVRelocateOperator,
    InterAGVRelocateOperator,
    UAVRelocateOperator,
)

# Optional: schöner Fortschrittsbalken
try:
    from tqdm import tqdm  # type: ignore
except Exception:
    tqdm = None  # type: ignore


@dataclass
class AlgorithmConfig:
    """Minimale Konfiguration für Evolution mit lokaler Suche."""
    # === POPULATIONSGRÖSSEN ===
    initial_population_size: int = 8000         # Anzahl zufällig erzeugter Startlösungen
    population_size: int = 200                  # Beste Lösungen (Working Set)
    top_k: int = 20                             # Top-K für lokale Optimierung
    
    # === EVOLUTION ===
    max_generations: int = 10                   # Maximale Anzahl Generationen
    stagnation_limit: int = 3                   # Reseeding nach X Generationen ohne Verbesserung
    reseeding_ratio: float = 0.5                # % der Population die durch neue Lösungen ersetzt wird
    acceptance_tolerance: float = 0.02          # Toleranz für Acceptance (0.02 = 2% schlechter als worst population)
    
    # === LOKALE OPERATOREN ===
    operator_selection: str = "random"          # Auswahl-Strategie: "random", "weighted", "all", "single"
    operator_weights: Dict[str, float] = None   # Gewichte für weighted selection (None = uniform)
    x_random: float = 0.5                       # Rate für zufällige Order-Auswahl (vs. penalty-basiert)
    intra_rate: float = 0.33                    # Rate für Intra-AGV Relocation
    inter_rate: float = 0.33                    # Rate für Inter-AGV Relocation
                                                 # UAV-Relocate Rate = 1 - intra_rate - inter_rate
    
    # === GRUNDPARAMETER ===
    penalty_rate: float = 1.0                   # Penalty-Faktor (dimensionslos)
    log_level: int = logging.INFO
    order_policy: str = "earliest_start"
    timing_debug: bool = False
    
    # === ENERGIE ===
    energy_costs_per_kwh: float = 0.20
    agv_nominal_voltage: float = 48.0   # Nennspannung AGV in V (Batterie in Ah)
    uav_nominal_voltage: float = 22.2   # Nennspannung UAV in V (Batterie in Ah)

    # === UI ===
    show_progress: bool = True


class Algorithm:
    """Evolutionsalgorithmus mit Population, Selektion, lokaler Optimierung und Reseeding.
    
    Flow:
    -----
    1) Initial Population (N) → Bewerten → Select Best (M) → population
    2) Loop: Generationen (bis max_generations)
       - Select Top-K aus population
       - [PLATZHALTER] Lokale Optimierung auf Top-K
       - Merge: Alte population + neue Lösungen → Sort → Best M
       - Reseeding bei Stagnation
    3) Return beste Lösung
    """

    def __init__(
        self,
        *,
        orders: Dict[str, Order],
        agvs: Dict[str, AGV],
        uavs: Dict[str, UAV],
        distance_matrix: pd.DataFrame,
        stations: Dict[str, Station],
        anchor_points: Dict[str, AnchorPoint],
        config: AlgorithmConfig,
        rng_seed: Optional[int] = 42,
    ) -> None:
        self.orders = orders
        self.agvs = agvs
        self.uavs = uavs
        self.distance_matrix = distance_matrix
        self.stations = stations
        self.anchor_points = anchor_points
        self.cfg = config
        self.rng = random.Random(rng_seed)

        # Logging
        self.logger = logging.getLogger(self.__class__.__name__)
        self.logger.setLevel(self.cfg.log_level)
        
        # Tracking
        self.best: Optional[Solution] = None
        self.best_initial: Optional[Solution] = None  # Beste Lösung nach Initialpopulation (vor Evolution)
        self.population: List[Solution] = []
        self.generations: List[Generation] = []
        self.last_best_fitness: Optional[float] = None
        
        # Performance-Tracking (ersetzt direkte AlgorithmPerformance-Nutzung)
        self.performance_tracker: Optional[PerformanceTracker] = None
        self.performance: Optional[AlgorithmPerformance] = None

        # Fitness-Rechner intern erstellen
        self.fcalc = FitnessCalculator(
            penalty_rate=self.cfg.penalty_rate,
            energy_costs_per_kwh=self.cfg.energy_costs_per_kwh,
            agv_voltage=self.cfg.agv_nominal_voltage,
            uav_voltage=self.cfg.uav_nominal_voltage,
        )
        
        # === LOKALE SUCHOPERATOREN ===
        # Initialisiere alle verfügbaren Operatoren
        self.operators: List[LocalSearchOperator] = [
            IntraAGVRelocateOperator(active=True),   # Verschiebt Aufträge innerhalb eines AGVs
            InterAGVRelocateOperator(active=True),    # Verschiebt Aufträge zwischen AGVs
            UAVRelocateOperator(active=True),         # Tauscht UAV für pickup/delivery
        ]
        
        # Filtere nur aktive Operatoren
        self.active_operators = [op for op in self.operators if op.active]
        
        if not self.active_operators:
            raise ValueError("Mindestens ein Operator muss aktiv sein!")
        
        self.logger.info(f"Initialisiert mit {len(self.active_operators)} aktiven Operatoren: " + 
                        ", ".join([op.name for op in self.active_operators]))

    # =========================================================================
    # Zentrale Solution-Finalisierungs-Pipeline
    # =========================================================================
    
    def create_lightweight_copy(self, solution: Solution) -> Solution:
        """
        Erstellt eine Kopie der Solution mit zurückgesetzten Zeitstempeln.
        
        Die Strukturen (Routen, Sequenzen) werden kopiert, aber alle Zeitstempel
        werden auf 0.0 zurückgesetzt. Dies ermöglicht es lokalen Operatoren,
        die Zuordnungsstruktur zu ändern, ohne die komplette Lösung neu aufzubauen.
        
        Kopiert werden (mit Reset der Zeitstempel):
        - agv_routes (AGV_RoutePoint.ArrivalTime/DepartureTime → 0.0)
        - uav_sequences (UAV_Sequence.StartTime/EndTime → 0.0)
        - agv_sequences (AGV_Sequence.StartTime/EndTime → 0.0)
        - order_assignments (actual_pickup_time/actual_delivery_time/penalty_cost → 0.0)
        - order_sequence (unverändert)
        
        Nach Änderungen muss finalize_solution() aufgerufen werden.
        """
        # 1. Order Assignments kopieren und Zeitstempel zurücksetzen
        new_order_assignments = {}
        for order_id, oa in solution.order_assignments.items():
            new_oa = copy.copy(oa)
            new_oa.actual_pickup_time = 0.0
            new_oa.actual_delivery_time = 0.0
            # penalty_cost NICHT zurücksetzen - wird für Operator-Auswahl benötigt!
            new_order_assignments[order_id] = new_oa
        
        # 2. AGV Routes kopieren und Zeitstempel zurücksetzen
        new_agv_routes = {}
        for agv_id, route in solution.agv_routes.items():
            new_route = []
            for rp in route:
                new_rp = copy.copy(rp)
                new_rp.ArrivalTime = 0.0
                new_rp.DepartureTime = 0.0
                # assigned_orders sind Referenzen auf order_assignments - müssen aktualisiert werden
                new_rp.assigned_orders = [new_order_assignments[oa.order.id] for oa in rp.assigned_orders]
                new_route.append(new_rp)
            new_agv_routes[agv_id] = new_route
        
        # 3. UAV Sequences kopieren und Zeitstempel zurücksetzen
        new_uav_sequences = {}
        for seq_id, seq in solution.uav_sequences.items():
            new_seq = copy.copy(seq)
            new_seq.StartTime = 0.0
            new_seq.EndTime = 0.0
            new_seq.loaded_start_time = None
            new_seq.loaded_end_time = None
            new_seq.unloaded_start_time = None
            new_seq.unloaded_end_time = None
            new_seq.loaded_duration = 0.0
            new_seq.unloaded_duration = 0.0
            # assign_order ist Referenz auf order_assignments - muss aktualisiert werden
            new_seq.assign_order = new_order_assignments[seq.assign_order.order.id]
            new_uav_sequences[seq_id] = new_seq
        
        # 4. AGV Sequences kopieren und Zeitstempel zurücksetzen
        new_agv_sequences = {}
        for seq_id, seq in solution.agv_sequences.items():
            new_seq = copy.copy(seq)
            new_seq.StartTime = 0.0
            new_seq.EndTime = 0.0
            # assign_order ist Referenz auf order_assignments - muss aktualisiert werden
            new_seq.assign_order = new_order_assignments[seq.assign_order.order.id]
            new_agv_sequences[seq_id] = new_seq
        
        # 5. Erstelle neue Solution mit kopierten Strukturen
        light_copy = Solution(
            agv_routes=new_agv_routes,
            uav_sequences=new_uav_sequences,
            agv_sequences=new_agv_sequences,
            order_assignments=new_order_assignments,
            order_sequence=copy.deepcopy(solution.order_sequence),
            uav_agv_assignments=copy.copy(solution.uav_agv_assignments),
            anchor_points=solution.anchor_points,
            fitness=float('inf'),
            EnergyConsumption={}
        )
        
        # Fitness Calculator nach Konstruktion setzen
        light_copy._fitness_calculator = solution._fitness_calculator
        
        return light_copy
    
    
    def finalize_solution(self, solution: Solution, *, debug: bool = False) -> Solution:
        """
        Zentrale Pipeline zur vollständigen Finalisierung einer Solution.
        
        Führt alle notwendigen Schritte in der korrekten Reihenfolge aus:
        1. Routen komprimieren (redundante RoutePoints entfernen)
        2. Timing generieren (alle Zeitpunkte berechnen)
        3. Ressourcen zuweisen (UAV-Fly-Levels + AGV-Slots mit Time-Shifting)
        4. Validierung durchführen (alle Constraints prüfen)
        5. Auslastung berechnen (UAV + AGV Utilization)
        6. Fitness berechnen (finale Bewertung)
        
        Parameter:
        ----------
        solution : Solution
            Die zu finalisierende Lösung (wird in-place modifiziert)
        debug : bool
            Aktiviert zusätzliche Debug-Ausgaben (Standard: False)
        
        Rückgabe:
        ---------
        Solution
            Die finalisierte Lösung (gleiche Referenz wie Input)
        
        Hinweis:
        --------
        Diese Funktion ist die zentrale Schnittstelle für alle Solution-Verarbeitung.
        Sie ersetzt die bisherigen verteilten Aufrufe von generate_timing, validate_solution etc.
        """
        try:
            # Schritt 1: Routen komprimieren (redundante RoutePoints entfernen)
            compress_Route(solution)
            # Schritt 2: Timing generieren (alle Zeitpunkte berechnen)
            # + Inline Ressourcen-Zuweisung (Fly-Levels + AGV-Slots)
            generate_timing(
                solution=solution,
                uavs=self.uavs,
                agvs=self.agvs,
                distance_matrix=self.distance_matrix,
                debug=debug or self.cfg.timing_debug,
            )
            
            # Schritt 3: Prüfe auf Ressourcen-Zuweisungsfehler aus Timing
            # Falls Fly-Levels oder AGV-Slots nicht zuweisbar waren, wurden _validation_errors gesetzt
            if solution._validation_errors:
                # Lösung ist invalide → Fitness auf unendlich
                solution.fitness = float('inf')
                if debug:
                    self.logger.warning(f"Solution has {len(solution._validation_errors)} resource assignment errors during timing")
                    for err in solution._validation_errors[:3]:  # Zeige erste 3 Fehler
                        self.logger.warning(f"  - {err}")
                # Fahre trotzdem fort mit Validierung für vollständige Fehlersammlung
            
            # Schritt 4: Validierung durchführen (ohne erneute Ressourcen-Korrektur)
            validate_solution(
                solution=solution,
                agvs=self.agvs,
                anchors=self.anchor_points,
                uavs=self.uavs
            )
            
            # Schritt 5: Auslastung berechnen (zeitlich + kapazitiv)
            try:
                temporal_uav = compute_uav_utilization(solution)
                temporal_agv = compute_agv_utilization(solution)
                capacity_uav = compute_uav_capacity_utilization(solution, self.uavs, self.distance_matrix)
                capacity_agv = compute_agv_capacity_utilization(solution, self.agvs)
                solution.subsystem_utilization = build_subsystem_utilization(
                    temporal_uav=temporal_uav,
                    temporal_agv=temporal_agv,
                    capacity_uav=capacity_uav,
                    capacity_agv=capacity_agv,
                )
            except Exception as e:
                if debug:
                    self.logger.warning(f"Utilization computation failed: {e}")
            
            # Schritt 6: Fitness berechnen (finale Bewertung)
            solution.set_fitness_calculator(self.fcalc)
            solution.fitness = solution.calculate_fitness()
            
            return solution
            
        except Exception as e:
            # Bei Fehler: Fitness auf unendlich setzen (invalide Lösung)
            solution.fitness = float('inf')
            if debug:
                self.logger.error(f"Solution finalization failed: {e}")
            raise

    def run_light(self) -> Tuple[Solution, AlgorithmPerformance]:
        """Hauptalgorithmus: Population → Evolution → Best Solution."""
        
        # === PERFORMANCE-TRACKING INITIALISIEREN ===
        self.performance_tracker = PerformanceTracker(algorithm_name="UAV-AGV Multi-Depot VRP")
        
        # === PHASE 1: INITIAL POPULATION ===
        print("\n" + "="*80)
        print("PHASE 1: Generiere Initial Population")
        print("="*80)
        
        self.performance_tracker.start_initial_population()
        
        ### SCHRITT 1: Erzeuge Initial Population (zufällige Startlösungen) ###
        N = self.cfg.initial_population_size
        initial_population: List[Solution] = []
        solution_times = []  # Zeitmessung pro Lösung
        
        for _ in self._progress_range(N, "Erzeuge Initial Population"):
            sol_start = time.time()
            sol = generate_random_solution(
                self.orders, self.uavs, self.agvs, self.anchor_points, self.stations,
                order_policy=self.cfg.order_policy,
                distance_matrix=self.distance_matrix,
                rng=self.rng,
            )
            
            # Logging der Routen vor Kompression
            try:
                for agv_id, route_pts in (sol.agv_routes or {}).items():
                    def _fmt_rp(rp):
                        point = str(rp.Point)
                        orders = [str(oa.order.id) for oa in (rp.assigned_orders or [])]
                        return f"{point}[{','.join(orders) if orders else '-'}]"
                    before_str = " -> ".join(_fmt_rp(rp) for rp in route_pts) or "<empty>"
                    self.logger.info(
                        "Before Compression Route AGV %s: %s", agv_id, before_str
                    )
            except Exception:
                pass

            # Logging der Routen nach Kompression
            try:
                for agv_id, route_pts in (sol.agv_routes or {}).items():
                    def _fmt_rp_after(rp):
                        point = str(rp.Point)
                        orders = [str(oa.order.id) for oa in (rp.assigned_orders or [])]
                        return f"{point}[{','.join(orders) if orders else '-'}]"
                    after_str = " -> ".join(_fmt_rp_after(rp) for rp in route_pts) or "<empty>"
                    self.logger.info(
                        "After Compression Route AGV %s: %s", agv_id, after_str
                    )
            except Exception:
                pass

            # Zentrale Pipeline zur Finalisierung der Solution
            try:
                self.finalize_solution(sol, debug=self.cfg.timing_debug)
                
            except Exception as e:
                sol.fitness = float('inf')
                sol._validation_errors = [f"Exception during evaluation: {e}"]
            initial_population.append(sol)
            
            # Zeitmessung
            sol_end = time.time()
            solution_times.append(sol_end - sol_start)

        # === PERFORMANCE-TRACKING: Initialpopulation abgeschlossen ===
        self.performance_tracker.end_initial_population()
        
        # Berechne durchschnittliche Zeit pro valider Lösung (für Opportunity Cost)
        valid_solution_times = [t for i, t in enumerate(solution_times) 
                                if not initial_population[i]._validation_errors and initial_population[i].fitness != float('inf')]
        avg_time_per_valid_solution = sum(valid_solution_times) / len(valid_solution_times) if valid_solution_times else 0.0
        self.performance_tracker.set_avg_time_per_valid_solution(avg_time_per_valid_solution)
        
        ### SCHRITT 2: Statistik und Fehleranalyse der Initial Population ###
        error_counter = Counter()
        for s in initial_population:
            for err in (s._validation_errors or []):
                error_counter[err] += 1
        invalid = sum(1 for s in initial_population if s._validation_errors)
        valid = len(initial_population) - invalid

        valid_solutions = [s for s in initial_population if not s._validation_errors and s.fitness != float('inf')]
        if not valid_solutions:
            self._print_iteration_summary(initial_population, None, self.last_best_fitness, error_counter, valid, invalid)
            
            # === PERFORMANCE-TRACKING: Finalisiere bei Fehler ===
            self.performance_tracker.finalize()
            self.performance = self.performance_tracker.get_performance()
            
            raise RuntimeError("Keine gültige Lösung – Top Fehler: " + ", ".join([f"{e}({c})" for e, c in error_counter.most_common(5)]))
        
        ### SCHRITT 3: Selektion → Beste M Lösungen bilden die Population ###
        valid_solutions.sort(key=lambda s: s.fitness)
        self.population = valid_solutions[: self.cfg.population_size]  # Population = beste M Lösungen
        self.best = self.population[0]
        self.best_initial = self.population[0]  # Snapshot der besten Lösung nach Initialpopulation
        self._print_iteration_summary(initial_population, self.best, self.last_best_fitness, error_counter, valid, invalid)
        self.last_best_fitness = self.best.fitness
        
        
        
        # === PHASE 2: EVOLUTION MIT LOKALER OPTIMIERUNG ===
        if self.cfg.max_generations and self.cfg.max_generations > 0:
            print("\n" + "="*80)
            print(f"PHASE 2: Evolution ({self.cfg.max_generations} Generationen)")
            print("="*80)
            
            stagnation_counter = 0
            last_improvement_gen = 0
            
            for it in range(self.cfg.max_generations):
                # === ITERATIONS-START: Performance-Tracking ===
                prev_best = self.best.fitness
                self.performance_tracker.start_iteration(
                    iteration_number=it + 1,
                    current_best_fitness=prev_best
                )
                
                print(f"\n  Generation {it+1}/{self.cfg.max_generations} | Population: {len(self.population)} | Best: {prev_best:.2f} | Stagnation: {stagnation_counter}")
                
                # === SCHRITT 1: Select Top-K ===
                top_k_solutions = self._select_top_k()
                print(f"    → Top-{self.cfg.top_k} selektiert")
                
                # === SCHRITT 2: Lokale Optimierung auf Top-K (NEUE STRATEGIE) ===
                self.performance_tracker.start_local_search(candidates_count=len(top_k_solutions)) #timestamp Lokale Suche Start
                
                # Bestimme Acceptance-Schwelle (schlechteste Population-Fitness + Toleranz)
                worst_population_fitness = self.population[-1].fitness
                acceptance_threshold = worst_population_fitness * (1.0 + self.cfg.acceptance_tolerance)
                print(f"    → Acceptance-Schwelle: {acceptance_threshold:.2f} (worst: {worst_population_fitness:.2f}, tolerance: {self.cfg.acceptance_tolerance*100:.1f}%)")
                
                improved = []
                
                # === Pro Top-K Lösung ein Kandidat ===
                print(f"    → Generiere {len(top_k_solutions)} 20 neue Kandidaten (je 1 pro Top-K Lösung)")
                print(f"    → Order-Auswahl: {self.cfg.x_random*100:.0f}% zufällig, {(1-self.cfg.x_random)*100:.0f}% penalty-basiert")
                uav_rate = 1.0 - self.cfg.intra_rate - self.cfg.inter_rate
                print(f"    → Operator: {self.cfg.intra_rate*100:.0f}% Intra-AGV, {self.cfg.inter_rate*100:.0f}% Inter-AGV, {uav_rate*100:.0f}% UAV-Relocate")
                
                
                # == Pro Top-K Lösung wird genau 1 Kandidat generiert ==
                # AGV-Counter für gleichverteilte Auswahl (pro Lösung)
                for sol in top_k_solutions:
                    original_fitness = sol.fitness
                    
                    # Zähle generierte Lösung
                    self.performance_tracker.increment_generated()
                    
                    # 1. Erstelle lightweight copy
                    new_sol = self.create_lightweight_copy(sol)     
                    
                    # 2. Wähle Order aus allen Orders
                    if not new_sol.order_assignments:
                        print(f"      • Keine Orders in Lösung → übersprungen")
                        self.performance_tracker.increment_skipped()
                        continue
                    
                    if self.rng.random() < self.cfg.x_random:
                        # Zufällige Auswahl
                        selected_order_id = self.rng.choice(list(new_sol.order_assignments.keys()))
                        selection_method = "random"
                    else:
                        # Penalty-basierte Auswahl (größte Verspätung)
                        max_penalty = -1.0
                        selected_order_id = None
                        for order_id, oa in new_sol.order_assignments.items():
                            penalty = oa.penalty_cost or 0.0
                            if penalty > max_penalty:
                                max_penalty = penalty
                                selected_order_id = order_id
                        
                        if selected_order_id is None:
                            # Fallback: zufällig wenn keine Penalties
                            selected_order_id = self.rng.choice(list(new_sol.order_assignments.keys()))
                            selection_method = "random (no penalties)"
                        else:
                            selection_method = f"penalty ({max_penalty:.2f})"
                    
                    # 3. Hole AGV-ID direkt aus OrderAssignment
                    selected_oa = new_sol.order_assignments[selected_order_id]
                    selected_agv_id = selected_oa.agv_id
                    
                    # 4. Wähle und führe Operator aus (Intra vs. Inter vs. UAV)
                    rand_op = self.rng.random()
                    
                    try:
                        if rand_op < self.cfg.intra_rate:
                            # === INTRA-AGV RELOCATE ===
                            operator = next((op for op in self.active_operators if op.name == "Intra-AGV Relocate"), None)
                            if operator is None:
                                print(f"      • Intra-AGV Operator nicht verfügbar → übersprungen")
                                self.performance_tracker.increment_skipped()
                                continue
                            
                            print(f"      • {operator.name} für Order {selected_order_id} ({selection_method}) auf AGV {selected_agv_id} | Fitness: {original_fitness:.2f}")
                            
                            operator.apply(
                                new_sol,
                                orders=self.orders,
                                agvs=self.agvs,
                                uavs=self.uavs,
                                anchor_points=self.anchor_points,
                                distance_matrix=self.distance_matrix,
                                rng=self.rng,
                                selected_order_id=selected_order_id,
                                target_agv_id=selected_agv_id
                            )
                        
                        elif rand_op < self.cfg.intra_rate + self.cfg.inter_rate:
                            # === INTER-AGV RELOCATE ===
                            operator = next((op for op in self.active_operators if op.name == "Inter-AGV Relocate"), None)
                            if operator is None:
                                print(f"      • Inter-AGV Operator nicht verfügbar → übersprungen")
                                self.performance_tracker.increment_skipped()
                                continue
                            
                            print(f"      • {operator.name} für Order {selected_order_id} ({selection_method}) von AGV {selected_agv_id} | Fitness: {original_fitness:.2f}")
                            
                            operator.apply(
                                new_sol,
                                orders=self.orders,
                                agvs=self.agvs,
                                uavs=self.uavs,
                                anchor_points=self.anchor_points,
                                distance_matrix=self.distance_matrix,
                                rng=self.rng,
                                selected_order_id=selected_order_id,
                                donor_agv_id=selected_agv_id
                            )
                        
                        else:
                            # === UAV RELOCATE ===
                            operator = next((op for op in self.active_operators if op.name == "UAV Relocate"), None)
                            if operator is None:
                                print(f"      • UAV-Relocate Operator nicht verfügbar → übersprungen")
                                self.performance_tracker.increment_skipped()
                                continue
                            
                            print(f"      • {operator.name} für Order {selected_order_id} ({selection_method}) auf AGV {selected_agv_id} | Fitness: {original_fitness:.2f}")
                            
                            operator.apply(
                                new_sol,
                                orders=self.orders,
                                agvs=self.agvs,
                                uavs=self.uavs,
                                anchor_points=self.anchor_points,
                                distance_matrix=self.distance_matrix,
                                rng=self.rng,
                                selected_order_id=selected_order_id,
                                donor_agv_id=selected_agv_id
                            )
                        
                        # Prüfe ob die Lösung verändert wurde
                        if new_sol._skip_finalization:
                            print(f"        → keine Änderung → übersprungen")
                            self.performance_tracker.increment_skipped()
                            # Zähle als "Stagnation" (keine Änderung)
                            operator.record_result(original_fitness, original_fitness, is_valid=True)
                            continue
                        
                        # Markiere Herkunft
                        new_sol.created_by = f"{operator.name} ({selected_order_id})"
                        
                        # 6. Finalisiere (Timing + Validierung + Fitness)
                        self.finalize_solution(new_sol, debug=self.cfg.timing_debug)
                        
                        # Zeige Validierungsfehler falls vorhanden
                        if new_sol._validation_errors:
                            print(f"        ✗ Invalide Lösung mit {len(new_sol._validation_errors)} Fehlern")
                            self.performance_tracker.increment_invalid()
                            operator.record_result(original_fitness, new_sol.fitness, is_valid=False)
                        else:
                            # Prüfe Acceptance-Kriterium: Besser als Schwelle?
                            if new_sol.fitness != float('inf') and new_sol.fitness <= acceptance_threshold:
                                improved.append(new_sol)
                                
                                # Vergleiche neue Fitness mit Original für Statistik
                                fitness_diff = new_sol.fitness - original_fitness
                                
                                if fitness_diff < -1e-6:  # Verbesserung
                                    print(f"        ✓ Verbesserung: {original_fitness:.2f} → {new_sol.fitness:.2f} (Δ {fitness_diff:.2f})")
                                    self.performance_tracker.increment_improved()
                                elif fitness_diff > 1e-6:  # Verschlechterung (aber akzeptiert!)
                                    print(f"        ⚠ Akzeptiert: {original_fitness:.2f} → {new_sol.fitness:.2f} (Δ +{fitness_diff:.2f})")
                                    self.performance_tracker.increment_worsened()
                                else:  # Stagnation
                                    print(f"        = Keine Änderung: {new_sol.fitness:.2f}")
                                    self.performance_tracker.increment_stagnant()
                                
                                self.performance_tracker.increment_valid()
                                operator.record_result(original_fitness, new_sol.fitness, is_valid=True)
                            else:
                                # Zu schlecht oder invalide → verwerfen
                                if new_sol.fitness == float('inf'):
                                    print(f"        ✗ Invalide Lösung (fitness=inf)")
                                else:
                                    print(f"        ✗ Zu schlecht: {new_sol.fitness:.2f} > Schwelle {acceptance_threshold:.2f}")
                                self.performance_tracker.increment_invalid()
                                operator.record_result(original_fitness, new_sol.fitness, is_valid=False)
                    
                    except Exception as e:
                        print(f"        ✗ Fehler bei Operator/Finalisierung: {e}")
                        import traceback
                        traceback.print_exc()
                        self.performance_tracker.increment_invalid()
                        operator.record_result(original_fitness, float('inf'), is_valid=False)
                
                # Lokale Suche beendet
                self.performance_tracker.end_local_search(accepted_count=len(improved))
                print(f"    → Lokale Optimierung: {len(improved)} valide Kandidaten erzeugt")
                
                # Zeige Operator-Statistiken (immer)
                print(f"    → Operator-Statistiken:")
                for op in self.active_operators:
                    stats = op.get_stats()
                    print(f"       • {stats['name']}: {stats['applied']} angewendet, " +
                          f"{stats['improved']} verbessert ({stats['success_rate']})")
                
                # === SCHRITT 3: Merge + Sort + Select Best M ===
                self.population.extend(improved)
                self.population.sort(key=lambda s: s.fitness)
                self.population = self.population[:self.cfg.population_size]
                self.best = self.population[0]
                
                # === SCHRITT 4: Stagnation Check ===
                if self.best.fitness < prev_best - 1e-6:
                    stagnation_counter = 0
                    last_improvement_gen = it + 1
                    print(f"    ✓ Verbesserung: {prev_best:.2f} → {self.best.fitness:.2f}")
                else:
                    stagnation_counter += 1
                    print(f"    ✗ Keine Verbesserung (Stagnation: {stagnation_counter}/{self.cfg.stagnation_limit})")
                
                # === SCHRITT 5: Reseeding bei Stagnation ===
                if stagnation_counter >= self.cfg.stagnation_limit:
                    # === PERFORMANCE-TRACKING: Reseeding Start ===
                    self.performance_tracker.start_reseed()
                    
                    n_reseed = int(self.cfg.population_size * self.cfg.reseeding_ratio)
                    print(f"    → Reseeding: Ersetze {n_reseed} Lösungen durch neue zufällige")
                    
                    new_solutions = []
                    for _ in range(n_reseed):
                        try:
                            new_sol = generate_random_solution(
                                self.orders, self.uavs, self.agvs, self.anchor_points, self.stations,
                                order_policy=self.cfg.order_policy,
                                distance_matrix=self.distance_matrix,
                                rng=self.rng,
                            )
                            self.finalize_solution(new_sol, debug=self.cfg.timing_debug)
                            if not new_sol._validation_errors and new_sol.fitness != float('inf'):
                                new_sol.created_by = "reseeding"
                                new_solutions.append(new_sol)
                        except:
                            pass
                    
                    # Ersetze schlechteste Lösungen durch neue
                    reseed_to_top_k_count = 0
                    if new_solutions:
                        # Bestimme Top-K Fitness-Schwelle VOR dem Merge
                        top_k_threshold = self.population[self.cfg.top_k - 1].fitness if len(self.population) >= self.cfg.top_k else float('inf')
                        
                        # Zähle wie viele Reseed-Lösungen besser als Top-K Schwelle sind
                        for sol in new_solutions:
                            if sol.fitness < top_k_threshold:
                                reseed_to_top_k_count += 1
                        
                        self.population = self.population[:-len(new_solutions)] + new_solutions
                        self.population.sort(key=lambda s: s.fitness)
                        self.best = self.population[0]
                        print(f"      ✓ {len(new_solutions)} neue Lösungen hinzugefügt ({reseed_to_top_k_count} in Top-{self.cfg.top_k})")
                        stagnation_counter = 0  # Reset nach Reseeding
                    
                    # === PERFORMANCE-TRACKING: Reseeding Ende ===
                    self.performance_tracker.end_reseed(solutions_to_top_k=reseed_to_top_k_count)
                    self.performance_tracker.performance.total_reseed_events += 1
                    self.performance_tracker.performance.total_reseed_solutions_generated += len(new_solutions)
                
                # === ITERATIONS-ENDE: Performance Record erstellen ===
                # Sammle Fitness-Werte für Diversitätsberechnung
                population_fitness_values = [s.fitness for s in self.population]
                
                self.performance_tracker.end_iteration(
                    new_best_fitness=self.best.fitness,
                    population_size=len(self.population),
                    top_k_size=len(top_k_solutions),
                    stagnation_counter=stagnation_counter,
                    population_fitness_values=population_fitness_values,
                    population_solutions=self.population
                )
                
                # Generation-Record speichern
                fits = [s.fitness for s in self.population]
                gen_record = Generation(
                    generation_number=it + 1,
                    best_fitness=self.best.fitness,
                    average_fitness=sum(fits) / len(fits),
                    worst_fitness=max(fits),
                    valid_solutions=len(self.population),
                    total_solutions=len(self.population),
                    best_solution=copy.deepcopy(self.best),
                )
                self.generations.append(gen_record)
        
        # === PERFORMANCE FINALISIEREN ===
        self.performance_tracker.finalize()
        self.performance = self.performance_tracker.get_performance()
        
        # Speichere finale Top-K Größe für Reseeding-Statistiken
        self.performance.final_top_k_size = self.cfg.top_k
        
        # === PERFORMANCE-ZUSAMMENFASSUNG AUSGEBEN ===
        print("\n")
        print_performance_summary(self.performance, operators=self.operators)
        
        return self.best, self.performance

    # =========================================================================
    # HILFSFUNKTIONEN
    # =========================================================================

    def _select_top_k(self) -> List[Solution]:
        """Wählt Top-K Lösungen aus population (aktuell: einfach beste K)."""
        if not self.population:
            return []
        k = min(self.cfg.top_k, len(self.population))
        return self.population[:k]
    

    def _print_iteration_summary(
        self,
        full_pop: List[Solution],
        best: Optional[Solution],
        last_best: Optional[float],
        errors: Counter,
        valid: int,
        invalid: int
    ) -> None:
        """Gibt Zusammenfassung der Iteration aus."""
        total = len(full_pop)
        
        # Tabellarische Übersicht
        header = f"{'Pop':>5} | {'Valid':>5} | {'Invalid':>7} | {'Best':>10} | {'LastBest':>10}"
        best_fit = f"{best.fitness:.4f}" if best else "-"
        last_fit = f"{last_best:.4f}" if last_best is not None else "-"
        row = f"{total:5d} | {valid:5d} | {invalid:7d} | {best_fit:>10} | {last_fit:>10}"
        
        print("\n--- Population Summary ---")
        print(header)
        print(row)
        
        if errors:
            print("Validierungsfehler (Top 5):")
            for err, cnt in errors.most_common(5):
                print(f"  [{cnt:3d}x] {err}")
        
        if best:
            fc = best.fitness_components or {}
            print("\nBest Solution Components:")
            for k in sorted(fc.keys()):
                value = fc[k]
                if isinstance(value, float):
                    print(f"  {k}: {value:.4f}")
                else:
                    print(f"  {k}: {value}")
        print("--------------------------\n")

    def _progress_range(self, total: int, desc: str = "Progress"):
        """Fortschrittsanzeige (nutzt tqdm falls verfügbar)."""
        if not self.cfg.show_progress:
            return range(total)
        
        if tqdm is not None:
            return tqdm(range(total), total=total, desc=desc, unit="sol")
        
        # Fallback: Text-Ladebalken
        def _generator():
            bar_len = 40
            for i in range(total):
                yield i
                filled = int(((i + 1) / max(1, total)) * bar_len)
                bar = "#" * filled + "-" * (bar_len - filled)
                print(f"\r{desc}: [{bar}] {i + 1}/{total}", end="", flush=True)
            print("")
        return _generator()
