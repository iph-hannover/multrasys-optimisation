from typing import List, Tuple
from models import Order, AGV, UAV, AnchorPoint, Station
import pandas as pd
import logging
from dataclasses import dataclass
from typing import Dict, List, Tuple  # Sicherstellen, dass Dict korrekt importiert ist


### TESTDATEN AUS EXCEL ###

def import_general_data(excel_path: str) -> dict:
    """
    Liest die 'GeneralData' aus der Excel-Datei und gibt die Daten als Dictionary zurück.

    Args:
        excel_path (str): Der Pfad zur Excel-Datei.

    Returns:
        dict: Ein Dictionary mit den importierten Werten.
    """
    try:
        # Laden des GeneralData-Blatts aus der Excel-Datei
        df = pd.read_excel(excel_path, sheet_name="GeneralData")
        
        # Sicherstellen, dass die benötigten Spalten vorhanden sind
        required_columns = ['energy_cost_per_kwh', 'nominal_voltage_UAV', 'nominal_voltage_AGV']
        if not all(col in df.columns for col in required_columns):
            raise ValueError(f"Excel file must contain the following columns: {', '.join(required_columns)}")

        # Die Werte aus der ersten Zeile extrahieren (in diesem Fall gehen wir davon aus, dass nur eine Zeile existiert)
        data = df.iloc[0].to_dict()
        
        # Rückgabe der Werte als Dictionary
        return {
            'energy_cost_per_kwh': data['energy_cost_per_kwh'],
            'nominal_voltage_UAV': data['nominal_voltage_UAV'],
            'nominal_voltage_AGV': data['nominal_voltage_AGV']
        }
    except Exception as e:
        print(f"Error importing GeneralData: {e}")
        return {}
        
            


def import_station_and_anchor_data(
    excel_path: str,
    sheet_name: str = "Coordinates",
    default_max_fly_levels: int = 4,
    default_agv_slots: int = 2,
) -> Tuple[Dict[str, Station], Dict[str, AnchorPoint]]:
    """
    Lädt Stationen und Ankerpunkte aus Excel.
    Erwartete Spalten (mindestens): station_id, number, X_Coordinate, Y_Coordinate
    Optional: type ('path' wird ignoriert), anchor (bool), uav_only (bool),
              max_fly_levels, agv_slots

    Rückgabe:
      stations: Dict[str, Station]
      anchors:  Dict[str, AnchorPoint]
    """
    df = pd.read_excel(excel_path, sheet_name=sheet_name)
    stations: Dict[str, Station] = {}
    anchors: Dict[str, AnchorPoint] = {}

    for idx, row in df.iterrows():
        try:
            station_id_raw = row.get("station_id")
            if pd.isna(station_id_raw):
                continue
            sid = str(station_id_raw).strip().lower()

            number = row.get("number")
            if pd.isna(number):
                logging.warning(f"Zeile {idx}: 'number' fehlt für {sid}, übersprungen.")
                continue
            number = int(number)

            is_anchor = bool(row.get("is_anchor", False))
            uav_only = bool(row.get("uav_only", False))

            if is_anchor:
                max_levels = int(row.get("max_fly_levels", default_max_fly_levels)) if not pd.isna(row.get("max_fly_levels", None)) else default_max_fly_levels
                agv_slots = int(row.get("agv_slots", default_agv_slots)) if not pd.isna(row.get("agv_slots", None)) else default_agv_slots

                if sid in anchors:
                    logging.warning(f"Doppelte Anchor-ID: {sid} – überschreibe Eintrag.")
                anchors[sid] = AnchorPoint(
                    id=sid,
                    number=number,
                    max_fly_levels=max_levels,
                    agv_slots=agv_slots,
                )
            else:
                if sid in stations:
                    logging.warning(f"Doppelte Stations-ID: {sid} – überschreibe Eintrag.")
                # "anchor"-Spalte enthält den zugeordneten AnchorPoint (z.B. "t2") oder 0/leer
                anchor_id_raw = row.get("anchor", "")
                if pd.isna(anchor_id_raw) or str(anchor_id_raw).strip() in ("0", "0.0", ""):
                    anchor_id = ""
                else:
                    anchor_id = str(anchor_id_raw).strip().lower()
                stations[sid] = Station(
                    id=sid,
                    number=number,
                    uav_only=uav_only,
                    anchor_id=anchor_id,
                )

        except KeyError as e:
            logging.error(f"Fehlende Spalte in Zeile {idx}: {e}")
        except Exception as e:
            logging.error(f"Fehler beim Parsen von Zeile {idx}: {e}")

    return stations, anchors


def import_AGV_from_excel(excel_path: str) -> Dict[str, AGV]:
    df = pd.read_excel(excel_path, sheet_name='AGV')
    agvs = {}

    for _, row in df.iterrows():
        agvs[row['agv_id']] = AGV(
            id=row['agv_id'],
            number=row['number'],
            assigned_uav_ids=None,
            start_position=str(row['start_position']).strip().lower(),
            capacity=row['capacity'],
            speed=row['speed_(m/s)'],
            #current_position=row['start_position'],
            unloading_time=row['unloading_time_(s)'],
            loading_time=row['loading_time_(s)'],
            battery_capacity=row['battery_capacity_(Ah)'],
            battery_level=row['battery_level_(Ah)'],
            consumption_rate_driving=row['consumption_driving_(A)']/3600,  # Umrechnung von A in Ah/s
            consumption_rate_idle=row['consumption_idle_(A)']/3600,        # Umrechnung von A in Ah/s
            state="idle",           
        )
    return agvs



def import_UAV_from_excel(excel_path: str) -> Dict[str, UAV]:
    df = pd.read_excel(excel_path, sheet_name='UAV')
    uavs = {}

    for _, row in df.iterrows():
        uavs[row['uav_id']] = UAV(
            id=row['uav_id'],
            number=row['number'],
            agv_id=row['assigned_agv_id'],
            speed_loaded=row['speed_loaded_(m/s)'],
            speed_unloaded=row['speed_unloaded_(m/s)'],
            loading_time=row['loading_time_(s)'],
            unloading_time=row['unloading_time_(s)'],
            battery_capacity=row['battery_capacity_(Ah)'],
            consumption_rate_unloaded=row['consumption_rate_unloaded_(A)']/3600,  # Umrechnung von A in Ah/s
            consumption_rate_loaded=row['consumption_rate_loaded_(A)']/3600,      # Umrechnung von A in Ah/s
            charging_rate=row['charging_rate_(A)']/3600,                          # Umrechnung von A in Ah/s
            state="idle",
            battery_level=row['battery_level_(Ah)'] ,                             # Akkustand
            min_battery_level=0.2*row['battery_capacity_(Ah)']
        )
    return uavs


def import_orders_from_excel(excel_path: str, stations: Dict[str, Station]) -> Dict[str, Order]:
    df = pd.read_excel(excel_path, sheet_name='Transport Orders Study') # oder 'Transport Orders lose' oder 'Transport Orders 2'
    orders = {}

    for _, row in df.iterrows():
        source_id = str(row['source']).strip().lower()
        sink_id = str(row['sink']).strip().lower()
        order_id = row['order_id']
        orders[order_id] = Order(
            number=row['number'],
            id=order_id,
            source_id=source_id,
            sink_id=sink_id,
            source=stations[source_id],
            sink=stations[sink_id],
            time_window=(row['earliest_start'], row['latest_end']),
            status=row.get('status', 'pending'),                    # Standardwert 'pending'
            location=row.get('location', 'source')                 # Standardwert Source
        )
    return orders


def import_distance_matrix(file_path: str) -> pd.DataFrame:
    ###Läd die Distanzmatrix aus einer Excel-Datei und speichert sie als DataFrame.###

    global _distance_df
    # Lese die Distanzmatrix aus der Excel-Datei
    _distance_df = pd.read_excel(file_path,  sheet_name='DistanceMatrix', index_col=0)
    
    # Überprüfen, ob die Matrix korrekt geladen wurde
    if _distance_df.empty:
        raise ValueError("Die Distanzmatrix ist leer oder konnte nicht geladen werden.")
    
    # Normalisiere Stationsnamen zu Kleinbuchstaben (case-insensitive)
    _distance_df.index = _distance_df.index.str.lower()
    _distance_df.columns = _distance_df.columns.str.lower()
    
    # Debug-Ausgabe (optional)
    print("Distanzmatrix erfolgreich geladen:")
    print(_distance_df)
    
    return _distance_df


def format_coordinate(coord: Tuple[float, float]) -> Tuple[float, float]:
    """Format coordinate values to 4 decimal places."""
    return (round(coord[0], 4), round(coord[1], 4))


def print_station_info(station_coords: Dict[str, Tuple[float, float]]):
    """Debug function to print loaded station information."""
    print("\nLoaded Station Coordinates:")
    for station, coord in station_coords.items():
        formatted_coord = format_coordinate(coord)
        print(f"{station}: {formatted_coord}")
        

def get_test_data(excel_path: str) -> Tuple[Dict[str, Order], Dict[str, AGV], Dict[str, UAV], pd.DataFrame, Dict[str, Station], Dict[str, AnchorPoint]]:
    distance_matrix = import_distance_matrix(excel_path)
    stations, anchors = import_station_and_anchor_data(excel_path)

    orders = import_orders_from_excel(excel_path, stations)
    agvs = import_AGV_from_excel(excel_path)
    uavs = import_UAV_from_excel(excel_path)
    
    for agv in agvs.values():
        agv.assigned_uav_ids = []
        for uav in uavs.values():
            if uav.agv_id == agv.id:
                agv.assigned_uav_ids.append(uav.id)
            

    return orders, agvs, uavs, distance_matrix, stations, anchors


