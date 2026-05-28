# main.py
from __future__ import annotations
from algorithm import Algorithm, AlgorithmConfig
import os
import sys
import logging
import matplotlib.pyplot as plt
import random
from typing import Dict
import pandas as pd  # optional: für Debug-Ausgaben
from models import (
    Order, AGV, UAV, Solution,
    AnchorPoint, Station
)
# --- deine Module / Dateien ---
from data_import import get_test_data, import_general_data

from fitness_calculator import FitnessCalculator
from visualization import (
    plot_energy_timelines,
    save_all_data_to_excel,
    plot_gantt_charts,
    plot_subsystem_utilization_bar,
)
from performance_tracking import (
    export_performance_to_excel,
    plot_performance_analysis,
    create_performance_summary_text
)

# -----------------------------
# Logging
# -----------------------------

def setup_logging(to_console: bool = True) -> None:
    """
    Configure root logger.
    - to_console: wenn False → keine Ausgabe ins Terminal
    """
    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)


    if logger.handlers:
        return

    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

    if to_console:
        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)
        ch.setFormatter(formatter)
        logger.addHandler(ch)

    fh = logging.FileHandler("optimization.log", encoding="utf-8")
    fh.setLevel(logging.DEBUG)
    fh.setFormatter(formatter)
    logger.addHandler(fh)

    # Suppress verbose matplotlib font debug noise
    logging.getLogger("matplotlib").setLevel(logging.WARNING)
    logging.getLogger("matplotlib.font_manager").setLevel(logging.WARNING)
    logging.getLogger("matplotlib.pyplot").setLevel(logging.WARNING)
    logging.getLogger("matplotlib.image").setLevel(logging.WARNING)
    logging.getLogger("matplotlib.backends").setLevel(logging.WARNING)
    # Suppress PIL (Pillow) PNG stream debug
    logging.getLogger("PIL").setLevel(logging.WARNING)



# -----------------------------
# Main
# -----------------------------

def main() -> None:
    setup_logging(to_console=False)
    logger = logging.getLogger(__name__)
    logger.setLevel(logging.INFO)

    # Reproduzierbarkeit
    random.seed(42)
    
    # Erstelle Export-Ordner mit Zeitstempel
    from datetime import datetime
    timestamp = datetime.now().strftime("%d%m%Y_%H%M")
    export_folder = os.path.join("export_data", timestamp)
    os.makedirs(export_folder, exist_ok=True)
    logger.info(f"Export-Ordner erstellt: {export_folder}")

    try:
        # Excel-Pfad: immer data/simulation_input.xlsx relativ zum Skript-Verzeichnis
        _script_dir = os.path.dirname(os.path.abspath(__file__))
        excel_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(_script_dir, "data","Study","study_2",  "simulation_input.xlsx")
        
        logger.info(f"Lade Stations-/Auftragsdaten aus: {excel_path}")
        if not os.path.exists(excel_path):
            raise FileNotFoundError(f"Excel file not found at: {excel_path}")


        #####     EXCEL IMPORT     ######
        orders: Dict[str, Order]
        agvs: Dict[str, AGV]
        uavs: Dict[str, UAV]
        distance_matrix: pd.DataFrame
        stations: Dict[str, Station]
        anchor_points: Dict[str, AnchorPoint]

        orders, agvs, uavs, distance_matrix, stations, anchor_points = get_test_data(
            excel_path=excel_path
        )
        
        # Importiere die GeneralData
        general_data = import_general_data(excel_path)
        
        if general_data:
            # Daten verwenden
            energy_cost_per_kwh = general_data['energy_cost_per_kwh']
            nominal_voltage_UAV = general_data['nominal_voltage_UAV']
            nominal_voltage_AGV = general_data['nominal_voltage_AGV']
            
        # --- Debug-Infos (optional) ---
        print("\n=== Distanzmatrix (Ausschnitt) ===")
        with pd.option_context('display.max_rows', 10, 'display.max_columns', 10):
            try:
                print(distance_matrix)
            except Exception:
                print("<Distance matrix available but not printable>")

        print("\n=== AGVs ===")
        for agv_id, agv_obj in agvs.items():
            print(f"  {agv_id}: {agv_obj}")

        print("\n=== UAVs ===")
        for uav_id, uav_obj in uavs.items():
            print(f"  {uav_id}: {uav_obj}")

        print("\n=== Orders ===")
        for order_id, order_obj in orders.items():
            print(f"  {order_id}: {order_obj}")

        print("\n=== Stations ===")
        for station_id, station_obj in stations.items():
            print(f"  {station_id}: {station_obj}")

        print("\n=== Anchors ===")
        for anchor_id, anchor_obj in anchor_points.items():
            print(f"  {anchor_id}: {anchor_obj}")

        logger.info("Starte HGA-Light...")

        # ---------------------------
        # KONFIGURATION (vereinfacht)
        # ---------------------------
        
        cfg = AlgorithmConfig(
            # === POPULATIONSGRÖSSEN ===
            initial_population_size=100,               # Anzahl zufällig erzeugter Startlösungen
            population_size=50,                        # Beste Lösungen (Working Set)
            top_k=20,                                  # Top-K für lokale Optimierung (Platzhalter)
            
            # === EVOLUTION ===
            max_generations=1000,                       # Maximale Anzahl Generationen (0 = nur Initial Population)
            stagnation_limit=5,                        # Reseeding nach X Generationen ohne Verbesserung
            reseeding_ratio=0.2,                       # 20% der Population durch neue Lösungen ersetzen
            acceptance_tolerance=0.1,                  # Akzeptanzschwelle für neue Lösungen (relative Verbesserung in %)
            
            # === LOKALE OPERATOREN ===
            operator_selection="random",               # Auswahl-Strategie: "random", "weighted", "all", "single"
            operator_weights=None,                     # Gewichte für weighted selection (None = uniform)
            x_random=0.4,                              # 50% zufällige Order-Auswahl (vs. penalty-basiert)
            intra_rate=0.4,                           # 33% Intra-AGV Relocation
            inter_rate=0.4,                           # 33% Inter-AGV Relocation (Rest = UAV-Relocate)
            
            # === GRUNDPARAMETER ===
            penalty_rate=1.0,                          # Penalty-Faktor (dimensionslos)
            order_policy="shuffle",                    # "shuffle" | "earliest_start" | "earliest_end"
            timing_debug=False,                        # Debug-Ausgaben für Timing
            
            # === ENERGIE ===
            energy_costs_per_kwh=energy_cost_per_kwh,  # €/kWh
            agv_nominal_voltage=nominal_voltage_AGV,   # V (Batterie in Ah)
            uav_nominal_voltage=nominal_voltage_UAV,   # V (Batterie in Ah)

            # === UI ===
            show_progress=True,                        # Fortschrittsbalken anzeigen
        )


        hga = Algorithm(
            orders=orders,
            agvs=agvs,
            uavs=uavs,
            distance_matrix=distance_matrix,
            stations=stations,
            anchor_points=anchor_points,
            config=cfg,
            rng_seed=42,
        )
        
        best_solution, performance = hga.run_light()
        initial_best = hga.best_initial  # Beste Lösung der Initialpopulation

        # --- Export: Beste Lösung der Initialpopulation (still) ---
        if initial_best is not None:
            initial_folder = os.path.join(export_folder, "initial_population")
            os.makedirs(initial_folder, exist_ok=True)
            try:
                save_all_data_to_excel(
                    initial_best,
                    distance_matrix,
                    pd.read_excel(excel_path, sheet_name="AGV"),
                    pd.read_excel(excel_path, sheet_name="UAV"),
                    nominal_voltage_AGV,
                    nominal_voltage_UAV,
                    energy_cost_per_kwh,
                    pd.read_excel(excel_path, sheet_name="Coordinates"),
                    filename="initial_best_results.xlsx",
                    export_folder=initial_folder,
                )
                plot_gantt_charts(initial_best,
                    show_energy=True,
                    show_utilization=True,
                    show_orders_agv=True,
                    show_anchor_agv_slots=False,
                    show_anchor_uav_levels=False,
                    show_anchor_level_slots=True,
                    show_anchor_level_slots_detailed=False,
                    block=False,
                    export_folder=initial_folder)
                plt.close('all')
            except Exception as exc:
                logger.warning(f"Export der Initialpopulation fehlgeschlagen: {exc}")

        # --- Ergebnisübersicht (einmalig) ---
        print("\n" + "="*80)
        print("ERGEBNISÜBERSICHT")
        print("="*80)
        if initial_best is not None:
            improvement = initial_best.fitness - best_solution.fitness
            pct = (improvement / initial_best.fitness * 100) if initial_best.fitness else 0.0
            print(f"  Initialbeste Fitness : {initial_best.fitness:.2f}")
            print(f"  Optimierte Fitness   : {best_solution.fitness:.2f}")
            print(f"  Verbesserung         : {improvement:.2f} ({pct:.1f}%)")
        else:
            print(f"  Beste Fitness        : {best_solution.fitness:.2f}")
        breakdown = hga.fcalc.tracking_energy_cost_breakdown(best_solution)
        print(f"  Energiekosten        : AGV {breakdown['AGV_kWh']:.4f} kWh | UAV {breakdown['UAV_kWh']:.4f} kWh | Gesamt {breakdown['Total_cost']:.2f} €")

        # --- Stille Exporte ---
        if cfg.max_generations > 0 and performance is not None:
            perf_excel_path = os.path.join(export_folder, "performance.xlsx")
            export_performance_to_excel(performance, perf_excel_path, operators=hga.active_operators)
            perf_plot_path = os.path.join(export_folder, "performance_analysis.png")
            plot_performance_analysis(performance, perf_plot_path)
            summary_text = create_performance_summary_text(performance, operators=hga.operators)
            perf_summary_path = os.path.join(export_folder, "performance_summary.txt")
            with open(perf_summary_path, "w", encoding="utf-8") as f:
                f.write(summary_text)

        save_all_data_to_excel(
            best_solution,
            distance_matrix,
            pd.read_excel(excel_path, sheet_name="AGV"),
            pd.read_excel(excel_path, sheet_name="UAV"),
            nominal_voltage_AGV,
            nominal_voltage_UAV,
            energy_cost_per_kwh,
            pd.read_excel(excel_path, sheet_name="Coordinates"),
            filename="optimization_results.xlsx",
            export_folder=export_folder,
        )

        plot_gantt_charts(best_solution,
            show_energy=True,                                  #energie-Timeline separat (siehe unten)
            show_utilization=True,                             #Subsystem-Auslastung separat (siehe unten)
            show_orders_agv=True,                               #Alle Aufträge im Gantt anzeigen (inkl. frühestes Starten und spätestes Enden)
            show_anchor_agv_slots=False,                        #AGV-Slots an Ankerpunkten anzeigen (nur Start-/Endzeit, nicht detaillierte Belegung)
            show_anchor_uav_levels=False,                       #UAV-Level an Ankerpunkten anzeigen (nur Start-/Endzeit, nicht detaillierte Belegung)
            show_anchor_agv_and_uav=True,                       #AGV-Slots und UAV-Level an Ankerpunkten kombiniert anzeigen (nur Start-/Endzeit, nicht detaillierte Belegung)  
            show_anchor_level_slots_detailed=False,             #Detaillierte Slot-Belegung an Ankerpunkten anzeigen (nur Start-/Endzeit, nicht UAV-Level)
            block=False,
            export_folder=export_folder)
        plt.close('all')

        print(f"\n✓ Export abgeschlossen: {export_folder}")
        logger.info("Fertig.")

    except Exception as e:
        logging.getLogger(__name__).error(f"Optimization error: {str(e)}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
