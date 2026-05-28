"""
Performance Tracking für Optimierungs-Algorithmus

Dieses Modul stellt eine saubere Schnittstelle für Performance-Tracking bereit,
um den Algorithmus-Code von Tracking-Logik zu trennen.

Hauptklasse: PerformanceTracker
- Verwaltet AlgorithmPerformance-Objekt
- Erstellt IterationPerformance-Records pro Generation
- Sammelt Metriken während der Evolution
- Berechnet aggregierte Statistiken

Export-Funktionen:
- export_performance_to_excel(): Excel-Export mit mehreren Sheets
- plot_performance_analysis(): Visualisierung mit 6 Subplots
- create_performance_summary_text(): Textuelle Zusammenfassung
"""

from __future__ import annotations
import time
from typing import List, Optional, Dict, Any
from pathlib import Path
from models import AlgorithmPerformance, IterationPerformance, Solution


class PerformanceTracker:
    """
    Zentrale Klasse für Performance-Tracking während der Optimierung.
    
    Verantwortlichkeiten:
    ---------------------
    1. Zeitmetriken erfassen (Iteration, Lokale Suche, Reseeding)
    2. Lösungsmetriken zählen (generiert, valide, invalide)
    3. Fitness-Verbesserungen tracken
    4. IterationPerformance-Records erstellen
    5. Aggregierte Metriken in AlgorithmPerformance aktualisieren
    
    Verwendung:
    -----------
    ```python
    tracker = PerformanceTracker(algorithm_name="My Algorithm")
    
    # Initialpopulation
    tracker.start_initial_population()
    # ... generiere Lösungen ...
    tracker.end_initial_population()
    
    # Evolution
    for iteration in range(max_generations):
        tracker.start_iteration(iteration + 1, current_best_fitness)
        
        # Lokale Suche
        tracker.start_local_search()
        for candidate in candidates:
            tracker.increment_generated()
            # ... optimiere ...
            if valid:
                tracker.increment_valid()
            else:
                tracker.increment_invalid()
        tracker.end_local_search()
        
        # Reseeding (optional)
        if needs_reseeding:
            tracker.start_reseed()
            # ... erzeuge neue Lösungen ...
            tracker.end_reseed()
        
        # Iterations-Ende
        tracker.end_iteration(
            new_best_fitness=best.fitness,
            population_size=len(population),
            top_k_size=len(top_k),
            stagnation_counter=stagnation_counter
        )
    
    # Abschluss
    tracker.finalize()
    performance = tracker.get_performance()
    ```
    """
    
    def __init__(self, algorithm_name: str = "Algorithm"):
        """
        Initialisiere Performance-Tracker.
        
        Parameter:
        ----------
        algorithm_name : str
            Name des Algorithmus für Reporting
        """
        self.performance = AlgorithmPerformance(
            algorithm_name=algorithm_name,
            start_time=time.time()
        )
        
        # Aktuelle Iterations-Daten (temporär während Iteration)
        self._current_iteration_number: Optional[int] = None
        self._current_iteration_start: Optional[float] = None
        self._current_best_fitness_before: Optional[float] = None
        
        # Temporäre Zeitstempel für Phasen
        self._local_search_start: Optional[float] = None
        self._local_search_duration: float = 0.0
        self._reseed_start: Optional[float] = None
        self._reseed_duration: float = 0.0
        
        # Temporäre Zähler für aktuelle Iteration
        self._generated_solutions: int = 0
        self._valid_solutions: int = 0
        self._invalid_solutions: int = 0
        self._skipped_solutions: int = 0
        self._local_search_candidates: int = 0
        self._local_search_accepted: int = 0
        
        # Verbesserungs-Tracking für einzelne Kandidaten
        self._improved_solutions: int = 0
        self._worsened_solutions: int = 0
        self._stagnant_solutions: int = 0
        
        # Reseeding-Tracking
        self._reseed_solutions_to_top_k: int = 0
        
        # Initialpopulation-Tracking
        self._initial_population_start: Optional[float] = None
    
    # =========================================================================
    # INITIALPOPULATION
    # =========================================================================
    
    def start_initial_population(self) -> None:
        """Markiere Start der Initialpopulations-Generierung."""
        self._initial_population_start = time.time()
    
    def end_initial_population(self) -> None:
        """
        Markiere Ende der Initialpopulations-Generierung.
        Berechnet initial_population_duration.
        """
        if self._initial_population_start is not None:
            duration = time.time() - self._initial_population_start
            self.performance.initial_population_duration = duration
    
    def set_avg_time_per_valid_solution(self, avg_time: float) -> None:
        """
        Setze durchschnittliche Zeit zur Generierung einer validen Lösung.
        Wird für Opportunity-Cost-Analyse verwendet.
        
        Parameter:
        ----------
        avg_time : float
            Durchschnittliche Zeit (s) pro valider Lösung
        """
        self.performance.avg_time_per_valid_solution = avg_time
    
    # =========================================================================
    # ITERATIONS-TRACKING
    # =========================================================================
    
    def start_iteration(self, iteration_number: int, current_best_fitness: float) -> None:
        """
        Markiere Start einer Iteration.
        
        Parameter:
        ----------
        iteration_number : int
            Nummer der Iteration (1-basiert)
        current_best_fitness : float
            Beste Fitness vor dieser Iteration (für Vergleich)
        """
        self._current_iteration_number = iteration_number
        self._current_iteration_start = time.time()
        self._current_best_fitness_before = current_best_fitness
        
        # Reset temporäre Zähler für diese Iteration
        self._generated_solutions = 0
        self._valid_solutions = 0
        self._invalid_solutions = 0
        self._skipped_solutions = 0
        self._local_search_candidates = 0
        self._local_search_accepted = 0
        self._local_search_duration = 0.0
        self._reseed_duration = 0.0
        
        # Reset Verbesserungs-Zähler
        self._improved_solutions = 0
        self._worsened_solutions = 0
        self._stagnant_solutions = 0
    
    def end_iteration(
        self,
        new_best_fitness: float,
        population_size: int,
        top_k_size: int,
        stagnation_counter: int,
        population_fitness_values: Optional[List[float]] = None,
        population_solutions: Optional[List] = None
    ) -> None:
        """
        Markiere Ende einer Iteration und erstelle IterationPerformance-Record.
        
        Parameter:
        ----------
        new_best_fitness : float
            Beste Fitness nach dieser Iteration
        population_size : int
            Aktuelle Populationsgröße
        top_k_size : int
            Größe der Top-K Selection
        stagnation_counter : int
            Anzahl Iterationen ohne Verbesserung
        population_fitness_values : Optional[List[float]]
            Fitness-Werte aller Lösungen in Population (für Diversitätsberechnung)
        population_solutions : Optional[List]
            Liste aller Solutions in der Population (für Origin-Tracking)
        """
        if self._current_iteration_start is None:
            raise RuntimeError("end_iteration() called without start_iteration()")
        
        iteration_end = time.time()
        iteration_duration = iteration_end - self._current_iteration_start
        
        # Berechne Fitness-Verbesserung
        fitness_improvement = self._current_best_fitness_before - new_best_fitness
        is_improvement = fitness_improvement > 1e-6  # Schwellwert für numerische Stabilität
        
        # Berechne Diversitätsmetriken (falls Fitness-Werte gegeben)
        fitness_std_dev = 0.0
        avg_population_fitness = new_best_fitness
        worst_fitness = new_best_fitness
        
        if population_fitness_values and len(population_fitness_values) > 1:
            import statistics
            fitness_std_dev = statistics.stdev(population_fitness_values)
            avg_population_fitness = statistics.mean(population_fitness_values)
            worst_fitness = max(population_fitness_values)
        
        # Zähle Lösungs-Herkünfte (falls Solutions übergeben)
        solution_origins = {}
        if population_solutions:
            from collections import Counter
            origins = [sol.created_by for sol in population_solutions]
            solution_origins = dict(Counter(origins))
        
        # Erstelle IterationPerformance-Record
        iter_perf = IterationPerformance(
            iteration_number=self._current_iteration_number,
            
            # Zeitmetriken
            iteration_duration=iteration_duration,
            local_search_duration=self._local_search_duration,
            reseed_duration=self._reseed_duration,
            avg_solution_duration=(
                self._local_search_duration / max(1, self._generated_solutions)
                if self._generated_solutions > 0 else 0.0
            ),
            
            # Lösungsmetriken
            generated_solutions=self._generated_solutions,
            valid_solutions=self._valid_solutions,
            invalid_solutions=self._invalid_solutions,
            skipped_solutions=self._skipped_solutions,
            
            # Qualitätsmetriken
            best_fitness=new_best_fitness,
            improved_solutions=self._improved_solutions,
            worsened_solutions=self._worsened_solutions,
            stagnant_solutions=self._stagnant_solutions,
            avg_population_fitness=avg_population_fitness,
            worst_fitness=worst_fitness,
            top_k_size=top_k_size,
            
            # Verbesserungsmetriken
            fitness_improvement=fitness_improvement,
            relative_improvement=(
                (fitness_improvement / self._current_best_fitness_before * 100.0)
                if self._current_best_fitness_before > 0 else 0.0
            ),
            is_improvement=is_improvement,
            stagnation_counter=stagnation_counter,
            
            # Lokale Suche Metriken
            local_search_candidates=self._local_search_candidates,
            local_search_accepted=self._local_search_accepted,
            local_search_rejected=self._local_search_candidates - self._local_search_accepted,
            
            # Diversitätsmetriken
            fitness_std_dev=fitness_std_dev,
            solution_origins=solution_origins,
        )
        
        # Füge zur Performance-Historie hinzu
        self.performance.add_iteration(iter_perf)
        
        # Reset für nächste Iteration
        self._current_iteration_number = None
        self._current_iteration_start = None
        self._current_best_fitness_before = None
    
    # =========================================================================
    # LOKALE SUCHE
    # =========================================================================
    
    def start_local_search(self, candidates_count: Optional[int] = None) -> None:
        """
        Markiere Start der lokalen Suche.
        
        Parameter:
        ----------
        candidates_count : Optional[int]
            Anzahl zu evaluierender Kandidaten (falls bekannt)
        """
        self._local_search_start = time.time()
        if candidates_count is not None:
            self._local_search_candidates = candidates_count
    
    def end_local_search(self, accepted_count: Optional[int] = None) -> None:
        """
        Markiere Ende der lokalen Suche.
        
        Parameter:
        ----------
        accepted_count : Optional[int]
            Anzahl akzeptierter Moves (falls bekannt)
        """
        if self._local_search_start is not None:
            self._local_search_duration = time.time() - self._local_search_start
            self._local_search_start = None
        
        if accepted_count is not None:
            self._local_search_accepted = accepted_count
    
    def increment_generated(self) -> None:
        """Inkrementiere Zähler für generierte Lösungen."""
        self._generated_solutions += 1
    
    def increment_valid(self) -> None:
        """Inkrementiere Zähler für valide Lösungen."""
        self._valid_solutions += 1
    
    def increment_invalid(self) -> None:
        """Inkrementiere Zähler für invalide Lösungen."""
        self._invalid_solutions += 1
    
    def increment_skipped(self) -> None:
        """Inkrementiere Zähler für übersprungene Lösungen (keine Änderung durch Operator)."""
        self._skipped_solutions += 1
    
    def increment_improved(self) -> None:
        """Inkrementiere Zähler für verbesserte Kandidaten (Fitness gesunken)."""
        self._improved_solutions += 1
    
    def increment_worsened(self) -> None:
        """Inkrementiere Zähler für verschlechterte Kandidaten (Fitness gestiegen)."""
        self._worsened_solutions += 1
    
    def increment_stagnant(self) -> None:
        """Inkrementiere Zähler für stagnierende Kandidaten (Fitness gleich)."""
        self._stagnant_solutions += 1
    
    def increment_local_search_candidate(self) -> None:
        """Inkrementiere Zähler für evaluierte Kandidaten."""
        self._local_search_candidates += 1
    
    def increment_local_search_accepted(self) -> None:
        """Inkrementiere Zähler für akzeptierte Moves."""
        self._local_search_accepted += 1
    
    # =========================================================================
    # RESEEDING
    # =========================================================================
    
    def start_reseed(self) -> None:
        """Markiere Start der Reseeding-Phase."""
        self._reseed_start = time.time()
    
    def end_reseed(self, solutions_to_top_k: int = 0) -> None:
        """
        Markiere Ende der Reseeding-Phase.
        
        Parameter:
        ----------
        solutions_to_top_k : int
            Anzahl der Reseed-Lösungen, die es in die Top-K geschafft haben
        """
        if self._reseed_start is not None:
            self._reseed_duration = time.time() - self._reseed_start
            self._reseed_start = None
        
        # Tracke Reseed-to-Top-K
        self._reseed_solutions_to_top_k += solutions_to_top_k
        self.performance.total_reseed_solutions_to_top_k += solutions_to_top_k
    
    # =========================================================================
    # FINALISIERUNG
    # =========================================================================
    
    def finalize(self) -> None:
        """
        Finalisiere Performance-Tracking nach Abschluss des Algorithmus.
        Berechnet alle aggregierten Metriken.
        """
        self.performance.end_time = time.time()
        self.performance.finalize()
    
    def get_performance(self) -> AlgorithmPerformance:
        """
        Gib das finale AlgorithmPerformance-Objekt zurück.
        
        Returns:
        --------
        AlgorithmPerformance
            Performance-Daten für Export und Visualisierung
        """
        return self.performance


# =============================================================================
# EXPORT UND VISUALISIERUNG
# =============================================================================

def export_performance_to_excel(performance: AlgorithmPerformance, output_path: str = "export_data/performance.xlsx", operators: Optional[List] = None) -> None:
    """
    Exportiere AlgorithmPerformance-Daten in Excel-Datei mit mehreren Sheets.
    
    Sheets:
    -------
    1. Summary: Gesamtübersicht
    2. Iterations: Detaillierte Iterations-Historie
    3. Operator_Success: Erfolgsraten pro Operator (mit detaillierten Fehlerkategorien)
    4. Top10_Fitness: Top-10 Fitness-Werte pro Iteration
    
    Parameter:
    ----------
    performance : AlgorithmPerformance
        Performance-Objekt mit allen Tracking-Daten
    output_path : str
        Pfad zur Ausgabe-Datei (default: "export_data/performance.xlsx")
    operators : Optional[List]
        Liste der LocalSearchOperator-Instanzen für detaillierte Statistiken
    """
    import pandas as pd
    
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    try:
        with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
            # ===== Sheet 1: Summary =====
            summary_data = {
                'Metrik': [
                'Algorithmus',
                'Gesamtlaufzeit (s)',
                'Initialpopulation (s)',
                'Durchschn. Iteration (s)',
                'Durchschn. Lokale Suche (s)',
                'Durchschn. Lösung (s)',
                '',
                'Iterationen gesamt',
                'Lösungen generiert',
                'Lösungen valide',
                'Lösungen invalide',
                'Lösungen übersprungen',
                'Valide-Rate (%)',
                '',
                'Beste Fitness',
                'Iteration mit bester Fitness',
                'Finale Top-K Größe',
                '',
                'Verbesserungen',
                'Stagnationen',
                'Verbesserungsrate (%)',
                'Max. Stagnations-Phase',
                '',
                'Lokale Suche Kandidaten',
                'Lokale Suche Akzeptiert',
                'Lokale Suche Erfolgsrate (%)',
                'Kapazitätsfilter Rejects',
                '',
                'Durchschn. Fitness StdDev',
                'Durchschn. Unique Lösungen',
                '',
                'Ø Zeit pro valider Lösung (s)',
                'Alternative Lösungen möglich',
            ],
            'Wert': [
                performance.algorithm_name,
                f"{performance.total_duration:.2f}",
                f"{performance.initial_population_duration:.2f}",
                f"{performance.avg_iteration_duration:.2f}",
                f"{performance.avg_local_search_duration:.2f}",
                f"{performance.avg_solution_duration:.2f}",
                '',
                performance.total_iterations,
                performance.total_generated_solutions,
                performance.total_valid_solutions,
                performance.total_invalid_solutions,
                performance.total_skipped_solutions,
                f"{performance.valid_solution_rate:.2f}",
                '',
                f"{performance.best_fitness_overall:.4f}",
                performance.best_fitness_iteration,
                performance.final_top_k_size,
                '',
                performance.total_improvements,
                performance.total_stagnations,
                f"{performance.improvement_rate:.2f}",
                performance.max_stagnation_streak,
                '',
                performance.total_local_search_candidates,
                performance.total_local_search_accepted,
                f"{performance.local_search_success_rate:.2f}",
                performance.total_capacity_filter_rejects,
                '',
                f"{performance.avg_fitness_std_dev:.4f}",
                f"{performance.avg_unique_solutions:.2f}",
                '',
                f"{performance.avg_time_per_valid_solution:.3f}",
                f"{performance.total_alternative_solutions_possible:.1f}",
            ],
            'Beschreibung': [
                'Name des verwendeten Algorithmus',
                'Gesamte Laufzeit des Algorithmus von Start bis Ende',
                'Zeit für die Erstellung der initialen Population',
                'Durchschnittliche Dauer einer Iteration (Generation)',
                'Durchschnittliche Dauer der lokalen Suchphase pro Iteration',
                'Durchschnittliche Zeit zur Generierung einer einzelnen Lösung',
                '',
                'Gesamtanzahl durchgeführter Iterationen/Generationen',
                'Gesamtanzahl erzeugter Lösungen über alle Iterationen',
                'Anzahl gültiger Lösungen (erfüllen alle Constraints)',
                'Anzahl ungültiger Lösungen (verletzen Constraints)',
                'Anzahl übersprungener Lösungen (Operator machte keine Änderung)',
                'Prozentsatz valider Lösungen von allen generierten',
                '',
                'Beste (niedrigste) Fitness über alle Iterationen',
                'Iterationsnummer, in der die beste Fitness erreicht wurde',
                'Anzahl Lösungen in der finalen Top-K Population',
                '',
                'Anzahl Iterationen mit Verbesserung der Population',
                'Anzahl Iterationen ohne Verbesserung (Stagnation)',
                'Prozentsatz der Iterationen mit Verbesserung',
                'Längste Phase ohne Verbesserung (Anzahl Iterationen)',
                '',
                'Gesamtanzahl geprüfter Kandidaten in lokaler Suche',
                'Anzahl akzeptierter Verbesserungen durch lokale Suche',
                'Erfolgsrate der lokalen Suche (% akzeptiert von Kandidaten)',
                'Anzahl durch Kapazitätsfilter verworfener Einfügungen',
                '',
                'Durchschnittliche Standardabweichung der Fitness in Population',
                'Durchschnittliche Anzahl eindeutiger Lösungen pro Iteration',
                '',
                'Durchschnittliche Zeit zur Generierung einer validen Lösung (Baseline)',
                'Anzahl alternativer Lösungen, die statt lokaler Suche generiert werden könnten',
            ]
            }
            df_summary = pd.DataFrame(summary_data)
            df_summary.to_excel(writer, sheet_name='Summary', index=False)
            
            # ===== Sheet 2: Iterations =====
            if performance.iterations:
                iterations_data = []
                for it in performance.iterations:
                    iterations_data.append({
                    'Iteration': it.iteration_number,
                    'Dauer (s)': it.iteration_duration,
                    'Lokale Suche (s)': it.local_search_duration,
                    'Finalisierung (s)': it.finalization_duration,
                    'Reseed (s)': it.reseed_duration,
                    'Ø Lösung (s)': it.avg_solution_duration,
                    'Generiert': it.generated_solutions,
                    'Valide': it.valid_solutions,
                    'Invalide': it.invalid_solutions,
                    'Übersprungen': it.skipped_solutions,
                    'Beste Fitness': it.best_fitness,
                    'Schlechteste Fitness': it.worst_fitness,
                    'Ø Fitness (Population)': it.avg_population_fitness,
                    'Fitness StdDev': it.fitness_std_dev,
                    'Top-K': it.top_k_size,
                    'Verbessert': it.improved_solutions,
                    'Verschlechtert': it.worsened_solutions,
                    'Stagniert': it.stagnant_solutions,
                    'Fitness-Verbesserung': it.fitness_improvement,
                    'Rel. Verbesserung (%)': it.relative_improvement,
                    'Verbesserung?': 'Ja' if it.is_improvement else 'Nein',
                    'Stagnation Counter': it.stagnation_counter,
                    'LS Kandidaten': it.local_search_candidates,
                    'LS Akzeptiert': it.local_search_accepted,
                    'LS Rejected': it.local_search_rejected,
                    'Kapazitäts-Rejects': it.capacity_filter_rejects,
                    'Unique Lösungen': it.unique_solutions,
                    'Alternative Lösungen': it.alternative_solutions_possible,
                    })
                    # Füge Solution Origins als separate Spalten hinzu
                    if it.solution_origins:
                        for origin, count in it.solution_origins.items():
                            iterations_data[-1][f'Origin: {origin}'] = count
                df_iterations = pd.DataFrame(iterations_data)
                df_iterations.to_excel(writer, sheet_name='Iterations', index=False)
            
            # ===== Sheet 3: Operator Success Rates (Detailliert) =====
            if operators:
                # Nutze detaillierte Statistiken direkt von den Operator-Objekten
                operator_data = []
                for operator in operators:
                    stats = operator.get_stats()
                    operator_data.append({
                        'Operator': stats['name'],
                        'Status': 'AKTIV' if stats['active'] else 'INAKTIV',
                        'Applied': stats['applied'],
                        'Improved': stats['improved'],
                        'Worsened': stats['worsened'],
                        'Stagnant': stats['stagnant'],
                        'Invalid': stats['invalid'],
                        'Success Rate (%)': stats['success_rate'],
                    })
                df_operators = pd.DataFrame(operator_data)
                df_operators.to_excel(writer, sheet_name='Operator_Success', index=False)
            elif performance.operator_success_rate_aggregated:
                # Fallback: Nutze aggregierte Daten (ohne detaillierte Fehler-Kategorien)
                operator_data = []
                for operator, (accepted, total) in performance.operator_success_rate_aggregated.items():
                    improved = accepted
                    success_rate = (accepted / total * 100.0) if total > 0 else 0.0
                    operator_data.append({
                        'Operator': operator,
                        'Status': 'AKTIV',
                        'Applied': total,
                        'Improved': improved,
                        'Worsened': '?',
                        'Stagnant': '?',
                        'Invalid': total - improved,
                        'Success Rate (%)': f"{success_rate:.2f}%",
                    })
                df_operators = pd.DataFrame(operator_data)
                df_operators.to_excel(writer, sheet_name='Operator_Success', index=False)
            else:
                # Fallback: Leeres Sheet mit Platzhaltern für kommende Operatoren
                operator_data = [
                    {'Operator': 'Intra-AGV Relocate', 'Status': 'INAKTIV', 'Applied': 0, 'Improved': 0, 'Worsened': 0, 'Stagnant': 0, 'Invalid': 0, 'Success Rate (%)': '0.0%'},
                    {'Operator': 'Inter-AGV Relocate', 'Status': 'INAKTIV', 'Applied': 0, 'Improved': 0, 'Worsened': 0, 'Stagnant': 0, 'Invalid': 0, 'Success Rate (%)': '0.0%'},
                    {'Operator': 'Inter-UAV Relocate', 'Status': 'INAKTIV', 'Applied': 0, 'Improved': 0, 'Worsened': 0, 'Stagnant': 0, 'Invalid': 0, 'Success Rate (%)': '0.0%'},
                ]
                df_operators = pd.DataFrame(operator_data)
                df_operators.to_excel(writer, sheet_name='Operator_Success', index=False)
            
            # ===== Sheet 4: Top-10 Fitness Timeline =====
            if performance.iterations:
                top10_data = []
                for it in performance.iterations:
                    row = {'Iteration': it.iteration_number}
                    for i, fitness in enumerate(it.top_10_fitness, 1):
                        row[f'Rank_{i}'] = fitness
                    top10_data.append(row)
                df_top10 = pd.DataFrame(top10_data)
                df_top10.to_excel(writer, sheet_name='Top10_Fitness', index=False)
        
            print(f"✓ Performance-Daten exportiert nach: {output_path}")
    
    except Exception as e:
        print(f"✗ Fehler beim Exportieren der Performance-Daten: {e}")
        import traceback
        traceback.print_exc()
        raise


def plot_performance_analysis(performance: AlgorithmPerformance, output_path: str = "export_data/performance_analysis.png") -> None:
    """
    Erstelle erweiterte Visualisierungen der Performance-Daten.
    
    Erzeugt 6 Subplots in 3x2 Grid:
    1. Konvergenz (Beste Fitness pro Iteration)
    2. Lokale Suche: Kandidaten & Erfolgsrate (Stacked Bar mit Prozenten)
    3. Zeitanalyse (Stacked Area)
    4. Diversität (Fitness StdDev & Unique Solutions)
    5. Filter-Statistiken (Kapazität, Validierung, Rekonstruktion)
    6. Operator-Erfolgsraten (Horizontales Balkendiagramm)
    
    Parameter:
    ----------
    performance : AlgorithmPerformance
        Performance-Objekt mit allen Tracking-Daten
    output_path : str
        Pfad zur Ausgabe-Datei (default: "export_data/performance_analysis.png")
    """
    import matplotlib.pyplot as plt
    
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    iterations = performance.iterations
    if not iterations:
        print("Keine Iterations-Daten verfügbar!")
        return
    
    fig, axes = plt.subplots(3, 2, figsize=(16, 14))
    fig.suptitle(f'Performance-Analyse: {performance.algorithm_name}', fontsize=18, fontweight='bold')
    
    # 1. Konvergenz (Beste Fitness pro Iteration)
    ax1 = axes[0, 0]
    iter_nums = [it.iteration_number for it in iterations]
    best_fitness = [it.best_fitness for it in iterations]
    ax1.plot(iter_nums, best_fitness, marker='o', linewidth=2)
    ax1.set_xlabel('Iteration')
    ax1.set_ylabel('Beste Fitness')
    ax1.set_title('Konvergenz-Verlauf')
    ax1.grid(True, alpha=0.3)
    
    # 2. Verbesserungen vs. Verschlechterungen (Stacked Bar mit Prozenten)
    ax2 = axes[0, 1]
    improvements = [it.improved_solutions for it in iterations]
    worsenings = [it.worsened_solutions for it in iterations]
    stagnations = [it.stagnant_solutions for it in iterations]
    
    # Berechne Gesamtkandidaten pro Iteration
    total_candidates = [i+w+s for i,w,s in zip(improvements, worsenings, stagnations)]
    
    # Stacked Bar
    ax2.bar(iter_nums, improvements, label='Verbessert', color='green', alpha=0.7)
    ax2.bar(iter_nums, worsenings, bottom=improvements, label='Verschlechtert', color='red', alpha=0.7)
    ax2.bar(iter_nums, stagnations, 
            bottom=[i+w for i,w in zip(improvements, worsenings)],
            label='Stagniert', color='gray', alpha=0.7)
    
    # Prozentuale Erfolgsrate als Linie auf zweiter Y-Achse
    ax2_twin = ax2.twinx()
    success_rates = [(i/t*100 if t > 0 else 0) for i, t in zip(improvements, total_candidates)]
    ax2_twin.plot(iter_nums, success_rates, color='darkgreen', marker='*', 
                  linewidth=2, markersize=8, label='Erfolgsrate (%)')
    
    ax2.set_xlabel('Iteration')
    ax2.set_ylabel('Anzahl Kandidaten')
    ax2_twin.set_ylabel('Erfolgsrate (%)', color='darkgreen')
    ax2.set_title('Lokale Suche: Kandidaten & Erfolgsrate')
    ax2.legend(loc='upper left')
    ax2_twin.legend(loc='upper right')
    ax2_twin.tick_params(axis='y', labelcolor='darkgreen')
    ax2.grid(True, alpha=0.3)
    
    # 3. Zeitanalyse (Stacked Area)
    ax3 = axes[1, 0]
    ls_times = [it.local_search_duration for it in iterations]
    fin_times = [it.finalization_duration for it in iterations]
    reseed_times = [it.reseed_duration for it in iterations]
    
    ax3.fill_between(iter_nums, 0, ls_times, label='Lokale Suche', alpha=0.7)
    ax3.fill_between(iter_nums, ls_times, 
                     [ls+fin for ls, fin in zip(ls_times, fin_times)],
                     label='Finalisierung', alpha=0.7)
    ax3.fill_between(iter_nums, 
                     [ls+fin for ls, fin in zip(ls_times, fin_times)],
                     [ls+fin+rs for ls, fin, rs in zip(ls_times, fin_times, reseed_times)],
                     label='Reseed', alpha=0.7)
    
    ax3.set_xlabel('Iteration')
    ax3.set_ylabel('Zeit (s)')
    ax3.set_title('Zeitverteilung pro Iteration')
    ax3.legend()
    ax3.grid(True, alpha=0.3)
    
    # 4. Diversität (Fitness StdDev & Unique Solutions)
    ax4 = axes[1, 1]
    ax4_twin = ax4.twinx()
    
    std_devs = [it.fitness_std_dev for it in iterations]
    unique = [it.unique_solutions for it in iterations]
    
    line1 = ax4.plot(iter_nums, std_devs, color='blue', marker='o', label='Fitness StdDev')
    line2 = ax4_twin.plot(iter_nums, unique, color='orange', marker='s', label='Unique Lösungen')
    
    ax4.set_xlabel('Iteration')
    ax4.set_ylabel('Fitness StdDev', color='blue')
    ax4_twin.set_ylabel('Unique Lösungen', color='orange')
    ax4.set_title('Diversität der Population')
    ax4.tick_params(axis='y', labelcolor='blue')
    ax4_twin.tick_params(axis='y', labelcolor='orange')
    ax4.grid(True, alpha=0.3)
    
    # Legende kombinieren
    lines = line1 + line2
    labels = [l.get_label() for l in lines]
    ax4.legend(lines, labels, loc='upper right')
    
    # 5. Filter-Statistiken
    ax5 = axes[2, 0]
    capacity_rejects = [it.capacity_filter_rejects for it in iterations]
    ls_candidates = [it.local_search_candidates for it in iterations]
    ls_rejected = [it.local_search_rejected for it in iterations]
    
    # Berechne Prozentsätze
    capacity_reject_pct = [(cr/lsc*100 if lsc > 0 else 0) for cr, lsc in zip(capacity_rejects, ls_candidates)]
    validation_reject_pct = [(lsr/lsc*100 if lsc > 0 else 0) for lsr, lsc in zip(ls_rejected, ls_candidates)]
    
    ax5.plot(iter_nums, capacity_reject_pct, color='red', marker='x', label='Kapazitätsfilter (%)', linewidth=2)
    ax5.plot(iter_nums, validation_reject_pct, color='orange', marker='o', label='Verworfene Kandidaten (%)', linewidth=2)
    
    ax5.set_xlabel('Iteration')
    ax5.set_ylabel('Anteil verworfener Kandidaten (%)')
    ax5.set_title('Filter-Effizienz')
    ax5.legend()
    ax5.grid(True, alpha=0.3)
    
    # 6. Operator-Erfolgsraten (horizontales Balkendiagramm)
    ax6 = axes[2, 1]
    if performance.operator_success_rate_aggregated:
        operators = []
        success_rates = []
        totals = []
        
        for op, (accepted, total) in sorted(performance.operator_success_rate_aggregated.items()):
            if total > 0:
                operators.append(op)
                success_rates.append((accepted / total) * 100.0)
                totals.append(total)
        
        if operators:
            # Färbe nach Erfolgsrate
            colors = ['green' if sr >= 50 else 'orange' if sr >= 20 else 'red' for sr in success_rates]
            bars = ax6.barh(operators, success_rates, color=colors, alpha=0.7)
            
            # Füge Werte hinzu
            for i, (bar, rate, total) in enumerate(zip(bars, success_rates, totals)):
                ax6.text(rate + 2, i, f'{rate:.1f}% (n={total})', va='center', fontsize=9)
            
            ax6.set_xlabel('Erfolgsrate (%)')
            ax6.set_title('Operator-Erfolgsraten')
            ax6.grid(True, alpha=0.3, axis='x')
            ax6.set_xlim(0, max(success_rates) + 15 if success_rates else 100)
        else:
            ax6.text(0.5, 0.5, 'Keine Operator-Daten', ha='center', va='center', transform=ax6.transAxes)
            ax6.set_title('Operator-Erfolgsraten')
    else:
        ax6.text(0.5, 0.5, 'Keine Operator-Daten', ha='center', va='center', transform=ax6.transAxes)
        ax6.set_title('Operator-Erfolgsraten')
    
    plt.tight_layout()
    plt.savefig(output_path, dpi=300, bbox_inches='tight')
    plt.close()


def create_performance_summary_text(performance: AlgorithmPerformance, operators: Optional[List] = None) -> str:
    """
    Erstelle textuelle Zusammenfassung der Performance inkl. Operator- und Reseeding-Statistiken.
    
    Parameter:
    ----------
    performance : AlgorithmPerformance
        Performance-Objekt
    operators : Optional[List]
        Liste der LocalSearchOperator-Instanzen (für Statistiken)
    
    Rückgabe:
    ---------
    str
        Formatierte Zusammenfassung
    """
    summary = f"""
{'='*80}
PERFORMANCE-ZUSAMMENFASSUNG: {performance.algorithm_name}
{'='*80}

LAUFZEIT:
  Gesamt:               {performance.total_duration:.2f}s
  Initialpopulation:    {performance.initial_population_duration:.2f}s
  Ø Iteration:          {performance.avg_iteration_duration:.2f}s
  Ø Lokale Suche:       {performance.avg_local_search_duration:.2f}s
  Ø Lösung:             {performance.avg_solution_duration:.2f}s

LÖSUNGEN:
  Iterationen:          {performance.total_iterations}
  Generiert:            {performance.total_generated_solutions}
  Valide:               {performance.total_valid_solutions} ({performance.valid_solution_rate:.1f}%)
  Invalide:             {performance.total_invalid_solutions}
  Übersprungen:         {performance.total_skipped_solutions} (Operator ohne Änderung)

QUALITÄT:
  Beste Fitness:        {performance.best_fitness_overall:.4f}
  (bei Iteration {performance.best_fitness_iteration})
  Finale Top-K:         {performance.final_top_k_size}

KONVERGENZ:
  Verbesserungen:       {performance.total_improvements} ({performance.improvement_rate:.1f}%)
  Stagnationen:         {performance.total_stagnations}
  Max. Stagnation:      {performance.max_stagnation_streak} Iterationen
"""
    
    # === OPERATOR-STATISTIKEN ===
    if operators:
        summary += f"\n{'='*80}\n"
        summary += "OPERATOR-STATISTIKEN\n"
        summary += f"{'='*80}\n"
        for operator in operators:
            stats = operator.get_stats()
            status = "✓ AKTIV" if operator.active else "○ INAKTIV"
            summary += f"{status} | {stats['name']:25s} | Applied: {stats['applied']:4d} | "
            summary += f"Improved: {stats['improved']:4d} | Success: {stats['success_rate']}\n"
        summary += f"{'='*80}\n"
    
    # === RESEEDING-STATISTIKEN ===
    if performance.total_reseed_events > 0:
        summary += f"\n{'='*80}\n"
        summary += "RESEEDING-STATISTIKEN\n"
        summary += f"{'='*80}\n"
        summary += f"Reseed-Events:              {performance.total_reseed_events}\n"
        summary += f"Generierte Lösungen:        {performance.total_reseed_solutions_generated}\n"
        # Hole top_k aus dem Performance-Objekt (default 20 falls nicht verfügbar)
        top_k_size = performance.final_top_k_size if performance.final_top_k_size > 0 else 20
        summary += f"Davon in Top-{top_k_size} gelandet:    {performance.total_reseed_solutions_to_top_k}\n"
        summary += f"Top-K Success Rate:         {performance.reseed_to_top_k_rate:.1f}%\n"
        summary += f"{'='*80}\n"
    
    return summary


def print_performance_summary(performance: AlgorithmPerformance, operators: Optional[List] = None) -> None:
    """
    Gibt Performance-Zusammenfassung auf der Konsole aus.
    
    Parameter:
    ----------
    performance : AlgorithmPerformance
        Performance-Objekt
    operators : Optional[List]
        Liste der LocalSearchOperator-Instanzen (für Statistiken)
    """
    summary = create_performance_summary_text(performance, operators)
    print(summary)
