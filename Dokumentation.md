# MulTraSys Optimierungsalgorithmus – Technische Dokumentation

**Stand:** April 2026  
**System:** Multi-UAV-AGV Routing-Optimierung für Intralogistik  
**Sprache:** Python 3.x

---

## Inhaltsverzeichnis

1. [Systemüberblick](#1-systemüberblick)
2. [Bibliotheken und Abhängigkeiten](#2-bibliotheken-und-abhängigkeiten)
3. [Datenmodell (models.py)](#3-datenmodell-modelspy)
4. [Lösungsgenerierung (solution_generator.py)](#4-lösungsgenerierung-solution_generatorpy)
5. [Algorithmus-Pipeline (algorithm.py)](#5-algorithmus-pipeline-algorithmpy)
6. [Lokale Suchoperatoren (operators.py)](#6-lokale-suchoperatoren-operatorspy)
7. [Fitness-Berechnung (fitness_calculator.py)](#7-fitness-berechnung-fitness_calculatorpy)
8. [Timing-Simulation (timing.py)](#8-timing-simulation-timingpy)
9. [Validierung (validation.py)](#9-validierung-validationpy)
10. [Datenimport (data_import.py)](#10-datenimport-data_importpy)
11. [Performance-Tracking (performance_tracking.py)](#11-performance-tracking-performance_trackingpy)
12. [Visualisierung und Export (visualization.py)](#12-visualisierung-und-export-visualizationpy)
13. [Gesamte Algorithmus-Pipeline im Detail](#13-gesamte-algorithmus-pipeline-im-detail)
14. [Konfigurationsparameter (AlgorithmConfig)](#14-konfigurationsparameter-algorithmconfig)
15. [Technische Code-Struktur fur spatere Formalisierung](#15-technische-code-struktur-fur-spatere-formalisierung)

---

## 1. Systemüberblick

Das System löst ein **Multi-AGV-Multi-UAV Vehicle Routing Problem (VRP)** mit Zeitfenstern, Energiebeschränkungen und Kapazitätsgrenzen.

### Problemstellung

- Mehrere **AGVs** (Automated Guided Vehicles) fahren auf Routen durch ein Lager
- Jeder AGV trägt mehrere **UAVs** (Drohnen), die Aufträge per Luft transportieren
- Jeder **Auftrag** muss von einem UAV von einer Quellstation zu einer Zielstation transportiert werden
- Der zugehörige AGV dient als mobiler Start- und Landepunkt (Anchor) für die Drohne
- Ziel: Minimierung der **Gesamtstrafkosten** (Verspätungen gegenüber Zeitfenstern)

### Architektur

```
main.py
  └── Algorithm (algorithm.py)
        ├── generate_random_solution / generate_capacity_aware_solution
        │     (solution_generator.py)            → Initiallösungen
        ├── finalize_solution (algorithm.py)
        │     ├── compress_Route (solution_generator.py)
        │     ├── generate_timing (timing.py)    → Globales Event-basiertes Timing
        │     │     └── GlobalResourceTracker    → Fly-Level + AGV-Slot Zuweisung
        │     ├── validate_solution (validation.py)
        │     ├── compute_uav_utilization / compute_agv_utilization
        │     ├── compute_uav_capacity_utilization / compute_agv_capacity_utilization
        │     ├── build_subsystem_utilization
        │     │     (fitness_calculator.py)
        │     └── FitnessCalculator.calculate_fitness (fitness_calculator.py)
        ├── _select_top_k (algorithm.py)          → Top-K Selektion
        ├── Order-Auswahl (penalty/random)         → Auftragswahl
        ├── Operator-Auswahl (intra/inter/uav)     → Operator-Wahl
        │     ├── IntraAGVRelocateOperator (operators.py)
        │     ├── InterAGVRelocateOperator (operators.py)
        │     └── UAVRelocateOperator (operators.py)
        └── PerformanceTracker (performance_tracking.py)
```

---

## 2. Bibliotheken und Abhängigkeiten

### Standardbibliotheken

| Bibliothek | Verwendung |
|------------|-----------|
| `copy` | Tiefes/flaches Kopieren von Solution-Objekten (lightweight copies) |
| `random` | Zufallsoperationen: Lösungsgenerierung, Order-Auswahl, Operator-Wahl |
| `logging` | Strukturiertes Logging auf verschiedenen Leveln (DEBUG, INFO, WARNING) |
| `time` | Zeitmessung für Performance-Tracking (`time.time()`) |
| `heapq` | Prioritätswarteschlange für die globale Event-Queue im Timing |
| `os` | Dateipfad-Operationen, Export-Ordner erstellen |
| `collections.Counter` | Fehleranalyse: Häufigkeitsauszählung von Validierungsfehlern |
| `collections.defaultdict` | Routen-Datenstrukturen mit automatischen Standardwerten |
| `dataclasses` | Datenklassen-Dekorator für alle Modell-Klassen |
| `abc` | Abstrakte Basisklassen für Operatoren (`ABC`, `abstractmethod`) |
| `typing` | Typannotierungen (`Dict`, `List`, `Optional`, `Tuple`, etc.) |
| `datetime` | Zeitstempel für Export-Ordner |
| `uuid` | Eindeutige Lösungs-IDs (`solution_uid`) |

### Drittanbieter-Bibliotheken

| Bibliothek | Version | Verwendung |
|------------|---------|-----------|
| `pandas` | ≥ 1.5 | Distanzmatrix (DataFrame), Excel-Import/-Export, Performance-Tabellen |
| `numpy` | ≥ 1.22 | Statistische Berechnungen (Standardabweichung, Mittelwert) im Performance-Tracking |
| `matplotlib` | ≥ 3.5 | Gantt-Charts, Energie-Timelines, Performance-Diagramme |
| `openpyxl` | ≥ 3.0 | Excel-Datei-Schreiben (via pandas ExcelWriter) |
| `tqdm` | optional | Fortschrittsbalken bei Lösungsgenerierung (Fallback: Text-Balken) |

---

## 3. Datenmodell (models.py)

Die Datei `models.py` enthält alle Datenklassen des Systems. Sie sind als Python `@dataclass` implementiert.

### 3.1 Entitätsklassen

#### `Station`
Repräsentiert einen physischen Ort im Lager, den UAVs anfliegen können.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `id` | str | Eindeutige ID (z.B. "S1", "S5") |
| `number` | int | Laufende Nummer |
| `uav_only` | bool | True = nur per Drohne erreichbar (kein AGV-Direktfahren) |
| `anchor_id` | str | Fest zugeordneter Ankerpunkt (nur relevant wenn `uav_only=True`) |

#### `AnchorPoint`
Ankerposition – fester Punkt im Lager, an dem ein AGV warten kann, während seine UAVs fliegen.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `id` | str | Eindeutige ID (z.B. "A1", "A3") |
| `number` | int | Laufende Nummer |
| `max_fly_levels` | int | Anzahl simultaner Flugebenen (max. gleichzeitig fliegende UAVs) |
| `agv_slots` | int | Anzahl gleichzeitiger AGV-Stellplätze |

#### `Order`
Ein einzelner Transportauftrag: Material von Source zu Sink.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `id` | str | Eindeutige ID (z.B. "ORD_001") |
| `number` | int | Laufende Nummer |
| `source_id` | str | ID der Quellstation |
| `source` | Station | Referenz auf Quellstation |
| `sink_id` | str | ID der Zielstation |
| `sink` | Station | Referenz auf Zielstation |
| `time_window` | tuple | `(earliest_start, latest_end)` in Sekunden |
| `status` | str | Aktueller Status: `"pending"`, `"on_uav"`, `"on_agv"`, `"completed"` |
| `location` | str | Aktueller Aufenthaltsort des Materials |

**Methoden:**
- `update_order_status(event)` – Zustandsautomat für Auftragsfortschritt (Ereignisse: `"uav_pickup"`, `"uav_delivery"`, `"agv_pickup"`, `"agv_delivery"`)

#### `UAV`
Eine Drohne, die einem bestimmten AGV fest zugeordnet ist.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `id` | str | Eindeutige ID (z.B. "U1_A1") |
| `agv_id` | str | AGV, dem die Drohne fest zugewiesen ist |
| `speed_loaded` / `speed_unloaded` | float | Fluggeschwindigkeit beladen/unbeladen in m/s |
| `battery_capacity` | float | Akkukapazität in Ah |
| `battery_level` | float | Initialer Akkustand in Ah |
| `min_battery_level` | float | Mindest-Akkustand (Sicherheitsreserve) in Ah |
| `consumption_rate_loaded` / `_unloaded` | float | Stromverbrauch in A (beladen/unbeladen) |
| `charging_rate` | float | Ladegeschwindigkeit in A (induktives Laden auf AGV) |
| `loading_time` / `unloading_time` | float | Be-/Entladezeit in Sekunden |

**Methoden:**
- `get_speed(loaded)` – Gibt Geschwindigkeit basierend auf Beladungszustand zurück
- `get_consumption_rate(loaded)` – Gibt Verbrauchsrate basierend auf Beladung zurück
- `update_battery_level(energy)` – Reduziert Akkustand

**Wichtig (aktueller Stand):** Es gibt **keinen festen `hover_time`-Parameter** mehr. Stattdessen entsteht zwischen UAV-Sequenzen eine dynamische `idle_time`, die in `timing.py` für induktives Laden genutzt wird.

#### `AGV`
Ein fahrerloses Transportfahrzeug mit fest zugewiesenen UAVs.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `id` | str | Eindeutige ID (z.B. "AGV_1") |
| `assigned_uav_ids` | List[str] | Liste der zugehörigen Drohnen-IDs |
| `start_position` | str | Startposition (Anchor oder Station) |
| `capacity` | float | Anzahl gleichzeitig transportierbarer Einheiten |
| `speed` | float | Fahrgeschwindigkeit in m/s |
| `battery_capacity` | float | AGV-Akkukapazität in Ah |
| `battery_level` | float | Initialer Akkustand in Ah |
| `consumption_rate_driving` | float | Stromverbrauch beim Fahren in kWh/h |
| `consumption_rate_idle` | float | Stromverbrauch im Stillstand in kWh/h |

**Methoden:**
- `update_agv_state(is_driving, is_charging)` – Setzt Zustand (`"driving"` / `"charging"` / `"idle"`)
- `get_energy_consumption_rate()` – Gibt aktuelle Verbrauchsrate basierend auf Zustand zurück
- `update_battery_level(energy)` – Reduziert Akkustand
- `charge_battery(charging_time)` – Erhöht Akkustand

### 3.2 Lösungsstruktur-Klassen

#### `OrderAssignment`
Koppelt einen Auftrag mit den konkreten Ressourcenzuweisungen.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `order` | Order | Referenz auf den Auftrag |
| `pickup_uav_id` | str | Drohne für die Abholung an der Quelle |
| `delivery_uav_id` | str | Drohne für die Lieferung an der Senke |
| `agv_id` | str | Zugeordnetes AGV |
| `pickup_anchor` | str | Ankerpunkt für Abholung |
| `delivery_anchor` | str | Ankerpunkt für Lieferung |
| `actual_pickup_time` | float | Tatsächliche Abholzeit (nach Timing-Simulation) |
| `actual_delivery_time` | float | Tatsächliche Lieferzeit (nach Timing-Simulation) |
| `penalty_cost` | float | Strafkosten bei Verspätung (wird bei Fitness-Berechnung gesetzt) |

#### `AGV_RoutePoint`
Ein Punkt in der AGV-Route – entweder ein Ankerpunkt oder eine Station.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `Point` | str | ID des Punktes (Anchor oder Station) |
| `is_anchor` | bool | True = Ankerpunkt, False = Station |
| `assigned_orders` | List[OrderAssignment] | Aufträge, die an diesem Punkt bearbeitet werden |
| `UAV_Sequence_ids` | List[str] | Zugehörige UAV-Sequenz-IDs |
| `AGV_Sequence_ids` | List[str] | Zugehörige AGV-Sequenz-IDs |
| `ArrivalTime` | float | Ankunftszeit in Sekunden (= Slot-Ankunft bei Anchors, kann durch Time-Shift später sein als physische Fahrzeit-Ankunft) |
| `DepartureTime` | float | Abfahrtszeit in Sekunden |
| `max_fly_levels` | int | Maximale simultane Flugebenen (nur bei Anchor) |
| `agv_slots` | int | Anzahl AGV-Stellplätze (nur bei Anchor) |
| `assigned_agv_slot` | Optional[int] | Zugewiesener Slot (0-basiert), `None` bei Stationen |

#### `UAV_Sequence`
Repräsentiert einen UAV-Flug für einen Auftrag (Pickup oder Delivery).

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `Seq_id` | str | Eindeutige Sequenz-ID |
| `UAV_id` | str | Verwendete Drohne |
| `assigned_fly_level` | str | Zugewiesene Flugebene (z.B. `"A1_Level_1"`) |
| `assign_order` | OrderAssignment | Zugehöriger Auftrag |
| `anchor` | str | Ankerpunkt der Sequenz |
| `station` | str | Station (Source oder Sink) |
| `Role` | str | `"pickup"` oder `"delivery"` |
| `StartTime` | float | Abflugzeit |
| `EndTime` | float | Landezeit |
| `loaded_start_time` / `loaded_end_time` | Optional[float] | Zeitfenster, in dem die UAV den Auftrag tatsächlich beladen trägt |
| `unloaded_start_time` / `unloaded_end_time` | Optional[float] | Zeitfenster für unbeladene Flugphase |
| `loaded_duration` / `unloaded_duration` | float | Dauer der beladenen/unbeladenen Fluganteile |

#### `AGV_Sequence`
Repräsentiert eine AGV-Fahrt zu einer Station für Pickup oder Delivery.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `Seq_id` | str | Eindeutige Sequenz-ID |
| `AGV_id` | str | Verwendetes AGV |
| `assign_order` | OrderAssignment | Zugehöriger Auftrag |
| `station` | str | Zielstation |
| `Role` | str | `"pickup"` oder `"delivery"` |
| `StartTime` / `EndTime` | float | Start- und Endzeit |

#### `EnergyRecord`
Einzelner Energieeintrag für das Tracking von Akkuständen über Zeit.

| Attribut | Typ | Beschreibung |
|----------|-----|-------------|
| `start_time` / `end_time` | float | Zeitintervall in Sekunden |
| `battery_level_start` / `_end` | float | Akkustand zu Beginn/Ende in Ah |
| `point` | Optional[AGV_RoutePoint] | Ort des Ereignisses |
| `order` | Optional[Order] | Zugehöriger Auftrag |
| `reason` | str | Grund: `"drive"`, `"flight energy"`, `"uav induction supply"`, `"idle charging"`, `"initial"` |

#### `Solution`
Zentrale Klasse – repräsentiert eine vollständige Lösungshypothese.

```
Solution
├── agv_routes: Dict[str, List[AGV_RoutePoint]]    # AGV-ID → Routenpunkte
├── uav_sequences: Dict[str, UAV_Sequence]          # Sequenz-ID → UAV-Flüge
├── agv_sequences: Dict[str, AGV_Sequence]          # Sequenz-ID → AGV-Fahrten
├── order_assignments: Dict[str, OrderAssignment]   # Order-ID → Zuweisung
├── order_sequence: Dict[str, List[str]]            # AGV-ID → geordnete Order-IDs (Genotyp)
├── uav_agv_assignments: Dict[str, str]             # UAV-ID → AGV-ID
├── fitness: float                                   # Gesamtbewertung
├── fitness_components: Dict[str, float]            # Aufschlüsselung
├── UAV_energy_tracking: Dict[str, List[EnergyRecord]]
├── AGV_energy_tracking: Dict[str, List[EnergyRecord]]
├── subsystem_utilization: Dict[str, float]
├── anchor_points: Dict[str, AnchorPoint]           # Ankerpunkte
├── solution_uid: str                               # Eindeutige ID (UUID)
├── created_by: str                                 # Herkunft: "initial", "reseeding", Operator-Name
└── _validation_errors: List[str]                   # leer = gültig
```

**Schlüsselmethode:** `calculate_fitness()` – delegiert an den gesetzten `FitnessCalculator`

Das `order_sequence`-Dictionary ist die **Hauptrepräsentation** (Genotyp) der Lösung. Alle anderen Felder (Routen, Sequenzen, Zeitstempel) werden daraus **deterministisch abgeleitet** und im Decoder (Finalisierungspipeline) berechnet.

**Wichtig:** `_skip_finalization = True` kann von Operatoren gesetzt werden, wenn keine strukturelle Änderung stattgefunden hat – die Finalisierungspipeline wird dann übersprungen.

### 3.3 Performance-Klassen

#### `IterationPerformance`
Speichert alle Metriken einer einzelnen Optimierungsgeneration:
- Zeitmetriken (Gesamtdauer, lokale Suche, Finalisierung, Reseeding)
- Lösungsmetriken (generiert, valide, invalide, übersprungen)
- Qualitätsmetriken (beste/schlechteste/Durchschnitts-Fitness)
- Verbesserungsmetriken (verbessert, verschlechtert, stagniert)
- Operator-Erfolgsraten pro Operator-Typ
- Stagnationszähler und Opportunity-Cost-Metriken

#### `AlgorithmPerformance`
Aggregiert alle Iterations-Metriken über den gesamten Algorithmuslauf. Enthält Final-Statistiken zu Konvergenz, Reseeding-Effizienz, Operator-Erfolgsraten und Gesamtlaufzeit.

---

## 4. Lösungsgenerierung (solution_generator.py)

Verantwortlich für das Erzeugen von Initiallösungen und das Rekonstruieren von Routen nach Operator-Änderungen.

### 4.1 `generate_capacity_aware_solution()` / `generate_random_solution()`

Zentrale Funktion zur Generierung einer **kapazitätsbewussten Initiallösung**.

**Ablauf:**
1. Aufträge werden nach der konfigurierten `order_policy` sortiert:
   - `"earliest_start"` → sortiert nach Zeitfensterbeginn (aufsteigend)
  - `"earliest_end"` → sortiert nach Zeitfensterende (aufsteigend)
   - `"shuffle"` → zufällige Reihenfolge (Exploration)
2. Für jeden Auftrag: Wähle AGV kapazitätsbewusst (wenig Last, UAV-Kompatibilität)
3. Bestimme Ankerpunkte für Pickup und Delivery:
   - nächstgelegener Anchor via `choose_anchor_nearest()` (Distanzmatrix)
4. Erstelle `OrderAssignment`, `UAV_Sequence` (pickup + delivery), `AGV_Sequence` und `AGV_RoutePoint` via `build_oa_seqs_and_routepoints()`
5. Gib konstruierte `Solution` zurück (ohne Zeitstempel – diese werden in `finalize_solution()` berechnet)

### 4.2 `build_oa_seqs_and_routepoints()`

Baut für einen einzelnen Auftrag alle nötigen Datenstrukturen:
- Ein `OrderAssignment` (Ressourcenzuweisung: AGV, UAVs, Anchors)
- Zwei `UAV_Sequence`-Einträge (pickup + delivery)
- Eine `AGV_Sequence` (AGV-Pickup, falls Quelle nicht uav_only)
- Zwei `AGV_RoutePoint`-Einträge (pickup-Anchor + delivery-Anchor)

Diese Funktion wird sowohl bei der Initialgenerierung als auch beim **Neuaufbau** nach lokalen Operatoren verwendet.

### 4.3 `compress_Route()`

Verdichtet die AGV-Route: Routenpunkte die **keinen Auftrag** tragen und nicht Startpunkt sind, werden entfernt. Mehrfache identische Ankerpunkte in Folge (z.B. durch mehrere Aufträge am gleichen Anchor) werden zu einem einzigen RoutePoint zusammengeführt (Sequenz-IDs werden gemergt).

**Wann aufgerufen:** Immer nach dem Neuaufbauen einer Route (Initialisierung, Operator-Anwendung).

### 4.4 `initialize_agv_start_points()`

Initialisiert den Startpunkt jedes AGVs in seinen Routen basierend auf `AGV.start_position`.
- Startposition = **Anchor** → RoutePoint mit `is_anchor=True`, korrekten `max_fly_levels` / `agv_slots`
- Startposition = **Station** → RoutePoint mit `is_anchor=False`

### 4.5 `choose_anchor_nearest()`

Wählt den nächstgelegenen Ankerpunkt zu einer Station anhand der Distanzmatrix.
Fallback bei fehlenden Distanzdaten: zufälliger Anker.

---

## 5. Algorithmus-Pipeline (algorithm.py)

### 5.1 Klasse `AlgorithmConfig`

Konfigurationsdataclass mit allen Steuerparametern des Algorithmus (siehe [Kapitel 14](#14-konfigurationsparameter-algorithmconfig)).

### 5.2 Klasse `Algorithm`

Hauptklasse des evolutionären Algorithmus.

**Konstruktor:** Bindet alle Eingabedaten (Orders, AGVs, UAVs, Distanzmatrix, Anchors, Stationen) und initialisiert:
- `FitnessCalculator` (mit Penalty- und Energieparametern)
- Liste aktiver **Operatoren** (`IntraAGVRelocate`, `InterAGVRelocate`, `UAVRelocate`)
- `PerformanceTracker`
- Interner RNG mit festem Seed (Reproduzierbarkeit via `rng_seed=42`)

### 5.3 `finalize_solution()`

Zentrale Pipeline zur vollständigen Verarbeitung einer neu generierten oder modifizierten Lösung:

```
1. compress_Route()               → Redundante Routenpunkte entfernen / mergen
2. generate_timing()              → Alle Zeitpunkte berechnen (global event-basiert)
                                     + UAV-Fly-Levels und AGV-Slots inline zuweisen
3. Ressourcen-Fehlerpruefung      → Falls Ressourcen nicht zuweisbar: fitness = inf
4. validate_solution()            → Alle Constraints prüfen, _validation_errors befüllen
5. compute_uav_utilization()
   compute_agv_utilization()
   compute_uav_capacity_utilization()
   compute_agv_capacity_utilization()
   build_subsystem_utilization()  → Zeitliche + kapazitive Auslastung zusammenführen
6. calculate_fitness()            → Fitness-Wert berechnen und setzen
```

Bei Fehlern wird die Lösung über `_validation_errors` als invalide markiert. In `run_light()` werden solche Lösungen nicht in die gültige Population übernommen.

### 5.4 `create_lightweight_copy()`

Erstellt eine **schnelle Kopie** einer Lösung für lokale Operatoren:
- Alle Strukturen (Routen, Sequenzen, Zuordnungen) werden flach kopiert
- **Zeitstempel** (`ArrivalTime`, `DepartureTime`, `StartTime`, `EndTime`, `actual_pickup_time`, `actual_delivery_time`) werden auf `0.0` zurückgesetzt
- `order_sequence` wird tief kopiert (deep copy)
- `penalty_cost` der `OrderAssignments` wird **nicht** zurückgesetzt (wird für penalty-basierte Order-Auswahl benötigt)
- Referenzen zwischen RoutePoints und OrderAssignments werden korrekt aktualisiert

### 5.5 Methode `run_light()`

Steuert den gesamten Optimierungsprozess (siehe [Kapitel 13](#13-gesamte-algorithmus-pipeline-im-detail)).

---

## 6. Lokale Suchoperatoren (operators.py)

### 6.1 Abstrakte Basisklasse `LocalSearchOperator`

Alle Operatoren erben von dieser Klasse.

**Attribute:**
- `name` – Operatorname für Logging und Performance-Tracking
- `active` – Aktivierungsflag
- `applied_count`, `improved_count`, `worsened_count`, `stagnant_count`, `invalid_count` – Zähler

**Abstrakte Methode `apply()`:** Bekommt eine Lightweight-Copy der aktuellen Lösung und modifiziert deren `order_sequence` sowie die daraus abgeleiteten Strukturen.

> **Wichtig:** Die Lösung wird **nicht** finalisiert. Zeitstempel, Validierung und Fitness werden **nach** dem `apply()`-Aufruf durch `finalize_solution()` gesetzt.

**Methoden:**
- `record_result(original_fitness, new_fitness, is_valid)` – Aktualisiert alle Statistikzähler
- `get_stats()` – Gibt Statistik-Dict zurück (name, applied, improved, success_rate)
- `reset_stats()` – Setzt alle Zähler zurück

### 6.2 `IntraAGVRelocateOperator`

**Ziel:** Verbessere die Reihenfolge von Aufträgen **innerhalb** eines AGVs.

**Ablauf:**
1. Auftrag ist bereits vorgegeben (`selected_order_id`)
2. Entferne Auftrag temporär aus seiner aktuellen Position in der AGV-Sequenz
3. Finde die beste neue Position via `find_best_insert_position()`:
  - score-basiert anhand der Nachbar-Zeitfenster (`time_window[0]`)
  - chronologisch sinnvolle Positionen erhalten Bonus
4. Falls neue Position == alte Position → `_skip_finalization = True` (kein Effekt)
5. Sonst: Setze Auftrag an neue Position, baue Sequenzen neu auf (`build_oa_seqs_and_routepoints()`)
6. Erzeuge betroffene AGV-Route neu mit `build_agv_route_from_sequence()`

**Wann effektiv:** Wenn Auftragsreihenfolge suboptimal ist – z.B. ein früh fälliger Auftrag hinter einem späten liegt und dadurch Verspätungen entstehen.

### 6.3 `InterAGVRelocateOperator`

**Ziel:** Verschiebe einen Auftrag von einem überlasteten AGV zu einem weniger ausgelasteten.

**Ablauf:**
1. Donor-AGV und Auftrag sind vorgegeben
2. Berechne Penalty-Summe für alle AGVs
3. Sortiere Receiver-Kandidaten aufsteigend nach Penalty-Last
4. Wähle Receiver primär penalty-basiert (niedrigste Last), mit zusätzlicher Zufallskomponente
5. Entferne Auftrag aus Donor-Sequenz
6. Weise UAVs AGV-konsistent neu zu (bei UAV-only-Abschnitten zufällige UAVs aus `receiver_agv.assigned_uav_ids`)
7. Füge Auftrag im Receiver via `find_best_insert_position()` ein
8. Baue Routen **nur** für Donor und Receiver neu (Performance-Optimierung)

**Wann effektiv:** Wenn ein AGV deutlich mehr Verspätungen verursacht als andere – Lastausgleich zwischen AGVs.

### 6.4 `UAVRelocateOperator`

**Ziel:** Weise einem Auftrag eine andere Drohne zu, um Kapazitätskonflikte an Ankerpunkten aufzulösen.

**Ablauf:**
1. Prüfe ob der Auftrag Pickup- und/oder Delivery-UAV besitzt
2. Wähle zufällig ob pickup- oder delivery-UAV getauscht wird (50/50 bei beiden vorhanden)
3. Wähle ein anderes UAV des gleichen AGVs (zufällig aus verfügbaren Alternativen)
4. Aktualisiere `OrderAssignment` (`pickup_uav_id` oder `delivery_uav_id`)
5. Baue Route des betroffenen AGVs neu auf

**Wann effektiv:** Wenn mehrere Aufträge eines AGVs die gleiche Drohne zur selben Zeit benötigen – Auflösung von UAV-Fly-Level-Konflikten.

### 6.5 Hilfsfunktionen

#### `find_chronological_position()`
Bestimmt eine rein chronologische Einfügeposition. Wird als alternative Heuristik bereitgehalten.

#### `find_best_insert_position()`
Primärer Positionsfinder: Minimiert den Zeitabstand des Auftrags zu seinen Nachbarn basierend auf `time_window[0]`-Werten. Gibt Bonus (Score × 0.5) für chronologisch korrekte Einordnung zwischen linkem und rechtem Nachbarn.

#### `select_uavs_with_least_sequences()`
Utility-Funktion zur Auswahl wenig belasteter UAVs eines AGVs. Aktuell kein zentraler Baustein der standardmäßigen Operator-Ausführung in `run_light()`, bleibt aber für alternative Strategien verfügbar.

### 6.6 Wissenschaftliche Beschreibung der lokalen Operatoren 

Für eine wissenschaftliche Arbeit kann dieser Teil als strukturierte Nachbarschaftssuche beschrieben werden:

- Entscheidungsbasis ist die Auftragsreihenfolge je AGV (`order_sequence`).
- Lokale Operatoren erzeugen gezielt kleine Änderungen an dieser Struktur.
- Jede geänderte Struktur wird danach vollständig dekodiert: Route aufbauen, komprimieren, Timing rechnen, validieren, Fitness berechnen.

#### Operatorwirkung in Klartext

- Intra-Relocate:
  - Verschiebt einen Auftrag innerhalb desselben AGV.
  - Ziel ist eine bessere zeitliche Reihenfolge.
- Inter-Relocate:
  - Verschiebt einen Auftrag von einem AGV zu einem anderen.
  - Ziel ist Last- und Strafkosten-Ausgleich zwischen AGVs.
- UAV-Relocate:
  - Belässt den Auftrag auf demselben AGV.
  - Wechselt nur das zugewiesene UAV für Pickup oder Delivery.

#### Ablauf im Optimierungsschritt

```text
for each solution in top_k:
    candidate = lightweight_copy(solution)
    order = select_order(candidate)
    operator = select_operator()

    operator.apply(candidate, order)

    if candidate._skip_finalization:
        continue

    finalize_solution(candidate)

    if candidate is valid and candidate passes acceptance_threshold:
        add candidate to improved_pool
```

#### Methodische Kernaussagen

- Operatoren ändern nur Struktur, nicht direkt Zeiten.
- Zeitliche und physische Konsistenz wird zentral in `finalize_solution()` hergestellt.
- Ungültige Kandidaten werden verworfen (`fitness = inf`).
- Der teure Teil ist der Decoder (Timing + Validierung), nicht die eigentliche Strukturmutation.

---

## 7. Fitness-Berechnung (fitness_calculator.py)

### Klasse `FitnessCalculator`

Berechnet die Fitness einer Lösung.

**Konstruktorparameter:**
- `penalty_rate` – Strafkosten pro Sekunde Verspätung
- `energy_costs_per_kwh` – Energiekosten in €/kWh (für Reporting, nicht in Zielfunktion)
- `agv_voltage` / `uav_voltage` – Spannungen für Wh-Berechnung aus Ah

### `calculate_fitness()`

**Aktuelle Zielfunktion:**
```
fitness = Σ penalty_cost(i)   für alle Orders i

penalty_cost(i) = max(0, actual_delivery_time - time_window[1]) × penalty_rate
```

> **Hinweis:** Die Fitness enthält derzeit **nur Strafkosten** (keine Energiekosten, kein Makespan). Energiekosten werden separat berechnet und für Reporting gespeichert.

**Ablauf:**
1. `_energy_wh_from_tracking()` – Berechnet AGV-/UAV-Verbrauch aus `EnergyRecord`s (nur Reporting)
2. `_compute_penalties()` – Berechnet Verspätungsstrafe für jeden Auftrag, speichert `penalty_cost`
3. Setzt `solution.fitness = penalties`
4. Setzt `solution.fitness_components = {"Penalty_rate_per_s": penalty_rate}`

> **Wichtig:** Energetische Kennzahlen, Makespan und Auslastungen werden berechnet, aber **nicht** in die Zielfunktion eingemischt.

### `_energy_wh_from_tracking()`

Leitet Energieverbrauch aus `EnergyRecord`-Listen ab:
- **UAV:** Einträge mit `reason == "flight energy"` → `(battery_level_start - battery_level_end) × uav_voltage`
- **AGV:** Einträge mit `reason == "drive"` oder `"uav induction supply"` → `delta × agv_voltage`

### Weitere Funktionen

| Funktion | Beschreibung |
|----------|-------------|
| `get_last_delivery_time(solution)` | Gibt den maximalen `actual_delivery_time`-Wert über alle Orders zurück (Makespan) |
| `tracking_energy_cost_breakdown(solution)` | Gibt Dict mit `AGV_kWh`, `UAV_kWh`, `Total_cost` zurück |
| `compute_uav_utilization(solution)` | Zeitliche UAV-Auslastung: aktive Sequenzdauer / Makespan |
| `compute_agv_utilization(solution)` | Zeitliche AGV-Auslastung: Service- und Fahrintervalle / Makespan |
| `compute_uav_capacity_utilization(solution, uavs, distance_matrix)` | Kapazitive UAV-Auslastung auf Basis beladener Flugfenster |
| `compute_agv_capacity_utilization(solution, agvs)` | Kapazitive AGV-Auslastung per Pickup/Delivery-Event-Integration |
| `build_subsystem_utilization(...)` | Führt zeitliche und kapazitive Kennzahlen je Ressource zusammen |

### 7.1 Auslastungsmetriken im Detail

Die Auslastung wird in **vier getrennte Kennzahlen** zerlegt:

1. Zeitliche UAV-Auslastung (`compute_uav_utilization`):
  - Summe aller Sequenzdauern je UAV (`EndTime - StartTime`) geteilt durch Makespan.

2. Zeitliche AGV-Auslastung (`compute_agv_utilization`):
  - Vereinigung von Service-Intervallen (`ArrivalTime..DepartureTime`) und Fahrintervallen zwischen RoutePoints.
  - Überlappungen werden vor der Integration zusammengeführt.

3. Kapazitive AGV-Auslastung (`compute_agv_capacity_utilization`):
  - Sweep-Line über Events: Pickup `+1`, Delivery `-1`.
  - Integrierte Last über Zeit wird durch `(Makespan * AGV-Kapazität)` normiert.

4. Kapazitive UAV-Auslastung (`compute_uav_capacity_utilization`):
  - Nutzt primär `loaded_start_time` / `loaded_end_time` aus dem Timing.
  - Fallback rekonstruiert Loaded-Fenster rollenabhängig (`pickup`/`delivery`).

Die konsolidierte Struktur liegt in `solution.subsystem_utilization` als:

```python
{
  "UAV:U1": {"temporal": 0.74, "capacity": 0.41},
  "AGV:AGV_1": {"temporal": 0.88, "capacity": 0.63},
}
```

---

## 8. Timing-Simulation (timing.py)

### Konzept: Globales Event-basiertes Timing

**Wichtige Neuerung gegenüber älterer Version:** Das Timing ist **nicht mehr AGV-sequentiell** (ein AGV nach dem anderen), sondern **global event-basiert**. Alle AGVs werden gleichzeitig simuliert, sodass Ressourcenkonflikte (Fly-Level, AGV-Slots) korrekt aufgelöst werden können.

**Kernprinzip:** Eine `heapq`-Prioritätswarteschlange ordnet Events nach geschätzter Ankunftszeit. Der früher ankommende AGV bekommt zuerst die Ressource – kein systematischer AGV-1-First-Bias (Tiebreak durch Zufallszahl).

### `GlobalResourceTracker`

Zentrale Klasse zur Verwaltung aller geteilten Ressourcen über alle AGVs hinweg.

**Verwaltet:**
- `fly_level_windows`: `{anchor_id: [[windows_level_0], [windows_level_1], ...]}` – Belegungsfenster pro Flugebene
- `agv_slot_windows`: `{anchor_id: [[windows_slot_0], [windows_slot_1], ...]}` – Belegungsfenster pro Slot
- `uav_busy_windows`: `{uav_id: [(start, end), ...]}` – UAV-Belegungsregister (verhindert Doppelanflüge)

**Schlüsselmethode `find_earliest_free_time(windows, after_time, duration)`:**
Sucht echte Lücken in einer sortierten Belegungsliste. Iteriert über die Fenster und schiebt den Kandidatenzeitpunkt hinter jedes überlappende Fenster. Behebt den alten `min(w_end)`-Bug, der nicht garantiert den frühesten freien Slot lieferte.

**Methoden:**
- `allocate_agv_slot(anchor_id, desired_arrival, desired_departure)` → `(slot_idx, actual_arrival, actual_departure)` – Time-Shifting wenn alle Slots belegt
- `allocate_fly_level(anchor_id, uav_id, seq_start, seq_end)` → `(level_idx, actual_start, actual_end)` – Time-Shifting bei Fly-Level-Konflikt
- `update_slot_departure(anchor_id, slot_idx, old_start, old_end, new_end)` – Aktualisiert Departure nach UAV-Verlängerung

### `generate_timing()`

Hauptfunktion, die die vollständige zeitliche Simulation durchführt.

**Ablauf:**
```
1. Initialisierung:
   - Initiale Energy-Records für alle AGVs und UAVs
   - OA-Index aufbauen: {order_id → OrderAssignment}
   - GlobalResourceTracker mit allen Ankerpunkten initialisieren

2. Event-Queue:
   - Für jeden AGV: Event (t=0, tiebreak_zahl, agv_id, routepoint_idx=0) einreihen

3. Chronologische Verarbeitung (while event_queue nicht leer):
   a. Frühstes Event aus heapq entnehmen
   b. Tatsächliche Ankunft berechnen:
      - idx=0: actual_arrival = 0
      - idx>0: actual_arrival = prev_rp.DepartureTime + Fahrzeit
   c. AGV-Fahrenenergie loggen (Strecke von prev nach current)
   
   d. Wenn Ankerpunkt (is_anchor=True):
      → _process_anchor_event():
        1. Schätze Aufenthaltsdauer
        2. AGV-Slot zuweisen (GlobalResourceTracker) – Time-Shift möglich
        3. UAV-Sequenzen planen und sortieren (Deliveries zuerst, dann Pickups)
        4. Pro UAV: Zeitfenster-Wartelogik (nur Pickup), idle-charging, Flugzeit berechnen
        5. Fly-Level zuweisen (GlobalResourceTracker) – Time-Shift möglich
        6. OA-Zeitstempel setzen (actual_pickup_time / actual_delivery_time)
        7. Flugenergie loggen
        8. Departure = max(Slot-Ende, max(UAV-EndTimes))
      rp.ArrivalTime = Slot-Ankunft, rp.DepartureTime = Departure
   
   e. Wenn Station (is_anchor=False):
      → _process_station_event() → handle_agv_station_operations():
        - Zeitfenster-Wartelogik für Pickup (warte bis earliest_start)
        - AGV-Sequenz-Zeiten setzen (StartTime, EndTime)
        - OA-Zeitstempel bei direktem AGV-Transport
      rp.ArrivalTime = actual_arrival, rp.DepartureTime = Station-Ende
   
   f. Nächsten RoutePoint als neues Event in heapq einreihen

4. Anomalie-Scan nach Abschluss
```

**Wichtige Besonderheit – Time-Shifting:**
Wenn ein AGV-Slot oder ein Fly-Level belegt ist, wird der AGV/UAV-Startzeitpunkt nach hinten verschoben (`actual_arrival > physische_Fahrzeit_Ankunft`). Dies führt dazu, dass `rp.ArrivalTime` **größer** sein kann als die physisch berechnete Ankunftszeit.

**UAV-Sequenz-Reihenfolge:** Deliveries werden **vor** Pickups am gleichen Anchor abgearbeitet, da der UAV nach einer Delivery ungeladen zurückkommt und für den nächsten Pickup bereitsteht. Die Funktion `_sort_uav_sequences()` implementiert diese Logik.

**Energie-Tracking:**
- `log_agv_energy_event()` / `log_uav_energy_event()` – Hängen `EnergyRecord`-Einträge an die jeweiligen Tracking-Listen an
- `consume_agv_drive_energy(agv, drive_time)` – Berechnet Fahrtenergie
- `consume_uav_flight_energy(uav, time_unloaded, time_loaded)` – Berechnet Flugenergie
- `_log_uav_idle_charge()` – Loggt induktives Laden während Wartezeiten am Anchor

**Wichtig (kein Hovering mehr):** Verzögerungen zwischen UAV-Sequenzen werden als `idle_time` modelliert und für induktives Laden genutzt. Ein separater, konstanter `hover_time`-Parameter wird nicht verwendet.

### 8.1 Wissenschaftliche Beschreibung der Timing-Simulation (ohne Formeln)

Die Timing-Berechnung kann als globales Ereignisverfahren beschrieben werden:

- Alle AGVs werden gleichzeitig geplant.
- Für jeden AGV liegt immer das nächste noch zu bearbeitende Routen-Event in einer Prioritätswarteschlange.
- Es wird immer das zeitlich früheste Event zuerst verarbeitet.

Das vermeidet den alten Bias "AGV 1 zuerst komplett" und bildet Ressourcenkonflikte zwischen AGVs realistisch ab.

#### Einfacher Pseudocode

```text
initialize energy tracking
initialize global resource tracker
push first routepoint event of every AGV into event_queue

while event_queue not empty:
  event = pop earliest event
  compute actual arrival from predecessor departure + travel time

  if routepoint is anchor:
    allocate AGV slot (shift in time if needed)
    sort UAV sequences (deliveries before pickups)
    for each UAV sequence:
      apply waiting rules (time window, UAV availability)
      allocate fly level (shift in time if needed)
      write pickup/delivery timestamps
      log energy
    set departure to latest required end
  else:
    process station operations
    write station timestamps
    log energy

  push next routepoint of same AGV
```

#### Time-Shifting in Klartext

- Wenn ein AGV-Slot belegt ist, wartet das AGV am Anchor und beginnt später.
- Wenn ein Fly-Level belegt ist, wartet die UAV-Sequenz und verschiebt sich nach hinten.
- Dadurch kann die tatsächliche Ankunftszeit an einem RoutePoint größer sein als die reine Fahrzeit-Ankunft.

#### Was das Timing selbst sicherstellt

- Keine Doppelbelegung desselben AGV-Slots am gleichen Anchor.
- Keine Doppelbelegung desselben Fly-Levels am gleichen Anchor.
- Zeitliche Kette pro AGV-Route bleibt konsistent.

Weitere Anforderungen wie Batteriegrenzen oder AGV-Kapazität werden danach in der Validierung geprüft.

---

## 9. Validierung (validation.py)

### `validate_solution()`

Prüft alle Constraints der Lösung und befüllt `solution._validation_errors`. Die Funktion setzt die Fehlerliste zunächst zurück (`reset_solution_errors()`) und befüllt sie dann schrittweise.

**Validierungsreihenfolge:**

| Schritt | Funktion | Beschreibung |
|---------|----------|-------------|
| 1 | `validate_uav_sequences_have_fly_levels()` | Prüft ob jede UAV-Sequenz ein `assigned_fly_level` hat |
| 2 | `validate_anchor_fly_levels()` | Prüft Fly-Level-Kapazitäten (keine Überbuchung) |
| 3 | `validate_agv_routepoints_have_slots()` | Prüft ob jeder Anchor-RoutePoint einen `assigned_agv_slot` hat |
| 4 | `validate_anchor_agv_slot_overlaps()` | Prüft AGV-Slot-Kapazität und zeitliche Überlappungen |
| 5 | `validate_orders_have_start_and_end()` | Alle Orders haben `actual_pickup_time` und `actual_delivery_time` |
| 6 | `validate_UAV_Sequences()` | Jede UAV-Sequenz hat Anchor und Station gesetzt |
| 7 | `validate_pickup_not_before_earliest()` | `actual_pickup_time ≥ time_window[0]` |
| 8 | `validate_pickup_before_delivery()` | `actual_pickup_time < actual_delivery_time` |
| 9 | `validate_agv_uav_assignment()` | UAV-only-Aufträge nur an AGVs mit UAVs |
| 10 | `validate_agv_capacity()` | AGV-Kapazitätsgrenzen (Sweep-Line über Pickup/Delivery-Intervalle) |
| 11 | `validate_routepoint_timing_alignment()` | `ArrivalTime ≤ DepartureTime` für alle RoutePoints |
| 12 | `validate_uav_sequences_within_agv_anchor_stay()` | UAV-Sequenzen liegen innerhalb der AGV-Verweilzeit am Anchor |
| 13 | `validate_uav_battery_capacity()` | UAV-Akkustand bleibt ≤ `battery_capacity` |
| 14 | `validate_uav_minimum_battery_level()` | UAV-Akkustand bleibt ≥ `min_battery_level` |
| 15 | `validate_agv_battery_capacity()` | AGV-Akkustand bleibt ≥ 0 und ≤ `battery_capacity` |
| 16 | `validate_inductive_uav_charging()` | Prüft Konsistenz induktiver Ladungsereignisse |
| 17 | `validate_agv_route_start_position()` | Jede AGV-Route beginnt an der konfigurierten `start_position` |

Lösungen mit `_validation_errors != []` gelten als invalide und werden aus der Population ausgeschlossen.

### 9.1 Wissenschaftliche Beschreibung der Validierung (ohne Formeln)

Die Validierung arbeitet als mehrstufiges Zulässigkeitsscreening:

- Eine Lösung wird nur dann weiterverwendet, wenn alle Checks erfolgreich sind.
- Bei jedem Verstoß wird eine Fehlermeldung in `_validation_errors` eingetragen.
- Sobald Fehler vorliegen, wird die Lösung als ungültig behandelt und nicht in die valide Population übernommen.

#### Constraint-Klassen in Klartext

- Ressourcenkonsistenz:
  - Fly-Level vorhanden und nicht überbucht
  - AGV-Slots vorhanden und nicht überbucht
  - Keine zeitliche Überlappung im gleichen Slot
- Zeitkonsistenz:
  - Pickup- und Delivery-Zeiten gesetzt
  - Pickup nicht vor Startzeitfenster
  - Pickup vor Delivery
  - Arrival nicht nach Departure
  - UAV-Sequenz innerhalb des AGV-Ankeraufenthalts
- Physische Konsistenz:
  - AGV-Kapazität eingehalten
  - UAV- und AGV-Batteriegrenzen eingehalten
  - UAV-only-Aufträge korrekt zugeordnet
  - AGV-Route startet an der konfigurierten Startposition

#### Einfacher Pseudocode

```text
reset validation_errors

run resource checks
run time checks
run capacity and battery checks
run route consistency checks

if validation_errors is empty:
    solution is valid
else:
    solution is invalid
    candidate is excluded from valid population
```

### 9.2 Methodische Einordnung der Prüfreihenfolge

Die Reihenfolge der Checks ist bewusst gestuft:

1. Zuerst Struktur- und Ressourcenfehler (frühe harte Inkonsistenzen)
2. Danach zeitliche Konsistenz
3. Danach physische Grenzen (Kapazität, Energie)
4. Zum Schluss Modellkonsistenz (z. B. Startposition)

Diese Reihenfolge verbessert die Fehlerdiagnose, weil grundlegende Strukturfehler früh sichtbar werden und Folgefehler leichter interpretierbar sind.

---

## 10. Datenimport (data_import.py)

### `get_test_data(excel_path)`

Importiert alle Eingabedaten aus einer Excel-Datei:
- Sheet `"AGV"` → `Dict[str, AGV]` via `import_AGV_from_excel()`
- Sheet `"UAV"` → `Dict[str, UAV]` via `import_UAV_from_excel()`
- Sheet `"Orders"` → `Dict[str, Order]` via `import_orders_from_excel()`
- Stations + Anchors via `import_station_and_anchor_data()`
- Distanzmatrix via `import_distance_matrix()`

Gibt zurück: `(orders, agvs, uavs, distance_matrix, stations, anchor_points)`

### `import_general_data(excel_path)`

Liest allgemeine Konfigurationsparameter aus einem Sheet:
- `energy_cost_per_kwh` – Energiekosten
- `nominal_voltage_UAV` / `nominal_voltage_AGV` – Nennspannungen

### `import_station_and_anchor_data()`

Liest Stationsdaten und Ankerpunkte ein. Stationen mit `uav_only=True` erhalten einen fest zugeordneten `anchor_id`.

### `import_distance_matrix(file_path)`

Liest die Distanzmatrix als `pd.DataFrame` ein. Zeilenindex und Spaltenindex sind die Location-IDs (Stations + Anchors).

---

## 11. Performance-Tracking (performance_tracking.py)

### Klasse `PerformanceTracker`

Zustands-Tracking während des Algorithmuslaufs. Sammelt Zeiten, Lösungsstatistiken und Operator-Metriken.

**Wichtige Methoden:**

| Methode | Beschreibung |
|---------|-------------|
| `start_initial_population()` | Startet Zeitmessung für Initialpopulation |
| `end_initial_population()` | Beendet Zeitmessung, speichert Dauer |
| `start_iteration(number, current_best)` | Beginnt neue Iterations-Aufzeichnung |
| `start_local_search(candidates_count)` | Startet Timer für lokale Suche |
| `increment_generated/valid/invalid/improved/worsened/stagnant/skipped()` | Zähler für Lösungsstatus |
| `start_reseed()` / `end_reseed(solutions_to_top_k)` | Reseeding-Tracking |
| `end_iteration(new_best, pop_size, top_k_size, stagnation_counter, ...)` | Schließt Iteration ab, berechnet aggregierte Metriken |
| `finalize()` | Berechnet finale Gesamtstatistiken (`AlgorithmPerformance`) |
| `get_performance()` | Gibt `AlgorithmPerformance` zurück |

### Export-Funktionen

| Funktion | Beschreibung |
|----------|-------------|
| `export_performance_to_excel(performance, path, operators)` | Exportiert alle Iterations-Daten als Excel (Sheets: Iterations-Übersicht, Operator-Statistiken, Gesamtstatistiken) |
| `plot_performance_analysis(performance, path)` | Erstellt matplotlib-Diagramme: Fitness-Verlauf, Operator-Erfolgsraten, Stagnations-Verlauf |
| `create_performance_summary_text(performance, operators)` | Generiert `performance_summary.txt` mit allen wichtigen Kennzahlen |

---

## 12. Visualisierung und Export (visualization.py)

### `plot_gantt_charts(solution, ...)`

Erstellt konfigurierbare Gantt-Charts. Steuerparameter:

| Parameter | Beschreibung |
|-----------|-------------|
| `show_energy` | Energie-Timeline als separates Diagramm |
| `show_utilization` | Subsystem-Auslastung als Balkendiagramm |
| `show_orders_agv` | Auftragsblöcke mit Zeitfenstern im AGV-Gantt |
| `show_anchor_agv_slots` | AGV-Slots an Ankerpunkten |
| `show_anchor_uav_levels` | UAV-Levels an Ankerpunkten |
| `show_anchor_agv_and_uav` | Kombinierte Anchor-Ansicht (AGV-Slots + UAV-Levels) |
| `show_anchor_level_slots_detailed` | Detaillierte Slot-Belegung |
| `block` | Blockierender `plt.show()` |
| `export_folder` | Zielordner für PNG-Export |

### `plot_energy_timelines(solution)`

Visualisiert Batterieladestände aller AGVs und UAVs über Zeit.

### `save_all_data_to_excel(solution, ...)`

Exportiert vollständige Lösung als Excel mit Sheets:
- `Order_Assignments` – Alle Auftragszuweisungen mit Zeiten und Penalties
- `AGV_Routes` – Routenpunkte pro AGV mit Zeiten
- `UAV_Sequences` – Alle UAV-Flüge mit Zeiten und Flugebenen
- `AGV_Sequences` – Alle AGV-Stationsfahrten
- `Fitness_Components` – Aufschlüsselung der Fitness
- `AGV_Energy_Tracking` / `UAV_Energy_Tracking` – Energie-Zeitreihen
- `Configuration` – Alle `AlgorithmConfig`-Parameter

---

## 13. Gesamte Algorithmus-Pipeline im Detail

Die Methode `run_light()` steuert den gesamten Optimierungsprozess.

### Phase 1: Generierung der Initialpopulation

```
EINGABE: N = initial_population_size, order_policy, rng_seed

FÜR i IN RANGE(N):
    sol = generate_random_solution(orders, uavs, agvs, anchor_points, stations,
                                   order_policy=cfg.order_policy, rng=rng)
    finalize_solution(sol)           // Timing + Validierung + Fitness
    initial_population.append(sol)

// Fehleranalyse (Counter über Validierungsfehler)
invalid = Anzahl Lösungen mit _validation_errors
valid   = N - invalid

// Selektion: Sortiere valide Lösungen, wähle beste M
valid_solutions.sort(key=lambda s: s.fitness)
population = valid_solutions[:population_size]   // Beste M Lösungen
best       = population[0]
best_initial = population[0]                     // Snapshot vor Evolution
```

Aus den N erzeugten Lösungen werden die besten M = `population_size` in die Population übernommen. Die restlichen werden verworfen. Invalide Lösungen (`fitness = inf` oder `_validation_errors != []`) werden ausgeschlossen.

---

### Phase 2: Evolutionsschleife

```
FÜR generation IN RANGE(max_generations):

    ┌─────────────────────────────────────────────────────────┐
    │  SCHRITT 1: Top-K Selektion                             │
    │  top_k_solutions = population[:top_k]                   │
    │  (Die K besten Lösungen nach Fitness)                   │
    └─────────────────────────────────────────────────────────┘

    ┌─────────────────────────────────────────────────────────┐
    │  SCHRITT 2: Acceptance-Schwelle berechnen               │
    │  threshold = population[-1].fitness × (1 + tolerance)  │
    │  (Schlechteste Population-Lösung + Toleranz)            │
    └─────────────────────────────────────────────────────────┘

    ┌─────────────────────────────────────────────────────────┐
    │  SCHRITT 3: Lokale Optimierung (pro Top-K Lösung)       │
    │                                                         │
    │  FÜR sol IN top_k_solutions:                            │
    │    new_sol = create_lightweight_copy(sol)               │
    │    order_id = SELECT_ORDER(new_sol)                     │
    │    operator  = SELECT_OPERATOR()                        │
    │    operator.apply(new_sol, order_id, ...)               │
    │    IF new_sol._skip_finalization: continue              │
    │    finalize_solution(new_sol)                           │
    │    IF valide AND fitness ≤ threshold:                   │
    │       improved.append(new_sol)                          │
    └─────────────────────────────────────────────────────────┘

    ┌─────────────────────────────────────────────────────────┐
    │  SCHRITT 4: Merge + Sort + Trim                         │
    │  population += improved                                 │
    │  population.sort(key=lambda s: s.fitness)              │
    │  population = population[:population_size]              │
    │  best = population[0]                                   │
    └─────────────────────────────────────────────────────────┘

    ┌─────────────────────────────────────────────────────────┐
    │  SCHRITT 5: Stagnationsprüfung                          │
    │  IF best.fitness < prev_best - ε:                       │
    │     stagnation_counter = 0      // Verbesserung         │
    │  ELSE:                                                  │
    │     stagnation_counter += 1                             │
    │                                                         │
    │  IF stagnation_counter >= stagnation_limit:             │
    │     RESEEDING (→ siehe unten)                           │
    └─────────────────────────────────────────────────────────┘
```

---

### Order-Auswahl (Schritt 3 Detail)

Für jede Top-K-Lösung wird **genau ein Auftrag** ausgewählt:

```
r = rng.random()

IF r < x_random:                                // z.B. 40% der Fälle
    order_id = rng.choice(alle Order-IDs)       // Gleichverteilte Zufallsauswahl

ELSE:                                           // z.B. 60% der Fälle
    // Penalty-basierte Auswahl:
    // Der Auftrag mit der größten gespeicherten penalty_cost wird gewählt
    order_id = argmax(oa.penalty_cost für alle oa in order_assignments)
    
    IF keine penalty_cost > 0:
        order_id = rng.choice(alle Order-IDs)   // Fallback
```

**Logik:** Der Parameter `x_random` (Standard: 0.4) steuert die Balance zwischen:
- **Exploitation** (penalty-basiert): Zielt auf aktuell problematischsten Auftrag
- **Exploration** (zufällig): Verhindert Fixierung auf gleiche Orders, ermöglicht Diversifikation

Hinweis: Im `AlgorithmConfig` liegt der Default bei `x_random = 0.5`; in `main.py` wird häufig `x_random = 0.4` gesetzt.

---

### Operator-Auswahl (Schritt 3 Detail)

Nach der Order-Auswahl wird der Operator probabilistisch bestimmt:

```
rand_op = rng.random() ∈ [0, 1)

IF rand_op < intra_rate (z.B. 0.4):
    → IntraAGVRelocateOperator
    // Verschiebt den Auftrag innerhalb der Route des gleichen AGVs

ELIF rand_op < intra_rate + inter_rate (z.B. 0.8):
    → InterAGVRelocateOperator
    // Verschiebt den Auftrag zu einem anderen AGV

ELSE:
    → UAVRelocateOperator
    // Tauscht das UAV für den Auftrag aus
```

**Logik:** `intra_rate + inter_rate + uav_rate = 1.0`. Die Raten sind frei konfigurierbar. Standard (aus `main.py`): `intra_rate=0.4`, `inter_rate=0.4`, UAV-Rate=0.2.

---

### Acceptance-Kriterium

Eine neue Lösung wird **akzeptiert**, wenn:
1. Keine `_validation_errors` (strukturell valide)
2. `fitness != inf`
3. `fitness ≤ acceptance_threshold`

Die `acceptance_threshold` entspricht der **schlechtesten Population-Lösung + relative Toleranz** (`acceptance_tolerance`). Dies erlaubt auch leichte Verschlechterungen gegenüber der ursprünglichen Lösung, solange das Ergebnis im akzeptablen Population-Bereich liegt. So werden nicht nur strikte Verbesserungen aufgenommen – Diversität bleibt erhalten.

---

### Stagnation und Reseeding

```
WENN stagnation_counter >= stagnation_limit:

    n_reseed = int(population_size × reseeding_ratio)

    new_solutions = []
    FÜR _ IN RANGE(n_reseed):
        sol = generate_random_solution(...)    // Neue Zufallslösung
        finalize_solution(sol)
        IF valide: sol.created_by = "reseeding"
                   new_solutions.append(sol)

    // Ersetze schlechteste Lösungen durch neue
    population = population[:-len(new_solutions)] + new_solutions
    population.sort(key=lambda s: s.fitness)
    best = population[0]

    stagnation_counter = 0   // Reset nach Reseeding
```

**Logik:** Wenn über `stagnation_limit` Generationen keine Verbesserung eintrat, signalisiert dies ein **lokales Minimum**. Reseeding injiziert neue Zufallslösungen und ersetzt die schlechtesten Population-Lösungen. Die besten Lösungen bleiben erhalten (**Elitismus**). Reseeding-Ereignisse werden im Performance-Tracking gezählt.

---

### Wie die bestmögliche Lösung evolutionär gesucht wird (ohne in lokalen Minima steckenzubleiben)

Die Suche kombiniert bewusst **Intensivierung** (gezielte Verbesserung guter Lösungen) und **Diversifizierung** (kontrollierte Zufallseinflüsse), statt nur strikt greedy zu optimieren.

1. Intensivierung auf guten Kandidaten:
  - Pro Generation werden nur die besten `top_k` Lösungen lokal verändert.
  - Penalty-basierte Order-Auswahl fokussiert den aktuell problematischsten Auftrag.
  - Intra-AGV-Relocate wirkt als Feintuning in derselben Route.

2. Struktur-Sprünge durch komplementäre Operatoren:
  - Inter-AGV-Relocate verschiebt Aufträge zwischen AGVs (größerer Suchsprung als Intra).
  - UAV-Relocate verändert die UAV-Zuordnung ohne AGV-Wechsel und löst Ressourcenkonflikte andersartig.
  - Dadurch entstehen unterschiedliche Nachbarschaften, die verschiedene lokale Minima adressieren.

3. Eingebaute Exploration (Zufall als Schutz vor Verengung):
  - `x_random` erzwingt einen Anteil zufälliger Order-Auswahl.
  - Operatorwahl erfolgt probabilistisch über `intra_rate`, `inter_rate`, Rest = UAV.
  - Im Inter-Operator wird der Receiver nicht immer strikt deterministisch gewählt (zusätzliche Zufallskomponente).

4. Acceptance mit Toleranz statt nur "strictly better":
  - Kandidaten dürfen leicht schlechter sein, solange `fitness <= acceptance_threshold` bleibt.
  - Diese kontrollierte "Talquerung" verhindert, dass die Suche an einer flachen Barriere vor einem besseren Bereich stoppt.

5. Stagnationsdetektion und Reseeding:
  - Bei `stagnation_limit` Generationen ohne Verbesserung werden neue Zufallslösungen injiziert.
  - Ersetzt werden die schlechteren Populationsanteile, nicht die Eliten.
  - Ergebnis: bereits gefundene Qualität bleibt erhalten, gleichzeitig wird Suchraum neu geöffnet.

6. Harte Zulässigkeitsfilterung:
  - Jede Mutation läuft durch `finalize_solution()` (Timing, Ressourcen, Validierung, Fitness).
  - Invalide oder unplausible Kandidaten gelangen nicht in die wirksame Population.
  - Das stabilisiert die Evolution, weil nur physisch/zeitlich konsistente Verbesserungen überleben.

**Wichtige wissenschaftliche Einordnung:**
Für dieses NP-schwere Routingproblem kann keine globale Optimalitätsgarantie gegeben werden. Der Algorithmus liefert eine **bestgefundene Lösung innerhalb des Rechenbudgets** (best-so-far), deren Qualität typischerweise mit größerer Population, mehr Generationen und sinnvoll gesetzten Explorationsraten steigt.

**Praktische Stellhebel für "bestmöglich" in dieser Implementierung:**
- `initial_population_size` erhöhen (mehr Startdiversität)
- `max_generations` erhöhen (mehr Evolutionsschritte)
- `x_random` nicht zu klein wählen (typisch 0.3 bis 0.6)
- `stagnation_limit` und `reseeding_ratio` so wählen, dass regelmäßig neue Bereiche geöffnet werden

---

### Ausgabe

```
NACH max_generations:

performance_tracker.finalize()
performance = tracker.get_performance()

RETURN (best_solution, performance)
```

`best_solution = population[0]` – die Lösung mit der geringsten Fitness (= geringsten Strafkosten).

---

### Flowchart Gesamtpipeline

```
START
  │
  ▼
Excel einlesen (data_import.py)
→ Orders, AGVs, UAVs, Stationen, Anchors, Distanzmatrix, GeneralData
  │
  ▼
AlgorithmConfig erstellen (main.py)
  │
  ▼
Algorithm() erstellen
→ FitnessCalculator, Operatoren, PerformanceTracker, interner RNG
  │
  ▼
┌─────────────────────────────────────┐
│  PHASE 1: Initialpopulation         │
│  N × generate_random_solution()     │
│    → finalize_solution()            │
│       → compress_Route()            │
│       → generate_timing()  ◄───────── GlobalResourceTracker
│       → validate_solution()         │
│       → compute_*_utilization()     │
│       → calculate_fitness()         │
│  → Sortieren nach fitness           │
│  → Beste M = population[]           │
└─────────────────┬───────────────────┘
                  │
                  ▼
┌─────────────────────────────────────┐
│  PHASE 2: Evolution                 │
│  FÜR jede Generation:               │
│                                     │
│  1. Top-K auswählen                 │
│  2. Acceptance-Schwelle berechnen   │
│  3. FÜR jede Top-K Lösung:          │
│     a. lightweight_copy erstellen   │
│     b. Order auswählen              │
│        (penalty-basiert / zufällig) │
│     c. Operator auswählen           │
│        (intra / inter / uav)        │
│     d. Operator anwenden            │
│     e. finalize_solution()          │
│     f. Acceptance-Kriterium prüfen  │
│  4. Merge + Sort + Trim             │
│  5. Stagnation prüfen               │
│     → bei Stagnation: Reseeding     │
└─────────────────┬───────────────────┘
                  │
                  ▼
Beste Lösung + Performance zurückgeben
  │
  ▼
Export Initialpopulation-Beste (Excel + Gantt)
  │
  ▼
Visualisierung + Export finale Lösung (visualization.py)
  │
  ▼
Performance-Export (performance_tracking.py)
→ performance.xlsx, performance_analysis.png, performance_summary.txt
  │
  ▼
ENDE
```

---

## 14. Konfigurationsparameter (AlgorithmConfig)

Alle Parameter der Klasse `AlgorithmConfig` (Standardwerte aus dem Code):

### Populationsgrößen

| Parameter | Standard | Beschreibung |
|-----------|---------|-------------|
| `initial_population_size` | 8000 | Anzahl zufällig erzeugter Startlösungen in Phase 1. Aus `main.py` typisch: 100 |
| `population_size` | 200 | Größe des Working Sets (beste Lösungen). Typisch: 50 |
| `top_k` | 20 | Anzahl Lösungen, die in Phase 2 pro Generation lokal optimiert werden |

### Evolution

| Parameter | Standard | Beschreibung |
|-----------|---------|-------------|
| `max_generations` | 10 | Maximale Anzahl der Evolutionsgenerationen (0 = nur Initialpopulation) |
| `stagnation_limit` | 3 | Generationen ohne Verbesserung bis Reseeding ausgelöst wird |
| `reseeding_ratio` | 0.5 | Anteil der Population, der beim Reseeding erneuert wird (0.0–1.0) |
| `acceptance_tolerance` | 0.02 | Maximale relative Toleranz für Akzeptanz (0.02 = 2% schlechter als die schlechteste Population-Lösung) |

### Lokale Operatoren

| Parameter | Standard | Beschreibung |
|-----------|---------|-------------|
| `operator_selection` | `"random"` | Konfigurationsfeld für Operator-Auswahlstrategie (aktuell in `run_light()` nicht aktiv genutzt) |
| `operator_weights` | `None` | Gewichte für `weighted`-Selektion (None = uniform) |
| `x_random` | 0.5 | Anteil zufälliger Order-Auswahl (vs. penalty-basiert) |
| `intra_rate` | 0.33 | Wahrscheinlichkeit für `IntraAGVRelocateOperator` |
| `inter_rate` | 0.33 | Wahrscheinlichkeit für `InterAGVRelocateOperator` |
| *(implizit)* | `1 - intra_rate - inter_rate` | Wahrscheinlichkeit für `UAVRelocateOperator` |

**Hinweis zur `operator_selection`-Strategie:**

Die Strategien sind als Konfigurationsoption dokumentiert, die aktuelle `run_light()`-Implementierung nutzt jedoch primär die Raten `intra_rate` / `inter_rate` / Rest (`UAV`).

| Wert | Beschreibung |
|------|-------------|
| `"single"` | Immer erster aktiver Operator (deterministisch, für Baseline-Tests) |
| `"random"` | Gleichverteilt zufällig (Standard) |
| `"weighted"` | Adaptiv gewichtet nach Erfolgsrate: `(improved + 1) / (applied + 2)` (Laplace-Glättung) |
| `"all"` | Alle Operatoren sequenziell (exhaustive, langsamer) |

### Grundparameter

| Parameter | Standard | Beschreibung |
|-----------|---------|-------------|
| `penalty_rate` | 1.0 | Strafkosten pro Sekunde Verspätung (dimensionslos) |
| `order_policy` | `"earliest_start"` | Sortierstrategie für Initiallösungen: `"earliest_start"`, `"earliest_end"` oder `"shuffle"` |
| `timing_debug` | `False` | Aktiviert ausführliches Timing-Logging (sehr gesprächig) |

### Energieparameter

| Parameter | Standard | Beschreibung |
|-----------|---------|-------------|
| `energy_costs_per_kwh` | 0.20 | Energiekosten in €/kWh (aktuell nur für Reporting, nicht in Fitness) |
| `agv_nominal_voltage` | 48.0 | AGV-Nennspannung in Volt |
| `uav_nominal_voltage` | 22.2 | UAV-Nennspannung in Volt |

### UI-Parameter

| Parameter | Standard | Beschreibung |
|-----------|---------|-------------|
| `show_progress` | `True` | Fortschrittsbalken (`tqdm`) bei Lösungsgenerierung anzeigen |
| `log_level` | `logging.INFO` | Log-Level des Algorithmus-Loggers |

---

## 15. Technische Code-Struktur fur spatere Formalisierung

Dieses Kapitel definiert die technische Struktur für das Optimierungsmodell, ohne die finale mathematische Formulierung oder finalen Pseudocode vorzugeben. Ziel ist, dass ein nachgelagertes LLM (z.B. ChatGPT) auf dieser Grundlage belastbar mathematische Modelle, formale Nebenbedingungen und wissenschaftlichen Pseudocode erzeugen kann.

### 15.1 Ziel und Abgrenzung

- Die Code-Struktur wird als klare Verantwortungsaufteilung beschrieben.
- Mathematische Endformeln und publizierbarer Pseudocode werden bewusst nicht festgeschrieben.
- Alle Schnittstellen sind so beschrieben, dass sie formalisiert werden können.

### 15.2 Schichtenarchitektur

| Schicht | Hauptverantwortung | Typische Module |
|---------|--------------------|-----------------|
| Domain Layer | Reine Problemobjekte und Zustände, keine Optimierungssteuerung | `models.py` |
| Application Layer | Orchestrierung des Gesamtablaufs | `algorithm.py` (`run_light`) |
| Algorithm Layer | Nachbarschaftsoperatoren, Auswahlstrategien, Acceptance, Reseeding | `operators.py`, Teile in `algorithm.py` |
| Evaluation Layer | Decoder/Timing, Validierung, Zielwert, Auslastung | `timing.py`, `validation.py`, `fitness_calculator.py` |
| Infrastructure Layer | Import/Export, Visualisierung, Performance-Reporting | `data_import.py`, `visualization.py`, `performance_tracking.py` |

### 15.3 Kernschnittstellen (Code-Blueprint)

Die folgenden Schnittstellen sollten als stabile Verträge verstanden werden:

1. Initiallosungserzeugung:
  - Input: Problemdaten + Config + RNG
  - Output: Menge von initialen `Solution`-Objekten

2. Finalisierung/Decoder:
  - Input: strukturelle Lösung (insbesondere `order_sequence`)
  - Output: zeitlich vollständig dekodierte Lösung inkl. Ressourcenbelegung
  - Schritte: `compress_Route` -> `generate_timing` -> Validierung -> Auslastung -> Fitness

3. Validierung:
  - Input: dekodierte Lösung
  - Output: Fehlerliste (`_validation_errors`) und Gültigkeitsstatus

4. Zielbewertung:
  - Input: validierte, dekodierte Losung
  - Output: `fitness` plus `fitness_components`

5. Operator-Anwendung:
  - Input: Lightweight-Copy, selektierter Auftrag, Operator-Kontext
  - Output: geänderte Lösung oder Skip-Flag (`_skip_finalization`)

6. Evolutionssteuerung:
  - Top-K Selektion
  - Kandidatenerzeugung (Order-Auswahl + Operator)
  - Acceptance
  - Merge/Trim
  - Stagnation/Reseeding

### 15.4 Datenvertrage fur Formalisierung

Für eine späte mathematische Formulierung sollten die folgenden Vertragsobjekte explizit genutzt werden:

1. ProblemData:
  - `orders`, `agvs`, `uavs`, `stations`, `anchor_points`, `distance_matrix`

2. OptimizationConfig:
  - Populations- und Evolutionsparameter
  - Operatorraten und Auswahlparameter
  - Zeit-/Penalty-/Energieparameter

3. DecodedSolution:
  - Routenpunkte mit `ArrivalTime`, `DepartureTime`, `assigned_agv_slot`
  - UAV-Sequenzen mit `StartTime`, `EndTime`, `assigned_fly_level`, `loaded_*`, `unloaded_*`
  - Energie-Tracking pro Ressource

4. ValidationReport:
  - `errors`, `is_valid`, optional kategorisierte Violations

5. ObjectiveResult:
  - `fitness`, `fitness_components`

### 15.5 Kontrollfluss je Generation (strukturorientiert)

1. Top-K aus aktueller Population ziehen.
2. Pro Top-K-Lösung genau einen Kandidaten erzeugen.
3. Auftrag selektieren (zufällig vs. penalty-basiert).
4. Operator selektieren (intra/inter/uav).
5. Operator anwenden.
6. Falls `_skip_finalization=True`: Kandidat verwerfen oder uberspringen.
7. Kandidat finalisieren (Decoder + Validierung + Auslastung + Fitness).
8. Acceptance gegen Schwelle prüfen.
9. Akzeptierte Kandidaten mergen, sortieren, auf `population_size` trimmen.
10. Stagnation prüfen und ggf. reseeden.

### 15.6 Bewusst offen gelassene Teile (fur ChatGPT)

Diese Artefakte sollen in einem nachgelagerten Schritt erstellt werden:

1. Finale mathematische Zielfunktion in Gleichungsform.
2. Vollständige Nebenbedingungen (Mengen, Indizes, Variablen, Domänen).
3. Formale Ressourcen- und Zeitkonsistenzgleichungen.
4. Wissenschaftlicher Pseudocode in publikationsreifer Form.

### 15.7 Dokumentations-Checkliste fur spate Modellableitung

Vor der Übergabe an ChatGPT sollten diese Informationen explizit in der Doku stehen:

1. Alle Mengen/Indizes mit Symbolik (z.B. Orders, AGVs, UAVs, Anchors, Zeitachse).
2. Vollständige Parameterliste mit Einheiten und Wertebereichen.
3. Entscheidungsvariablen inkl. Datentyp und Bedeutung.
4. Harte vs. weiche Nebenbedingungen klar getrennt.
5. Zielkomponenten und Gewichtungen klar getrennt.
6. Annahmen (deterministisch/stochastisch, Preemption, Zeitmodell, etc.).

Mit dieser Struktur kann die finale mathematische Formulierung und der finale Pseudocode im nächsten Schritt systematisch erzeugt werden.

---

*Stand: April 2026 – beschreibt den aktuellen Implementierungsstand des MulTraSys-Optimierungsmodells.*
