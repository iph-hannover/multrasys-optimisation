from dataclasses import dataclass, field
from typing import Dict, List, Tuple, Optional
import pandas as pd
from typing import NamedTuple, Union



@dataclass
class Station:
    id: str
    number: int                 # Eindeutige Nummer zum Iterieren
    uav_only: bool              # Gibt an, ob die Station nur per UAV erreichbar ist
    anchor_id: str = ""         # Fest zugeordneter AnchorPoint (nur relevant wenn uav_only=True)

    def __repr__(self):
        return (f"Station(ID={self.id}, "
                f"Number={self.number}, UAV_Only={self.uav_only}, AnchorID={self.anchor_id})")



@dataclass
class AnchorPoint:
    id: str
    number: int                 # Eindeutige Nummer zum Iterieren
    max_fly_levels: int         # Anzahl der Flugebenen, die dieser Ankerpunkt hat
    agv_slots: int

    def __repr__(self):
        return (f"AnchorPoint(ID={self.id}, Number={self.number}, max_fly_levels={self.max_fly_levels}, "
                f"agv_slots={self.agv_slots})")


@dataclass
class Order:
    number: int                 # Unique iterator for the order
    id: str                     # Unique identifier
    source_id: str              # Source_id 
    source: Station             # Source
    sink_id: str                # Sink_id
    sink: Station               # Sink
    time_window: tuple          # (earliest_start, latest_end)
    status: str                 # z.B. "offen", "in_bearbeitung", "abgeschlossen"
    location: str               # z.B. "on AGV1", "on UAV2", "at StationX", "at AnchorY"
    
    ##ggf. hinzufügen: sink/source execution_system & sink_anchor/source_anchor
    
    def update_order_status(self, event: str):
        """
        Update the status of the order based on the current event.

        Args:
            event (str): The event that occurred. Possible values:
                - "uav_pickup": UAV picked up the material from the source.
                - "uav_delivery": UAV delivered the material to the sink.
                - "agv_pickup": AGV picked up the material from the UAV.
                - "agv_delivery": AGV delivered the material to the sink.
        """
        if event == "uav_pickup":
            if self.status == "pending":
                self.status = "on_uav"
        elif event == "uav_delivery":
            if self.status == "on_uav":
                self.status = "pending"  # Material is now at the sink, waiting for AGV
        elif event == "agv_pickup":
            if self.status == "pending":
                self.status = "on_agv"
        elif event == "agv_delivery":
            if self.status == "on_agv":
                self.status = "completed"
        else:
            raise ValueError(f"Unknown event: {event}")
        
@dataclass
class OrderAssignment:
    order: Order
    pickup_uav_id: str
    delivery_uav_id: str
    agv_id: str
    pickup_anchor: str
    actual_pickup_time: float
    delivery_anchor: str
    actual_delivery_time: float
    penalty_cost: float  # Kosten für verspätete Abholung oder Lieferung

        

@dataclass
class UAV:
    number: int                         # Unique iterator
    id: str                             # Unique identifier
    agv_id: str                         # AGV to which the uav is assigned
    loading_time: float                 # Loading time in seconds
    unloading_time: float               # Unloading time in seconds
    speed_loaded: float                 # Speed when loaded in m/s
    speed_unloaded: float               # Speed when unloaded in m/s
    battery_capacity: float             # Battery capacity in Ah    
    consumption_rate_loaded: float      # Energy consumption rate in A when loaded
    consumption_rate_unloaded: float    # Energy consumption rate in A when unloaded
    battery_level: float                # Akkustand
    min_battery_level: float            # Minimaler Akkustand
    charging_rate: float                # Charging rate in A
    state: str = "idle"                 # Initial state of the uav "flying_loaded" "flying_unloaded"


    def update_uav_state(self, current_point: tuple, next_point: tuple):
        
        """Update the state of the uav based on its current and next position."""
        if current_point in self.pickup_points:
            self.state = "flying_loaded"
        elif current_point in self.delivery_points:
            self.state = "flying_unloaded"
        elif current_point in self.charging_points:
            self.state = "charging"
        else:
            self.state = "idle"
            
     
    def get_speed(self, loaded: bool) -> float:
        return self.speed_loaded if loaded else self.speed_unloaded

    def get_consumption_rate(self, loaded: bool) -> float:
        return self.consumption_rate_loaded if loaded else self.consumption_rate_unloaded       
    
    def update_battery_level(self, energy_consumed: float) -> None:
        """Aktualisiere den Akkustand des UAVs."""
        self.battery_level -= energy_consumed

    def __hash__(self):
        return hash(self.id)

    def __eq__(self, other):
        if not isinstance(other, UAV):
            return False
        return self.id == other.id



@dataclass
class AGV:
    number: int                                 # Unique iterator
    id: str                                     # Unique identifier
    assigned_uav_ids: List[str]                 # liste mit zugeordnete UAV
    start_position: str                         # Startposition des AGVs    
    capacity: float                             # Capacity in stück    
    #current_position: str                       # Aktueller Standort   
    speed: float                                # Speed in m/s  
    unloading_time: float                       # Unloading time in seconds
    loading_time: float                         # Loading time in seconds
    battery_capacity: float                     # Battery capacity in Ah
    battery_level: float                        # initial battery level in Ah 
    consumption_rate_driving: float             # Energy consumption rate in kwh/h
    consumption_rate_idle: float                # Energy consumption rate when idle in kwh/h
    state: str = "idle"                         # Initial state of the AGV   "idle"  "driving" "charging"
    
    def update_agv_state(self, is_driving: bool, is_charging: bool):
        """
        Update the state of the AGV based on its current activity.
        :param is_driving: True if the AGV is currently driving.
        :param is_charging: True if the AGV is currently charging.
        """
        if is_charging:
            self.state = "charging"
        elif is_driving:
            self.state = "driving"
        else:
            self.state = "idle"
    
    def update_battery_level(self, energy_consumed: float) -> None:
        """Aktualisiere den Akkustand des AGVs."""
        self.battery_level -= energy_consumed

    def check_battery_level(self) -> bool:
        """Prüft, ob der Akkustand ausreicht, um weiterzufahren."""
        return self.battery_level >= self.min_battery_level

    def charge_battery(self, charging_time: float) -> None:
        """Lädt das AGV-Batterie, um die Akkukapazität zu erhöhen."""
        self.battery_level += self.charging_rate * charging_time

    def get_energy_consumption_rate(self) -> float:
        """
        Return the energy consumption rate based on the current state.
        :return: Energy consumption rate in Ah/s.
        """
        if self.state == "driving":
            return self.consumption_rate_driving
        elif self.state == "idle":
            return self.consumption_rate_idle
        elif self.state == "charging":
            return -self.charging_rate  # Negative value indicates charging
        else:
            return 0.0  # Default fallback

    def __hash__(self):
        return hash(self.id)

    def __eq__(self, other):
        if not isinstance(other, AGV):
            return False
        return self.id == other.id




@dataclass
class AGV_RoutePoint:
    Point: str  # Station or AnchorPoint
    is_anchor: bool
    assigned_orders: List[OrderAssignment]  # Order associated with this route point
    UAV_Sequence_ids: List[str]  # List of UAV sequence IDs associated with this route point
    AGV_Sequence_ids: List[str]  # List of AGV sequence IDs associated with this route point
    ArrivalTime: float
    DepartureTime: float
    agv_slots: int              # Anzahl der AGV-Slots an diesem Ankerpunkt
    max_fly_levels: int         # Anzahl der Flugebenen, die dieser Ankerpunkt hat
    assigned_agv_slot: Optional[int] = None  # Der zugewiesene AGV-Slot (0-basiert), None wenn keine Zuweisung oder keine Anchor
    

    def __repr__(self):
        return (f"AnchorPoint(ID={self.id}, Number={self.number},"
                f"agv_slots={self.agv_slots}, coordinates={self.coordinates})")
    

@dataclass
class UAV_Sequence:
    Seq_id: str  # Unique identifier for the sequence
    UAV_id: str  # Unique identifier for the UAV used for the sequence
    assigned_fly_level: int # Index der zugewiesenen Flugebene (None = nicht zugewiesen)
    assign_order: OrderAssignment  # Order associated with this UAV sequence
    anchor: str  # Anchor point for the UAV sequence
    station: str  # Station
    Role: str  # 'pickup' or 'delivery'
    StartTime: float
    EndTime: float
    # Timing-Single-Source für Lastzustände: wird in timing.py auf finalen Sequenzzeiten gesetzt
    loaded_start_time: Optional[float] = None
    loaded_end_time: Optional[float] = None
    unloaded_start_time: Optional[float] = None
    unloaded_end_time: Optional[float] = None
    loaded_duration: float = 0.0
    unloaded_duration: float = 0.0
    
@dataclass
class AGV_Sequence:
    Seq_id: str  # Unique identifier for the sequence
    AGV_id: str  # Unique identifier for the UAV used for the sequence
    assign_order: OrderAssignment  # Order associated with this AGV-sequence
    station: str  # Station
    Role: str  # 'pickup' or 'delivery'
    StartTime: float
    EndTime: float
    
    
@dataclass 
class EnergyRecord:
    start_time: float
    battery_level_start: float
    end_time: float
    battery_level_end: float
    point: Optional[AGV_RoutePoint] # Charging location (anchor point)
    order: Optional[Order]  # Order associated with the charging operation, if any
    reason: str  # e.g., "normal charging", "waiting for min_charge", etc.    

@dataclass
class Solution:
    agv_routes: Dict[str, List[AGV_RoutePoint]]  # AGV_id -> list of anchor points and stations
    uav_sequences: Dict[str, UAV_Sequence]       # Sequence_id -> all UAV Sequences
    agv_sequences: Dict[str, AGV_Sequence]       # Sequence_id -> all AGV Sequences
    order_assignments: Dict[str, OrderAssignment]  # Order_id -> OrderAssignment (genau eins pro Order)
    uav_agv_assignments: Dict[str, str]          # uav_id -> AGV_id Zuordnung
    order_sequence: Dict[str, List[str]] = None  # AGV_id -> Liste von OrderAssignment IDs in Reihenfolge
    fitness: float = float('inf')
    fitness_components: Dict[str, float] = None  # Breakdown der Fitness-Komponenten
    EnergyConsumption: Dict[str, float] = None   # Aggregierte Energieverbräuche (legacy, abgeleitet aus Tracking)
    UAV_energy_tracking: Dict[str, List[EnergyRecord]] = None  # UAV_ID -> Liste von EnergyRecord (Ladung + Flugverbrauch)
    AGV_energy_tracking: Dict[str, List[EnergyRecord]] = None  # AGV_ID -> Liste von EnergyRecord (Fahrtverbrauch + induktive Abgabe an UAV)
    _fitness_calculator: object = None           # Referenz auf FitnessCalculator
    subsystem_utilization: Dict[str, Dict[str, float]] = None  # Auslastung je Subsystem mit Kennzahlen: {'temporal': x, 'capacity': y}
    anchor_points: Dict[str, AnchorPoint] = None # Ankerpunkte
    _validation_errors: List[str] = None         # Liste der Validierungsfehler (leer = gültig)
    created_by: str = "initial"                  # Herkunft: "initial", "reseeding", "Intra-AGV Relocate", etc.

    def __init__(self, agv_routes: Dict, uav_sequences: Dict, agv_sequences: Dict,
                 order_assignments: Dict[str, OrderAssignment],
                 uav_agv_assignments: Dict, EnergyConsumption: Dict,
                 anchor_points: Dict, fitness: float = 0.0, solution_uid: Optional[str] = None,
                 order_sequence: Optional[Dict[str, List[str]]] = None) -> None:
        """Initialisiert eine neue Lösung. Erwartet bereits vollständig konstruierte Dataclasses.
        Es gibt genau EIN OrderAssignment pro Order-ID. Das Dict dient dem schnellen Zugriff.
        """
        self.agv_routes = agv_routes
        self.uav_sequences = uav_sequences
        self.agv_sequences = agv_sequences
        self.order_assignments = order_assignments  # strikt: Dict[str, OrderAssignment]
        self.order_sequence = order_sequence or {}  # AGV_id -> Liste von Order IDs
        self.uav_agv_assignments = uav_agv_assignments
        self.fitness = fitness
        self.EnergyConsumption = EnergyConsumption or {}
        # Neue Tracker initialisieren
        self.UAV_energy_tracking = {}
        self.AGV_energy_tracking = {}
        self._fitness_calculator = None
        self.subsystem_utilization = {}
        self.anchor_points = anchor_points
        # Validierungsfehler-Liste initial leer halten (klarere Typisierung, kein getattr nötig)
        self._validation_errors = []
        self._skip_finalization = False  # Operator setzt True wenn keine Änderung nötig
        # Eindeutige ID (für Logging über mehrere Lösungen) – wenn nicht gesetzt generieren
        try:
            import uuid
            self.solution_uid = solution_uid or str(uuid.uuid4())
        except Exception:
            self.solution_uid = solution_uid or "no-uuid"
        # Herkunft standardmäßig "initial" (wird später gesetzt)
        self.created_by = "initial"

    def set_fitness_calculator(self, fitness_calculator):
        """Setzt den Fitness-Calculator für diese Lösung."""
        if fitness_calculator is None:
            raise ValueError("FitnessCalculator kann nicht None sein!")
        self._fitness_calculator = fitness_calculator

    def calculate_fitness(self):
        """Berechnet die Fitness für diese Lösung."""
        if self._fitness_calculator is None:
            raise AttributeError("FitnessCalculator wurde nicht gesetzt. Bitte setze den FitnessCalculator mit 'set_fitness_calculator'.")
        return self._fitness_calculator.calculate_fitness(self)


@dataclass
class Generation:
    generation_number: int
    best_fitness: float
    average_fitness: float
    worst_fitness: float
    valid_solutions: int
    total_solutions: int
    best_solution: Solution


@dataclass
class IterationPerformance:
    """
    Performance-Tracking für eine einzelne Iteration des Algorithmus.
    
    Metriken pro Iteration:
    -----------------------
    - Zeitmetriken: Dauer verschiedener Phasen
    - Qualitätsmetriken: Fitness-Werte und Verbesserungen
    - Effizienzmetriken: Erfolgsraten und Kandidaten-Evaluierung
    - Populationsmetriken: Diversität und Unique-Lösungen
    """
    iteration_number: int
    
    # ===== Zeitmetriken =====
    iteration_duration: float = 0.0                    # Gesamtdauer dieser Iteration (s)
    local_search_duration: float = 0.0                 # Zeit für lokale Suche (s)
    finalization_duration: float = 0.0                 # Zeit für Finalisierung (Timing + Validierung + Fitness) (s)
    reseed_duration: float = 0.0                       # Zeit für Reseed-Operationen (s)
    avg_solution_duration: float = 0.0                 # Durchschnittliche Zeit pro Lösung (s)
    
    # ===== Lösungsmetriken =====
    generated_solutions: int = 0                       # Anzahl generierter Lösungen
    valid_solutions: int = 0                           # Anzahl valider Lösungen (ohne Validierungsfehler)
    invalid_solutions: int = 0                         # Anzahl invalider Lösungen
    skipped_solutions: int = 0                         # Anzahl übersprungener Lösungen (Operator hat keine Änderung gemacht)
    
    # ===== Qualitätsmetriken =====
    best_fitness: float = float('inf')                 # Beste Fitness dieser Iteration
    worst_fitness: float = float('inf')                # Schlechteste Fitness dieser Iteration
    avg_population_fitness: float = float('inf')       # Durchschnittliche Fitness der gesamten Population (nicht nur Top-K)
    top_k_size: int = 0                                # Größe der Top-K Population
    top_10_fitness: List[float] = field(default_factory=list)  # Fitness der besten 10 Lösungen
    
    # ===== Verbesserungsmetriken =====
    improved_solutions: int = 0                        # Anzahl verbesserter Lösungen (Fitness gesunken)
    worsened_solutions: int = 0                        # Anzahl verschlechterter Lösungen (Fitness gestiegen)
    stagnant_solutions: int = 0                        # Anzahl stagnierter Lösungen (Fitness gleich)
    fitness_improvement: float = 0.0                   # Absolute Fitness-Verbesserung gegenüber vorheriger Iteration
    relative_improvement: float = 0.0                  # Relative Fitness-Verbesserung (%)
    
    # ===== Effizienzmetriken lokale Suche =====
    local_search_candidates: int = 0                   # Anzahl evaluierter Kandidaten in lokaler Suche
    local_search_accepted: int = 0                     # Anzahl akzeptierter Moves
    local_search_rejected: int = 0                     # Anzahl verworfener Moves
    capacity_filter_rejects: int = 0                   # Anzahl durch Kapazitätsprüfung verworfener Kandidaten
    
    # Erfolgsrate pro Operator-Typ (A1, A2, B1, B2, C1, C2)
    operator_success_rate: Dict[str, Tuple[int, int]] = field(default_factory=dict)  # {operator: (accepted, total)}
    
    # ===== Populationsmetriken =====
    fitness_std_dev: float = 0.0                       # Standardabweichung der Fitness (Diversitätsmaß)
    unique_solutions: int = 0                          # Anzahl einzigartiger Lösungen (basierend auf Order-Sequenzen)
    solution_origins: Dict[str, int] = field(default_factory=dict)  # Herkunft der Lösungen: {"initial": 10, "Intra-AGV": 5, ...}
    
    # ===== Stagnationsmetriken =====
    is_improvement: bool = False                       # Gab es eine Verbesserung gegenüber vorheriger Iteration?
    stagnation_counter: int = 0                        # Anzahl Iterationen ohne Verbesserung
    
    # ===== Opportunity-Cost-Metriken =====
    avg_time_per_valid_solution: float = 0.0           # Durchschnittliche Zeit zur Generierung einer validen Lösung (s)
    alternative_solutions_possible: float = 0.0        # Wie viele Lösungen hätte man statt lokaler Suche generieren können?


@dataclass
class AlgorithmPerformance:
    """
    Gesamt-Performance-Tracking für einen kompletten Algorithmus-Durchlauf.
    
    Aggregierte Metriken:
    ---------------------
    - Gesamtlaufzeit und Phase-Zeiten
    - Beste/Schlechteste/Durchschnittliche Metriken über alle Iterationen
    - Konvergenzgeschwindigkeit und Verbesserungsraten
    - Detaillierte Iterations-Historie
    """
    # ===== Grundinformationen =====
    algorithm_name: str = "Algorithm"
    start_time: float = 0.0                            # Start-Zeitstempel (Unix-Zeit)
    end_time: float = 0.0                              # End-Zeitstempel (Unix-Zeit)
    
    # ===== Gesamtlaufzeit-Metriken =====
    total_duration: float = 0.0                        # Gesamtlaufzeit des Algorithmus (s)
    initial_population_duration: float = 0.0           # Zeit für Initialpopulation (s)
    total_iterations: int = 0                          # Gesamtzahl der Iterationen
    avg_iteration_duration: float = 0.0                # Durchschnittliche Dauer pro Iteration (s)
    
    # ===== Aggregierte Zeitmetriken =====
    total_local_search_duration: float = 0.0           # Gesamtzeit für alle lokalen Suchen (s)
    total_finalization_duration: float = 0.0           # Gesamtzeit für alle Finalisierungen (s)
    total_reseed_duration: float = 0.0                 # Gesamtzeit für alle Reseed-Operationen (s)
    avg_local_search_duration: float = 0.0             # Durchschnittliche Zeit pro lokaler Suche (s)
    avg_solution_duration: float = 0.0                 # Durchschnittliche Zeit pro Lösung (s)
    
    # ===== Aggregierte Lösungsmetriken =====
    total_generated_solutions: int = 0                 # Gesamtzahl generierter Lösungen
    total_valid_solutions: int = 0                     # Gesamtzahl valider Lösungen
    total_invalid_solutions: int = 0                   # Gesamtzahl invalider Lösungen
    total_skipped_solutions: int = 0                   # Gesamtzahl übersprungener Lösungen
    valid_solution_rate: float = 0.0                   # Anteil valider Lösungen (%)
    
    # ===== Beste Ergebnisse =====
    best_fitness_overall: float = float('inf')         # Beste Fitness über alle Iterationen
    best_fitness_iteration: int = 0                    # Iteration mit bester Fitness
    final_top_k_size: int = 0                          # Finale Top-K Populationsgröße
    
    # ===== Konvergenzmetriken =====
    total_improvements: int = 0                        # Anzahl Iterationen mit Verbesserung
    total_stagnations: int = 0                         # Anzahl Iterationen ohne Verbesserung
    improvement_rate: float = 0.0                      # Anteil Iterationen mit Verbesserung (%)
    max_stagnation_streak: int = 0                     # Längste Stagnations-Phase
    
    # ===== Aggregierte Effizienzmetriken =====
    total_local_search_candidates: int = 0             # Gesamtzahl evaluierter Kandidaten
    total_local_search_accepted: int = 0               # Gesamtzahl akzeptierter Moves
    total_capacity_filter_rejects: int = 0             # Gesamtzahl durch Kapazität verworfener Kandidaten
    local_search_success_rate: float = 0.0             # Erfolgsrate lokaler Suche (%)
    
    # Aggregierte Erfolgsraten pro Operator
    operator_success_rate_aggregated: Dict[str, Tuple[int, int]] = field(default_factory=dict)  # {operator: (accepted, total)}
    
    # ===== Diversitätsmetriken =====
    avg_fitness_std_dev: float = 0.0                   # Durchschnittliche Fitness-Standardabweichung
    avg_unique_solutions: float = 0.0                  # Durchschnittliche Anzahl einzigartiger Lösungen
    
    # ===== Opportunity-Cost-Metriken =====
    avg_time_per_valid_solution: float = 0.0           # Durchschnittliche Zeit zur Generierung einer validen Lösung (s)
    total_alternative_solutions_possible: float = 0.0  # Gesamtzahl alternativer Lösungen statt aller lokalen Suchen
    
    # ===== Reseeding-Metriken =====
    total_reseed_events: int = 0                       # Anzahl Reseeding-Ereignisse
    total_reseed_solutions_generated: int = 0          # Anzahl generierter Reseed-Lösungen
    total_reseed_solutions_to_top_k: int = 0           # Anzahl Reseed-Lösungen die es in Top-K geschafft haben
    reseed_to_top_k_rate: float = 0.0                  # Anteil Reseed-Lösungen in Top-K (%)
    
    # ===== Iterations-Historie =====
    iterations: List[IterationPerformance] = field(default_factory=list)  # Liste aller Iterationen
    
    def add_iteration(self, iteration: IterationPerformance) -> None:
        """Füge eine Iteration zur Historie hinzu und aktualisiere aggregierte Metriken."""
        self.iterations.append(iteration)
        self.total_iterations = len(self.iterations)
        
        # Aktualisiere aggregierte Metriken
        if iteration.is_improvement:
            self.total_improvements += 1
        else:
            self.total_stagnations += 1
        
        # Beste Fitness tracken
        if iteration.best_fitness < self.best_fitness_overall:
            self.best_fitness_overall = iteration.best_fitness
            self.best_fitness_iteration = iteration.iteration_number
    
    def finalize(self) -> None:
        """Berechne finale aggregierte Metriken nach Abschluss des Algorithmus."""
        # Berechne Reseeding-Rate
        if self.total_reseed_solutions_generated > 0:
            self.reseed_to_top_k_rate = (self.total_reseed_solutions_to_top_k / self.total_reseed_solutions_generated) * 100.0
        if not self.iterations:
            return
        
        # Zeitmetriken
        self.avg_iteration_duration = sum(i.iteration_duration for i in self.iterations) / len(self.iterations)
        self.total_local_search_duration = sum(i.local_search_duration for i in self.iterations)
        self.total_finalization_duration = sum(i.finalization_duration for i in self.iterations)
        self.total_reseed_duration = sum(i.reseed_duration for i in self.iterations)
        self.avg_local_search_duration = self.total_local_search_duration / len(self.iterations)
        self.avg_solution_duration = sum(i.avg_solution_duration for i in self.iterations) / len(self.iterations)
        
        # Lösungsmetriken
        self.total_generated_solutions = sum(i.generated_solutions for i in self.iterations)
        self.total_valid_solutions = sum(i.valid_solutions for i in self.iterations)
        self.total_invalid_solutions = sum(i.invalid_solutions for i in self.iterations)
        self.total_skipped_solutions = sum(i.skipped_solutions for i in self.iterations)
        total = self.total_generated_solutions
        self.valid_solution_rate = (self.total_valid_solutions / total * 100.0) if total > 0 else 0.0
        
        # Konvergenzmetriken
        self.improvement_rate = (self.total_improvements / len(self.iterations) * 100.0)
        
        # Stagnations-Streak
        current_streak = 0
        max_streak = 0
        for i in self.iterations:
            if i.is_improvement:
                current_streak = 0
            else:
                current_streak += 1
                max_streak = max(max_streak, current_streak)
        self.max_stagnation_streak = max_streak
        
        # Effizienzmetriken
        self.total_local_search_candidates = sum(i.local_search_candidates for i in self.iterations)
        self.total_local_search_accepted = sum(i.local_search_accepted for i in self.iterations)
        self.total_capacity_filter_rejects = sum(i.capacity_filter_rejects for i in self.iterations)
        total_cand = self.total_local_search_candidates
        self.local_search_success_rate = (self.total_local_search_accepted / total_cand * 100.0) if total_cand > 0 else 0.0
        
        # Operator-Erfolgsraten aggregieren
        operator_stats = {}
        for iteration in self.iterations:
            for op, (accepted, total) in iteration.operator_success_rate.items():
                if op not in operator_stats:
                    operator_stats[op] = [0, 0]
                operator_stats[op][0] += accepted
                operator_stats[op][1] += total
        self.operator_success_rate_aggregated = {op: tuple(stats) for op, stats in operator_stats.items()}
        
        # Diversitätsmetriken
        self.avg_fitness_std_dev = sum(i.fitness_std_dev for i in self.iterations) / len(self.iterations)
        self.avg_unique_solutions = sum(i.unique_solutions for i in self.iterations) / len(self.iterations)
        
        # Opportunity-Cost-Metriken
        valid_times = [i.avg_time_per_valid_solution for i in self.iterations if i.avg_time_per_valid_solution > 0]
        if valid_times:
            self.avg_time_per_valid_solution = sum(valid_times) / len(valid_times)
        self.total_alternative_solutions_possible = sum(i.alternative_solutions_possible for i in self.iterations)
        
        # Gesamtdauer
        self.total_duration = self.end_time - self.start_time
        
        # Top-K
        if self.iterations:
            self.final_top_k_size = self.iterations[-1].top_k_size


# =============================================================================
# Local Search Result (für detailliertes Tracking der lokalen Suche)
# =============================================================================

@dataclass
class LocalSearchResult:
    """
    Ergebnis einer lokalen Suche mit detaillierten Metriken.
    
    Ermöglicht präzise Analyse welche Moves generiert, versucht, 
    akzeptiert oder verworfen wurden.
    """
    # Akzeptierte Lösungen
    improved_solutions: List[Solution] = field(default_factory=list)
    
    # Kandidaten-Statistiken
    candidates_generated: int = 0          # Alle generierten Move-Versuche
    candidates_valid: int = 0              # Davon ohne Validation Errors
    candidates_improved: int = 0           # Davon besser als Basis
    candidates_worsened: int = 0           # Davon schlechter als Basis
    candidates_stagnant: int = 0           # Davon gleich wie Basis
    
    # Filter-Statistiken
    capacity_filter_rejects: int = 0       # Durch Kapazitätsfilter verworfen
    validation_errors: int = 0             # Validierungsfehler
    reconstruction_failures: int = 0       # Fehler beim Neuaufbau
    
    # Operator-Statistiken: Operator-Name -> (accepted, total)
    operator_stats: Dict[str, Tuple[int, int]] = field(default_factory=dict)
    
    def get_success_rate(self) -> float:
        """Erfolgsrate: akzeptierte / generierte Kandidaten."""
        if self.candidates_generated == 0:
            return 0.0
        return (self.candidates_improved / self.candidates_generated) * 100.0
    
    def get_operator_success_rate(self, operator: str) -> float:
        """Erfolgsrate eines bestimmten Operators."""
        if operator not in self.operator_stats:
            return 0.0
        accepted, total = self.operator_stats[operator]
        if total == 0:
            return 0.0
        return (accepted / total) * 100.0