from __future__ import annotations
import os
from typing import Dict, List, Optional, Tuple

import pandas as pd
from models import Solution, Order, UAV_Sequence, AGV_RoutePoint

import matplotlib.pyplot as plt



# -----------------------------
# Helpers
# -----------------------------

def _extract_order(obj) -> Optional[Order]:
    """Return Order object from various assignment shapes (dataclass or dict)."""
    if obj is None:
        return None
    if hasattr(obj, "order"):
        return getattr(obj, "order")
    if isinstance(obj, dict):
        return obj.get("order")
    return None

def _extract_order_id(obj) -> Optional[str]:
    o = _extract_order(obj)
    return getattr(o, "id", None)

def _routepoint_order_ids(point: AGV_RoutePoint) -> List[str]:
    """Extract order_ids from a route point without mutating it.
    Supports either:
      - point.assigned_orders_AGV: list of dicts or objects with .order
      - point.assigned_orders: single assignment or list
    """
    order_ids: List[str] = []
    raw = getattr(point, "assigned_orders_AGV", None)
    if raw is not None:
        try:
            for x in (raw or []):
                oid = _extract_order_id(x)
                if oid is not None:
                    order_ids.append(oid)
        except Exception:
            pass
    else:
        single = getattr(point, "assigned_orders", None)
        if single is None:
            return []
        # allow list or single object
        if isinstance(single, list):
            for x in single:
                oid = _extract_order_id(x)
                if oid is not None:
                    order_ids.append(oid)
        else:
            oid = _extract_order_id(single)
            if oid is not None:
                order_ids.append(oid)
    return order_ids



# -----------------------------
# Timeline tables / Orders report
# -----------------------------

def generate_orders_report_df(solution: Solution) -> pd.DataFrame:
    """
    Baut ein DF je Auftrag mit:
      - genutztem AGV / UAV (Pickup/Delivery) & Anchor
      - tatsächlichen Zeiten (actual_*_time)
      - Zeitfenster (earliest_start / latest_end)
      - Checks (pickup_ok / delivery_ok)
      - Lateness (Sekunden) & penalty_cost je Auftrag
    Erwartet, dass timing.py die actual_* Felder in OrderAssignment setzt
    und bei soft windows ggf. penalty_cost gepflegt wurde.
    """
    rows: List[Dict] = []
    oa_map = solution.order_assignments or {}

    for order_id, oa in oa_map.items():
        order: Order = oa.order
        oid = order.id if order else order_id
        src = order.source_id if order else None
        dst = order.sink_id if order else None
        tw = (order.time_window or (None, None)) if order else (None, None)
        earliest, latest = tw[0], tw[1]

        rows.append({
            "order_id": str(oid),
            "source": str(src),
            "sink": str(dst),
            "earliest_start": earliest,
            "latest_end": latest,
            "agv_id": oa.agv_id,
            "pickup_uav_id": oa.pickup_uav_id,
            "pickup_anchor": oa.pickup_anchor,
            "actual_pickup_time": oa.actual_pickup_time,
            "delivery_uav_id": oa.delivery_uav_id,
            "delivery_anchor": oa.delivery_anchor,
            "actual_delivery_time": oa.actual_delivery_time,
            "penalty_cost": oa.penalty_cost,
        })


    df = pd.DataFrame(rows)

    # optionale Sortierung: erst nach latest_end, dann order_id
    if not df.empty:
        sort_cols = [c for c in ["latest_end", "order_id"] if c in df.columns]
        df = df.sort_values(sort_cols).reset_index(drop=True)

    return df

# -----------------
# Utilization plots
# -----------------
def _split_subsystem_key(key: str) -> Tuple[str, str]:
    if not isinstance(key, str):
        return "UNKNOWN", str(key)
    if ":" not in key:
        return "UNKNOWN", key
    prefix, identifier = key.split(":", 1)
    return prefix, identifier


def _sort_subsystem_key(key: str):
    try:
        prefix, ident = _split_subsystem_key(key)
        import re
        m = re.search(r"(\d+)$", ident)
        num = int(m.group(1)) if m else 0
        return (prefix, num, ident)
    except Exception:
        return (str(key), 0, str(key))


def _extract_utilization_pair(value) -> Tuple[float, float]:
    # Rückwärtskompatibel: altes Flat-Format wird als temporal interpretiert.
    if isinstance(value, dict):
        temporal = value.get("temporal", 0.0)
        capacity = value.get("capacity", 0.0)
    else:
        temporal = value
        capacity = 0.0

    try:
        temporal = max(0.0, float(temporal))
    except Exception:
        temporal = 0.0
    try:
        capacity = max(0.0, float(capacity))
    except Exception:
        capacity = 0.0
    return temporal, capacity


def plot_subsystem_utilization_bar(solution, title: str = "Subsystem Utilization (%)"):
    """Zeigt je Subsystem die zeitliche und kapazitive Auslastung als gruppierte Balken."""
    import matplotlib.pyplot as plt
    import numpy as np

    util = solution.subsystem_utilization or {}
    if not util:
        print("Keine Subsystem-Auslastung vorhanden.")
        return

    labels = sorted(list(util.keys()), key=_sort_subsystem_key)
    temporal_values = []
    capacity_values = []
    for label in labels:
        temporal, capacity = _extract_utilization_pair(util.get(label))
        temporal_values.append(temporal * 100.0)
        capacity_values.append(capacity * 100.0)

    x = np.arange(len(labels), dtype=float)
    width = 0.38

    fig, ax = plt.subplots(figsize=(10, 4.5))
    bars_temporal = ax.bar(x - width / 2.0, temporal_values, width=width, color="#1f77b4", label="Zeitliche Auslastung")
    bars_capacity = ax.bar(x + width / 2.0, capacity_values, width=width, color="#2ca02c", label="Kapazitive Auslastung")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=0)
    ax.set_ylabel("Auslastung [%]")
    ax.set_title(title)
    ax.set_ylim(0, 100)
    ax.grid(axis='y', linestyle='--', alpha=0.3)

    for b, v in zip(bars_temporal, temporal_values):
        ax.text(b.get_x() + b.get_width()/2, b.get_height() + 1, f"{v:.1f}%", ha='center', va='bottom', fontsize=8)
    for b, v in zip(bars_capacity, capacity_values):
        ax.text(b.get_x() + b.get_width()/2, b.get_height() + 1, f"{v:.1f}%", ha='center', va='bottom', fontsize=9)

    ax.legend(loc="upper right")
    plt.tight_layout()
    plt.show(block=False)

def plot_subsystem_utilization_boxplot(solutions: List, title: str = "Subsystem Utilization Boxplot"):
    """Boxplot der zeitlichen Auslastung über mehrere Lösungen."""
    if not solutions:
        print("Keine Lösungen für Boxplot übergeben.")
        return
    # collect keys
    keys = set()
    for sol in solutions:
        util = sol.subsystem_utilization or {}
        keys.update(util.keys())
    keys = sorted(keys, key=_sort_subsystem_key)
    data = []
    for k in keys:
        vals = []
        for sol in solutions:
            util = sol.subsystem_utilization or {}
            if k in util:
                temporal, _ = _extract_utilization_pair(util[k])
                vals.append(temporal * 100.0)
        data.append(vals if vals else [0.0])

    fig, ax = plt.subplots(figsize=(9, 5))
    ax.boxplot(data, labels=keys, showmeans=True)
    ax.set_ylabel("Auslastung [%]")
    ax.set_title(title)
    ax.grid(axis='y', linestyle='--', alpha=0.3)
    plt.tight_layout()
    plt.show(block=False)


def generate_timeline_table(solution: Solution) -> pd.DataFrame:
    rows: List[dict] = []

    # AGV timeline (anchors + stations)
    for agv_id, route_points in solution.agv_routes.items():
        for p in route_points:
            uav_seq_ids = p.UAV_Sequence_ids or []
            agv_seq_ids = p.AGV_Sequence_ids or []
            order_ids = _routepoint_order_ids(p)

            # Arrival row
            rows.append({
                "vehicle_type": "AGV",
                "vehicle_id": agv_id,
                "agv_id": agv_id,
                "event": "arrive",
                "location": p.Point,
                "is_anchor": p.is_anchor,
                "time": p.ArrivalTime,
                "order_ids": order_ids,
                "uav_seq_ids": uav_seq_ids,
                "agv_seq_ids": agv_seq_ids,
            })

            # Departure row
            rows.append({
                "vehicle_type": "AGV",
                "vehicle_id": agv_id,
                "agv_id": agv_id,
                "event": "depart",
                "location": p.Point,
                "is_anchor": p.is_anchor,
                "time": p.DepartureTime,
                "order_ids": order_ids,
                "uav_seq_ids": uav_seq_ids,
                "agv_seq_ids": agv_seq_ids,
            })

    # UAV timeline from sequences (seq_id canonical)
    sequences: Dict[str, UAV_Sequence] = solution.uav_sequences or {}
    for sid, seq in sequences.items():
        uav_id = seq.UAV_id
        anchor_point_id = seq.anchor
        oa = seq.assign_order
        related_order_id = _extract_order_id(oa)
        related_agv_id = oa.agv_id if oa is not None else None

        # Start row
        rows.append({
            "vehicle_type": "UAV",
            "vehicle_id": uav_id,
            "uav_id": uav_id,
            "agv_id": related_agv_id,
            "event": "start",
            "location": anchor_point_id,
            "is_anchor": True,
            "time": seq.StartTime,
            "seq_id": sid,
            "order_id": related_order_id,
        })

        # End row
        rows.append({
            "vehicle_type": "UAV",
            "vehicle_id": uav_id,
            "uav_id": uav_id,
            "agv_id": related_agv_id,
            "event": "end",
            "location": anchor_point_id,
            "is_anchor": True,
            "time": seq.EndTime,
            "seq_id": sid,
            "order_id": related_order_id,
        })

    df = pd.DataFrame(rows)
    # better sorting if times are numeric
    if not df.empty and "time" in df.columns:
        try:
            df["time"] = pd.to_numeric(df["time"])
            df = df.sort_values(by=["time", "vehicle_type", "event"]).reset_index(drop=True)
        except Exception:
            pass
    return df


def generate_energy_tracking_df(solution: Solution) -> pd.DataFrame:
    """Erstellt ein konsolidiertes DataFrame aller EnergyRecords (UAV + AGV)."""
    rows = []
    # UAV
    for uav_id, lst in (solution.UAV_energy_tracking or {}).items():
        for rec in lst:
            rows.append({
                "Vehicle": uav_id,
                "Type": "UAV",
                "StartTime": rec.start_time,
                "EndTime": rec.end_time,
                "BatteryStart": rec.battery_level_start,
                "BatteryEnd": rec.battery_level_end,
                "Reason": rec.reason,
                "Point": rec.point.Point if rec.point else None,
                "Order": rec.order.id if rec.order else None,
            })
    # AGV
    for agv_id, lst in (solution.AGV_energy_tracking or {}).items():
        for rec in lst:
            rows.append({
                "Vehicle": agv_id,
                "Type": "AGV",
                "StartTime": rec.start_time,
                "EndTime": rec.end_time,
                "BatteryStart": rec.battery_level_start,
                "BatteryEnd": rec.battery_level_end,
                "Reason": rec.reason,
                "Point": rec.point.Point if rec.point else None,
                "Order": rec.order.id if rec.order else None,
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        df.sort_values(["StartTime","Vehicle","EndTime"], inplace=True, ignore_index=True)
    return df


def generate_energy_summary_df(
    solution: Solution,
    *,
    agv_voltage: float,
    uav_voltage: float,
    energy_cost_per_kwh: float,
) -> pd.DataFrame:
    """Erstellt ein aggregiertes Energie-Report-DataFrame (pro Vehicle + Summen)."""
    rows = []

    def _delta_ah(rec) -> float:
        try:
            start = float(rec.battery_level_start)
            end = float(rec.battery_level_end)
        except Exception:
            return 0.0
        return max(0.0, start - end)

    # UAV
    for uav_id, lst in (solution.UAV_energy_tracking or {}).items():
        for rec in lst:
            if str(rec.reason).lower() != "flight energy":
                continue
            delta_ah = _delta_ah(rec)
            rows.append({
                "Type": "UAV",
                "Vehicle": str(uav_id),
                "Energy_Ah": delta_ah,
                "Energy_Wh": uav_voltage * delta_ah,
            })

    # AGV
    for agv_id, lst in (solution.AGV_energy_tracking or {}).items():
        for rec in lst:
            reason = str(rec.reason).lower()
            if reason not in ("drive", "uav induction supply"):
                continue
            delta_ah = _delta_ah(rec)
            rows.append({
                "Type": "AGV",
                "Vehicle": str(agv_id),
                "Energy_Ah": delta_ah,
                "Energy_Wh": agv_voltage * delta_ah,
            })

    if not rows:
        return pd.DataFrame(columns=[
            "Group",
            "Type",
            "Vehicle",
            "Energy_Ah",
            "Energy_Wh",
            "Energy_kWh",
            "Cost_EUR",
        ])

    df = pd.DataFrame(rows)
    agg_vehicle = df.groupby(["Type", "Vehicle"], as_index=False).sum(numeric_only=True)
    agg_vehicle.insert(0, "Group", "vehicle")

    agg_type = df.groupby(["Type"], as_index=False).sum(numeric_only=True)
    agg_type["Vehicle"] = "ALL"
    agg_type.insert(0, "Group", "type_total")

    total = df[["Energy_Ah", "Energy_Wh"]].sum().to_frame().T
    total["Type"] = "ALL"
    total["Vehicle"] = "ALL"
    total.insert(0, "Group", "total")

    out = pd.concat([agg_vehicle, agg_type, total], ignore_index=True)
    out["Energy_kWh"] = out["Energy_Wh"] / 1000.0
    out["Cost_EUR"] = out["Energy_kWh"] * float(energy_cost_per_kwh)

    for col in ("Energy_Ah", "Energy_Wh", "Energy_kWh", "Cost_EUR"):
        out[col] = out[col].round(6)

    order = [
        "Group",
        "Type",
        "Vehicle",
        "Energy_Ah",
        "Energy_Wh",
        "Energy_kWh",
        "Cost_EUR",
    ]
    out = out[order]
    return out


def generate_utilization_report_df(solution: Solution) -> pd.DataFrame:
    """Erstellt ein DataFrame der zeitlichen und kapazitiven Auslastung je Subsystem."""
    columns = [
        "ResourceType",
        "ResourceID",
        "TemporalRatio",
        "TemporalPercent",
        "CapacityRatio",
        "CapacityPercent",
    ]
    util = solution.subsystem_utilization or {}
    if not util:
        return pd.DataFrame(columns=columns)

    rows = []
    for key, value in util.items():
        resource_type, resource_id = _split_subsystem_key(key)
        temporal, capacity = _extract_utilization_pair(value)

        rows.append({
            "ResourceType": resource_type,
            "ResourceID": resource_id,
            "TemporalRatio": temporal,
            "TemporalPercent": temporal * 100.0,
            "CapacityRatio": capacity,
            "CapacityPercent": capacity * 100.0,
        })

    df = pd.DataFrame(rows, columns=columns)
    if not df.empty:
        df["TemporalPercent"] = df["TemporalPercent"].round(2)
        df["TemporalRatio"] = df["TemporalRatio"].round(6)
        df["CapacityPercent"] = df["CapacityPercent"].round(2)
        df["CapacityRatio"] = df["CapacityRatio"].round(6)
        df.sort_values(["ResourceType", "ResourceID"], inplace=True, ignore_index=True)
    return df


def plot_energy_timelines(solution: Solution, title: str = "Energiezustände aller Fahrzeuge") -> None:
    """
    Plottet die Batterielevel von UAVs und AGVs über die Zeit.
    
    Args:
        solution: Solution-Objekt mit gefüllten ChargingOperations
        title: Titel des Plots
    """
    df = generate_energy_tracking_df(solution)
    if df.empty:
        print("Keine ChargingOperations vorhanden.")
        return

    plt.figure(figsize=(12, 6))

    vehicles = df["Vehicle"].unique()
    colors = plt.cm.get_cmap("tab10", len(vehicles))

    for i, vid in enumerate(vehicles):
        vehicle_ops = df[df["Vehicle"] == vid].copy().sort_values(["StartTime","EndTime"])  # sicher sortiert

        # Filter: entferne Null-Dauer-Operationen ohne Batterieveränderung
        vehicle_ops = vehicle_ops[~(
            (vehicle_ops["StartTime"] == vehicle_ops["EndTime"]) &
            (vehicle_ops["BatteryStart"] == vehicle_ops["BatteryEnd"])
        )]

        # Baue eine konsolidierte Serienliste (Zeit, Batterie) ohne doppelte Zeitpunkte
        series: List[tuple] = []
        last_time: Optional[float] = None
        last_battery: Optional[float] = None
        for _, row in vehicle_ops.iterrows():
            s = float(row["StartTime"])
            e = float(row["EndTime"])
            b_start = float(row["BatteryStart"])
            b_end = float(row["BatteryEnd"])

            # Falls StartTime kleiner als letzter Zeitpunkt (unsortierte oder überlappende Daten) -> überspringe oder korrigiere
            if last_time is not None and s < last_time:
                # überspringe diesen Startpunkt (inkonsistente Reihenfolge)
                continue

            # Neuen Startpunkt nur hinzufügen wenn Zeit sich ändert
            if last_time is None or s != last_time:
                series.append((s, b_start))
            else:
                # gleicher Zeitpunkt → ersetze Batterielevel durch aktuelles Start-Level
                series[-1] = (s, b_start)

            # Endpunkt behandeln
            # Wenn Endzeit == Startzeit und Batterie gleich → ignoriert (oben gefiltert)
            if e > s:
                # Falls derselbe Zeitpunkt bereits existiert, aktualisiere Batterie-Endwert
                if series and series[-1][0] == e:
                    series[-1] = (e, b_end)
                else:
                    series.append((e, b_end))

            last_time = series[-1][0]
            last_battery = series[-1][1]

        # Entferne aufeinanderfolgende Duplikate mit identischer Batterie (flache Segmente ohne Änderung)
        cleaned: List[tuple] = []
        for t, b in series:
            if cleaned and cleaned[-1][0] == t:
                cleaned[-1] = (t, b)  # gleiche Zeit → letzten Eintrag aktualisieren
            elif cleaned and cleaned[-1][1] == b:
                # gleiche Batterie wie vorher bei neuer Zeit → bleibt für Step sinnvoll (Plateau), nicht entfernen
                cleaned.append((t, b))
            else:
                cleaned.append((t, b))

        if not cleaned:
            continue
        times = [t for t, _ in cleaned]
        battery = [b for _, b in cleaned]
        plt.step(times, battery, where="post", label=f"{vid}", color=colors(i))

    plt.xlabel("Zeit [s]")
    plt.ylabel("Batteriestand [Ah]")
    plt.title(title)
    plt.grid(True)
    plt.legend()
    plt.tight_layout()
    plt.show(block=False)



def save_timeline_and_orders_to_excel(solution: Solution, filename: str = "timeline.xlsx") -> str:
    # Entfernt: Nicht von main.py verwendet
    raise NotImplementedError("Use save_timeline_to_excel or save_all_data_to_excel instead.")

def save_timeline_to_excel(solution: Solution, filename: str = "timeline.xlsx") -> str:

    export_dir = os.path.join(os.path.dirname(__file__), "export_data")
    os.makedirs(export_dir, exist_ok=True)
    path = os.path.join(export_dir, filename)

    timeline_df = generate_timeline_table(solution)
    orders_df = generate_orders_report_df(solution)
    energy_df = generate_energy_tracking_df(solution) 

    try:
        with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
            timeline_df.to_excel(writer, sheet_name="Timeline", index=False)
            orders_df.to_excel(writer, sheet_name="Orders", index=False)
            energy_df.to_excel(writer, sheet_name="EnergyReport", index=False)  
            
        print(f"Timeline, Orders, Energy and Fly Levels successfully saved to {path}")
    except Exception as e:
        print(f"Error saving orders/timeline/energyflylevels to Excel: {e}")

    return path



def save_all_data_to_excel(
    solution: Solution, 
    distance_matrix: pd.DataFrame,  # Matrix der Entfernungen zwischen Stationen
    agvs: pd.DataFrame,  # AGVs müssen übergeben werden
    uavs: pd.DataFrame,  # UAVs müssen übergeben werden
    agv_voltage: float,    # Spannung der AGVs (z.B. 24V)
    uav_voltage: float,    # Spannung der UAVs (z.B. 12V)
    energy_cost_per_kWh: float,  # Energiekosten in €/kWh
    coordinates: pd.DataFrame,  # DataFrame der Koordinaten für Stationen und Ankerpunkte
    filename: str = "optimization_results.xlsx",
    export_folder: str = None  # Optionaler Ordner für Export
) -> str:
    """
    Speichert mehrere Datenblätter:
            - 'Timeline'      (Zeitstempel der Routenpunkte)
      - 'Orders'        (Report mit AGV/UAV und Zeitfenstern)
      - 'RoutePoints'   (Daten über alle AGV Routenpunkte)
      - 'UAV_Sequences' (Daten über alle UAV-Sequenzen)
      - 'OrderAssignments' (Daten über alle Order Assignments)
        - 'utilization_report' (Auslastung je AGV/UAV für den aktuellen Lauf)
      - 'AGV_Parameters' (Parameter der AGVs)
      - 'UAV_Parameters' (Parameter der UAVs)
      - 'DistanceMatrix' (Entfernungen zwischen den Stationen)
      - 'General_Parameters' (Spannung und Energiekosten)
      - 'Coordinates' (Koordinaten für Stationen und Ankerpunkte)
    - 'EnergyReport'  (Lade-/Entlade-Historie gem. ChargingOperations)
    - 'EnergySummary' (Aggregat je Vehicle + Summen)

    Speichert in 'export_data/' und gibt den vollständigen Pfad zurück.
    """
    # Zielpfad vorbereiten
    if export_folder is None:
        export_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "export_data")
    else:
        export_dir = export_folder
    os.makedirs(export_dir, exist_ok=True)
    path = os.path.join(export_dir, filename)

    # DataFrames erzeugen
    timeline_df = generate_timeline_table(solution)
    orders_df = generate_orders_report_df(solution)
    energy_df = generate_energy_tracking_df(solution)
    energy_summary_df = generate_energy_summary_df(
        solution,
        agv_voltage=agv_voltage,
        uav_voltage=uav_voltage,
        energy_cost_per_kwh=energy_cost_per_kWh,
    )
    utilization_df = generate_utilization_report_df(solution)
    
    # RoutePoints (AGV-Routenpunkte) - erweitert: AGV_Sequence_ids analog zu UAV_Sequence_ids
    route_points_data = []
    for agv_id, route in solution.agv_routes.items():
        for rp in route:
            seq_ids = rp.UAV_Sequence_ids or []
            seq_ids_str = ';'.join(str(s) for s in seq_ids)
            agv_seq_ids = rp.AGV_Sequence_ids or []
            agv_seq_ids_str = ';'.join(str(s) for s in agv_seq_ids)
            order_ids = _routepoint_order_ids(rp)
            assigned_order_ids_str = ';'.join(order_ids)

            # Support single dataclass in attribute 'assigned_orders'
            route_points_data.append({
                'AGV_ID': agv_id,
                'Point': rp.Point,
                'ArrivalTime': rp.ArrivalTime,
                'DepartureTime': rp.DepartureTime,
                'AssignedOrders': assigned_order_ids_str,
                'UAV_Sequence_ids': seq_ids,
                'UAV_Sequence_ids_str': seq_ids_str,
                'AGV_Sequence_ids': agv_seq_ids,
                'AGV_Sequence_ids_str': agv_seq_ids_str,
            })
    route_points_df = pd.DataFrame(route_points_data)

    # UAV_Sequences
    uav_sequences_data = []
    for seq_id, seq in solution.uav_sequences.items():
        assigned_order_id = None
        if seq.assign_order:
            assigned_order_id = _extract_order_id(seq.assign_order)
        uav_sequences_data.append({
            'Seq_ID': seq_id,
            'UAV_ID': seq.UAV_id,
            'Anchor': seq.anchor,
            'Station': seq.station,
            'role': seq.Role,
            'StartTime': seq.StartTime,
            'EndTime': seq.EndTime,
            'AssignedOrder': assigned_order_id,
            'AssignedFlyLevel': seq.assigned_fly_level,
        })
    uav_sequences_df = pd.DataFrame(uav_sequences_data)

    # AGV_Sequences
    agv_sequences_data = []
    for seq_id, seq in (solution.agv_sequences or {}).items():
        assigned_order_id = None
        if seq.assign_order:
            assigned_order_id = _extract_order_id(seq.assign_order)
        agv_sequences_data.append({
            'Seq_ID': seq_id,
            'AGV_ID': seq.AGV_id,
            'Station': seq.station,
            'role': seq.Role,
            'StartTime': seq.StartTime,
            'EndTime': seq.EndTime,
            'AssignedOrder': assigned_order_id,
        })
    agv_sequences_df = pd.DataFrame(agv_sequences_data)

    # OrderAssignments
    order_assignments_data = []
    for order_id, oa in (solution.order_assignments or {}).items():
        order_assignments_data.append({
            'Order_ID': order_id,
            'AGV_ID': oa.agv_id,
            'Pickup_UAV_ID': oa.pickup_uav_id,
            'Delivery_UAV_ID': oa.delivery_uav_id,
            'Pickup_Anchor': oa.pickup_anchor,
            'Actual_Pickup_Time': oa.actual_pickup_time,
            'Delivery_Anchor': oa.delivery_anchor,
            'Actual_Delivery_Time': oa.actual_delivery_time,
            'Penalty_Cost': oa.penalty_cost,
        })
    order_assignments_df = pd.DataFrame(order_assignments_data)

    # DistanceMatrix (Koordinaten der Stationen)
    # Hier solltest du den DataFrame direkt übergeben bekommen
    #distance_matrix_df = pd.DataFrame(distance_matrix)

    # Allgemeine Parameter (Spannung und Energiekosten)
    general_params_df = pd.DataFrame([{
        'AGV_Voltage': agv_voltage,  # Spannung für AGV
        'UAV_Voltage': uav_voltage,  # Spannung für UAV
        'EnergyCostPerKWh': energy_cost_per_kWh  # Energiekosten in €/kWh
    }])


    # Speichern der DataFrames in die Excel-Datei
    try:
        with pd.ExcelWriter(path, engine="xlsxwriter") as writer:
            # Schreiben der Tabellenblätter
            timeline_df.to_excel(writer, sheet_name="Timeline", index=False)
            orders_df.to_excel(writer, sheet_name="Orders", index=False)
            route_points_df.to_excel(writer, sheet_name="RoutePoints", index=False)
            uav_sequences_df.to_excel(writer, sheet_name="UAV_Sequences", index=False)
            agv_sequences_df.to_excel(writer, sheet_name="AGV_Sequences", index=False)
            order_assignments_df.to_excel(writer, sheet_name="OrderAssignments", index=False)
            agvs.to_excel(writer, sheet_name="AGV", index=False)
            uavs.to_excel(writer, sheet_name="UAV", index=False)
            distance_matrix.to_excel(writer, sheet_name="DistanceMatrix", index=False)
            general_params_df.to_excel(writer, sheet_name="General_Parameters", index=False)
            utilization_df.to_excel(writer, sheet_name="utilization_report", index=False)
            coordinates.to_excel(writer, sheet_name="Coordinates", index=False)
            # Optional/neu: Energie-Report in die gleichen Optimierungsergebnisse aufnehmen
            if energy_df is not None and not energy_df.empty:
                energy_df.to_excel(writer, sheet_name="EnergyReport", index=False)
            else:
                # leeres Blatt trotzdem anlegen für konsistente Struktur
                pd.DataFrame(columns=[
                    "Vehicle","StartTime","EndTime","BatteryStart","BatteryEnd","Reason","Point","Order"
                ]).to_excel(writer, sheet_name="EnergyReport", index=False)

            if energy_summary_df is not None and not energy_summary_df.empty:
                energy_summary_df.to_excel(writer, sheet_name="EnergySummary", index=False)
            else:
                pd.DataFrame(columns=[
                    "Group",
                    "Type",
                    "Vehicle",
                    "Energy_Ah",
                    "Energy_Wh",
                    "Energy_kWh",
                    "Cost_EUR",
                ]).to_excel(writer, sheet_name="EnergySummary", index=False)

    except Exception as e:
        print(f"Error saving data to Excel: {e}")

    return path


# plot_agv_gantt (kombiniertes AGV-Gantt) wurde entfernt auf Wunsch: bitte
# stattdessen `plot_orders_by_agv_split` verwenden.


def plot_orders_by_agv(
    solution: Solution,
    *,
    agv_ids: Optional[List[str]] = None,
    title: str = "Aufträge je AGV (getrennte Subplots)",
    bar_color: str = "tab:blue",
    show_time_windows: bool = True,
    earliest_color: str = "orange",
    latest_color: str = "red",
    window_linestyle: str = "-",
    window_linewidth: float = 2.5,
    show_routepoint_brackets: bool = True,
) -> None:
    """Erzeugt getrennte Auftrags-Gantt-Charts je AGV in EINER Figure.

    Anforderungen aus der Anfrage:
      - Zwei (bzw. je AGV ein) getrennte Diagramme, aber gemeinsam angezeigt.
      - Y-Achse: OrderAssignments (Order-IDs) des jeweiligen AGV.
      - X-Achse: Zeit (Sekunden). Balken von actual_pickup_time bis actual_delivery_time.

    Parameter:
      - agv_ids: Optional Filter, ansonsten alle AGVs mit mindestens einem Auftrag mit Zeiten.
    """
    oa_map = solution.order_assignments or {}
    if not oa_map:
        print("Keine OrderAssignments vorhanden – Auftrags-Gantt entfällt.")
        return

    # Aggregiere Orders pro AGV: AGV -> List[dict(order_id,start,end,earliest,latest)]
    per_agv: Dict[str, List[dict]] = {}
    for order_id, oa in oa_map.items():
        aid = oa.agv_id
        start = oa.actual_pickup_time
        end = oa.actual_delivery_time
        if aid is None or start is None or end is None:
            continue
        try:
            if pd.isna(start) or pd.isna(end):
                continue
        except Exception:
            pass
        if end < start:
            continue
        # Zeitfenster der Order ermitteln
        order_obj = oa.order
        tw = (order_obj.time_window or (None, None)) if order_obj else (None, None)
        earliest, latest = tw[0], tw[1]
        # numerisch casten, wenn möglich
        try:
            earliest = float(earliest) if earliest is not None and not pd.isna(earliest) else None
        except Exception:
            earliest = None
        try:
            latest = float(latest) if latest is not None and not pd.isna(latest) else None
        except Exception:
            latest = None

        per_agv.setdefault(str(aid), []).append({
            "order_id": str(order_id),
            "start": float(start),
            "end": float(end),
            "earliest": earliest,
            "latest": latest,
        })

    # Filter AGVs (nur solche mit Daten)
    all_agv_ids = [agv for agv, lst in per_agv.items() if lst]
    if not all_agv_ids:
        print("Keine verwertbaren Zeiten für Gantt (Pickup/Delivery fehlen?).")
        return
    if agv_ids is None:
        agv_ids = sorted(all_agv_ids)
    else:
        agv_ids = [str(aid) for aid in agv_ids if aid in per_agv and per_agv[aid]]
        if not agv_ids:
            print("Gewählte agv_ids enthalten keine verwertbaren Daten.")
            return

    # Höhenratios abhängig von Anzahl Orders je AGV
    height_ratios = [max(1, len(per_agv[aid])) for aid in agv_ids]

    # Gemeinsame X-Achse (vergleichbar)
    all_times = []
    for aid in agv_ids:
        for d in per_agv[aid]:
            all_times.append(d["start"])
            all_times.append(d["end"])

    n = len(agv_ids)
    fig, axes = plt.subplots(
        nrows=n,
        ncols=1,
        figsize=(12, 0.6 * sum(height_ratios)),
        sharex=True,
        gridspec_kw={"height_ratios": height_ratios},
    )
    if n == 1:
        axes = [axes]

    for ax, aid in zip(axes, agv_ids):
        entries = per_agv[aid]
        # stabil nach Startzeit sortieren
        entries.sort(key=lambda d: d["start"])
        # y-Positionen je Order (eine Zeile pro Order)
        order_ids = [d["order_id"] for d in entries]
        y_positions = {oid: idx for idx, oid in enumerate(order_ids)}

        # Legend-Flags (nur im ersten Subplot für Fensterlinien beschriften)
        added_earliest_legend = False
        added_latest_legend = False

        for d in entries:
            oid = d["order_id"]
            start = d["start"]
            end = d["end"]
            y = y_positions[oid]
            duration = end - start
            ax.broken_barh([(start, duration)], (y - 0.4, 0.8), facecolors=bar_color, edgecolors="black")
            ax.text(start + duration / 2.0, y, oid, va="center", ha="center", fontsize=8, color="white")

            if show_time_windows:
                # Frühester Start (vertikale Linie über die Zeilenhöhe)
                if d.get("earliest") is not None:
                    ax.vlines(d["earliest"], y - 0.4, y + 0.4,
                              colors=earliest_color, linestyles=window_linestyle, linewidth=window_linewidth, zorder=5,
                              label=("Earliest start" if not added_earliest_legend else None))
                    added_earliest_legend = True
                # Spätestes Ende
                if d.get("latest") is not None:
                    ax.vlines(d["latest"], y - 0.4, y + 0.4,
                              colors=latest_color, linestyles=window_linestyle, linewidth=window_linewidth, zorder=5,
                              label=("Latest end" if not added_latest_legend else None))
                    added_latest_legend = True

        ax.set_yticks(list(y_positions.values()))
        ax.set_yticklabels(order_ids)
        ax.set_ylabel(f"AGV {aid}")
        ax.grid(True, axis="x", linestyle=":", alpha=0.5)

        # RoutePoint-Brackets unterhalb der Balken: zeigt Station/Anchor Aufenthaltssegmente
        if show_routepoint_brackets:
            try:
                rp_list = (solution.agv_routes or {}).get(aid, []) or []
                rp_segments = []
                for rp in rp_list:
                    arr = rp.ArrivalTime
                    dep = rp.DepartureTime
                    if arr is None or dep is None:
                        continue
                    try:
                        import pandas as _pd
                        if _pd.isna(arr) or _pd.isna(dep):
                            continue
                    except Exception:
                        pass
                    if dep <= arr:
                        continue
                    label = rp.Point
                    rp_segments.append((float(arr), float(dep), str(label)))
                if rp_segments:
                    # Platz nach unten schaffen
                    ymin, ymax = ax.get_ylim()
                    if ymin > -1.2:
                        ax.set_ylim(-1.2, ymax)
                    y_bracket = -0.8
                    for arr, dep, label in rp_segments:
                        # horizontale Linie (Bracket) + vertikale Enden
                        ax.plot([arr, dep], [y_bracket, y_bracket], color='gray', linewidth=2, alpha=0.8)
                        ax.plot([arr, arr], [y_bracket, y_bracket + 0.15], color='gray', linewidth=1, alpha=0.8)
                        ax.plot([dep, dep], [y_bracket, y_bracket + 0.15], color='gray', linewidth=1, alpha=0.8)
                        ax.text((arr + dep) / 2.0, y_bracket - 0.1, label, ha='center', va='top', fontsize=7, color='gray')
            except Exception:
                pass

    axes[-1].set_xlabel("Zeit [s]")
    if all_times:
        xmin = min(all_times)
        xmax = max(all_times)
        pad = 0.05 * (xmax - xmin if xmax > xmin else 1.0)
        target_xmax = xmax + 50.0
        axes[-1].set_xlim(xmin - pad, target_xmax)

    # Legende nur einmal anzeigen (unten)
    # Sammle Handles aus dem letzten Subplot
    handles, labels = [], []
    for ax in axes:
        h, l = ax.get_legend_handles_labels()
        for hi, li in zip(h, l):
            if li and li not in labels:
                handles.append(hi)
                labels.append(li)
    if handles:
        axes[-1].legend(handles, labels, loc="upper right")

    fig.suptitle(title)
    plt.tight_layout(rect=[0, 0, 1, 0.97])
    plt.show(block=False)

def tile_matplotlib_windows(columns: int = 2, margin: int = 20) -> None:
    """Arrange all open Matplotlib figure windows in a grid.

    Works best with TkAgg or Qt backends. On unsupported backends,
    it will silently skip positioning.

    - columns: number of columns in the grid
    - margin: pixel margin around each window
    """
    try:
        import matplotlib
        import matplotlib.pyplot as _plt
    except Exception:
        return

    fig_nums = _plt.get_fignums()
    if not fig_nums:
        return

    cols = max(1, int(columns))
    rows = (len(fig_nums) + cols - 1) // cols

    screen_w = 1920
    screen_h = 1080

    try:
        mgr = _plt.figure(fig_nums[0]).canvas.manager
        if hasattr(mgr, 'window') and hasattr(mgr.window, 'winfo_screenwidth'):
            screen_w = int(mgr.window.winfo_screenwidth())
            screen_h = int(mgr.window.winfo_screenheight())
    except Exception:
        pass

    win_w = max(300, (screen_w - margin * (cols + 1)) // cols)
    win_h = max(240, (screen_h - margin * (rows + 1)) // rows)

    for idx, num in enumerate(fig_nums):
        r = idx // cols
        c = idx % cols
        x = margin + c * (win_w + margin)
        y = margin + r * (win_h + margin)

        try:
            fig = _plt.figure(num)
            mgr = fig.canvas.manager
            if hasattr(mgr, 'window') and hasattr(mgr.window, 'wm_geometry'):
                mgr.window.wm_geometry(f"{win_w}x{win_h}+{x}+{y}")
            elif hasattr(mgr, 'window') and hasattr(mgr.window, 'setGeometry'):
                mgr.window.setGeometry(x, y, win_w, win_h)
            else:
                continue
        except Exception:
            continue


def wait_for_all_figures_close(poll_interval: float = 0.2) -> None:
    """Blocks until all Matplotlib figures are closed.

    Uses a small pause loop to keep the GUI event loop responsive and
    prevent figures from closing immediately at script end.
    """
    try:
        import matplotlib.pyplot as _plt
    except Exception:
        return

    try:
        while True:
            if not _plt.get_fignums():
                break
            _plt.pause(max(0.05, float(poll_interval)))
    except Exception:
        pass


def plot_gantt_charts(
    solution: Solution,
    *,
    show_energy: bool = True,
    show_utilization: bool = True,
    show_orders_agv: bool = True,
    show_anchor_agv_slots: bool = True,
    show_anchor_agv_and_uav: bool = True,
    show_anchor_uav_levels: bool = True,
    show_anchor_level_slots_detailed: bool = True,
    tile_columns: int = 2,
    block: bool = True,
    poll_interval: float = 0.2,
    export_folder: Optional[str] = None,
) -> None:
    """Öffnet die gewünschten Gantt/Timeline-Fenster und ordnet sie als Popups.

    - show_energy: Energie-Timelines anzeigen
    - show_orders_agv: Auftrags-Gantt je AGV (getrennt pro AGV)
    - show_anchor_agv_slots: Anchor-Belegung durch AGVs (AGV-Occupancy je Anchor)
    - show_anchor_uav_levels: Anchor (UAV-Level-Reihen + AGV-Slots darunter)
    - show_anchor_level_slots: UAV-Level & AGV-Slots
    - show_anchor_level_slots_detailed: UAV-Level & AGV-Slots detailliert
    - tile_columns: Anzahl Spalten für Fensteranordnung
    - export_folder: Wenn angegeben, wird jeder aktivierte Plot als PNG in diesem Ordner gespeichert.

    Hinweis: Alle Plots verwenden `plt.show(block=False)`. Danach werden
    die Fenster mit `tile_matplotlib_windows` angeordnet.
    """
    try:
        import matplotlib.pyplot as _plt
    except Exception:
        _plt = None
    import os as _os

    def _save(filename: str) -> None:
        """Speichert das aktuelle Matplotlib-Figure in export_folder, wenn gesetzt."""
        if export_folder is None or _plt is None:
            return
        try:
            path = _os.path.join(export_folder, filename)
            fig = _plt.gcf()
            fig.savefig(path, dpi=150, bbox_inches="tight", format="png")
            fig.canvas.flush_events()
        except Exception as exc:
            print(f"Warnung: Plot konnte nicht gespeichert werden ({filename}): {exc}")

    if show_energy:
        try:
            plot_energy_timelines(solution)
            _save("energie_timelines.png")
        except Exception:
            pass

    if show_utilization:
        try:
            plot_subsystem_utilization_bar(solution, title="Subsystem-Auslastung der Bestlösung (%)")
            _save("subsystem_auslastung.png")
        except Exception:
            pass

    if show_orders_agv:
        try:
            plot_orders_by_agv(solution, title="Aufträge je AGV")
            _save("auftraege_je_agv.png")
        except Exception:
            pass

    if show_anchor_agv_slots:
        try:
            plot_anchor_agv_occupancy(solution, title="Anchor: AGV-Belegung")
            _save("anchor_agv_belegung.png")
        except Exception:
            pass

    if show_anchor_uav_levels:
        try:
            plot_anchor_uav_sequences(solution, title="Anchor: UAV-Sequenzen")
            _save("anchor_uav_sequenzen.png")
        except Exception:
            pass

    if show_anchor_agv_and_uav:
        try:
            plot_anchor_uav_levels_and_agv_slots(solution, title="Anchor: UAV-Level & AGV-Slots")
            _save("anchor_uav_level_agv_slots.png")
        except Exception:
            pass

    if show_anchor_level_slots_detailed:
        try:
            plot_anchor_uav_levels_and_agv_slots_detailed(solution, title="Anchor: UAV-Level & AGV-Slots detailliert")
            _save("anchor_uav_level_agv_slots_detailliert.png")
        except Exception:
            pass

    # Arrange all figure windows
    try:
        tile_matplotlib_windows(columns=tile_columns)
    except Exception:
        pass

    # Final display: prefer a single blocking show to avoid flicker
    if _plt is not None:
        try:
            if block:
                _plt.show()  # blocks until all windows are closed
            else:
                _plt.show(block=False)
        except Exception:
            pass


def plot_anchor_agv_occupancy(
    solution: Solution,
    *,
    anchor_ids: Optional[List[str]] = None,
    title: str = "Anchor: AGV-Belegung je Anchor",
    bar_color: str = "tab:blue",
    include_empty: bool = False,
) -> None:
    """Erzeugt je Anchor ein Gantt der AGV-Belegungen (blau):
    zeigt Zeitbalken, wenn ein AGV den Anchor belegt.

    Quelle: `solution.agv_routes`. Für jeden RoutePoint mit `is_anchor=True` werden (ArrivalTime, DepartureTime)
    als Belegungsintervall des jeweiligen Anchors genutzt.

    - anchor_ids: optional Filter; ansonsten alle im Routing vorkommenden Anchors
    - include_empty: auch Anchors ohne belegte Intervalle anzeigen
    """
    routes = solution.agv_routes or {}
    if not routes:
        print("Keine AGV-Routen vorhanden – AGV-Anchor-Belegung entfällt.")
        return

    # Sammle Belegungen je Anchor
    per_anchor: Dict[str, List[Tuple[float, float, str]]] = {}
    for agv_id, route in routes.items():
        for rp in route or []:
            if not rp.is_anchor:
                continue
            point = str(rp.Point)
            arr = rp.ArrivalTime
            dep = rp.DepartureTime
            if arr is None or dep is None:
                continue
            try:
                import pandas as _pd
                if _pd.isna(arr) or _pd.isna(dep):
                    continue
            except Exception:
                pass
            if dep <= arr:
                continue
            per_anchor.setdefault(point, []).append((float(arr), float(dep), str(agv_id)))

    all_anchor_ids = sorted(per_anchor.keys())
    if anchor_ids is None:
        anchor_ids = all_anchor_ids
    else:
        anchor_ids = [aid for aid in anchor_ids if aid in per_anchor]

    if not anchor_ids:
        print("Keine Anchor-Belegungen gefunden (AGV).")
        return

    # Höhe pro Anchor basierend auf Anzahl Intervalle
    height_ratios = [max(1, len(per_anchor.get(aid, []))) for aid in anchor_ids]

    # X-Range bestimmen
    all_times: List[float] = []
    for aid in anchor_ids:
        for start, end, _ in per_anchor.get(aid, []):
            all_times.append(start)
            all_times.append(end)

    n = len(anchor_ids)
    fig, axes = plt.subplots(
        nrows=n,
        ncols=1,
        figsize=(12, 0.6 * sum(height_ratios)),
        sharex=True,
        gridspec_kw={"height_ratios": height_ratios},
    )
    if n == 1:
        axes = [axes]

    for ax, aid in zip(axes, anchor_ids):
        intervals = per_anchor.get(aid, [])
        # Sortierung nach Startzeit
        intervals.sort(key=lambda t: t[0])
        # y-Positionen je Intervallzeile
        y_positions = {idx: idx for idx in range(len(intervals))}
        for idx, (start, end, agv_id) in enumerate(intervals):
            y = y_positions[idx]
            duration = end - start
            ax.broken_barh([(start, duration)], (y - 0.4, 0.8), facecolors=bar_color, edgecolors="black")
            ax.text(start + duration / 2.0, y, str(agv_id), va="center", ha="center", fontsize=8, color="white")

        ax.set_yticks(list(y_positions.values()))
        ax.set_yticklabels([f"#{i+1}" for i in range(len(intervals))])
        ax.set_ylabel(f"Anchor {aid}")
        ax.grid(True, axis="x", linestyle=":", alpha=0.5)

    axes[-1].set_xlabel("Zeit [s]")
    if all_times:
        xmin = min(all_times)
        xmax = max(all_times)
        pad = 0.05 * (xmax - xmin if xmax > xmin else 1.0)
        axes[-1].set_xlim(xmin - pad, xmax + 50.0)

    fig.suptitle(title)
    plt.tight_layout(rect=[0, 0, 1, 0.97])
    plt.show(block=False)


def plot_anchor_uav_sequences(
    solution: Solution,
    *,
    anchor_ids: Optional[List[str]] = None,
    title: str = "Anchor: UAV-Sequenzen je Anchor",
    bar_color: str = "tab:green",
    include_empty: bool = False,
    label_with_uav: bool = False,
):
    """Erzeugt je Anchor ein Gantt der UAV-Sequenzen (orange): Zeitbalken
    von StartTime bis EndTime an diesem Anchor.

    Zu jedem Belegungsbalken wird die genutzte Ebene (assigned_fly_level) als
    Textbeschriftung auf dem Balken dargestellt.

    Quelle: `solution.uav_sequences` (StartTime, EndTime, anchor, assigned_fly_level).

    - anchor_ids: optional, ansonsten alle Anchors aus den UAV-Sequenzen
    - include_empty: (derzeit ohne zusätzliche Quellen) nur relevant, wenn man später leere Anchors ergänzen möchte
    - label_with_uav: optional zusätzlich die UAV-ID mit anzeigen
    """

    sequences: Dict[str, UAV_Sequence] = solution.uav_sequences or {}
    if not sequences:
        print("Keine UAV-Sequenzen vorhanden – UAV-Anchor-Sequenzen entfällt.")
        return

    # Sammle Belegungen je Anchor aus UAV-Sequenzen
    per_anchor: Dict[str, List[Tuple[float, float, str, Optional[str]]]] = {}
    for _, seq in sequences.items():
        anchor = seq.anchor
        if not anchor:
            continue
        s = seq.StartTime
        e = seq.EndTime
        if s is None or e is None:
            continue
        try:
            import pandas as _pd
            if _pd.isna(s) or _pd.isna(e):
                continue
        except Exception:
            pass
        try:
            s = float(s)
            e = float(e)
        except Exception:
            continue
        if e <= s:
            continue

        uav_id = seq.UAV_id
        level = seq.assigned_fly_level

        per_anchor.setdefault(str(anchor), []).append((s, e, str(uav_id) if uav_id is not None else "", level))

    all_anchor_ids = sorted(per_anchor.keys())
    if anchor_ids is None:
        anchor_ids = all_anchor_ids
    else:
        anchor_ids = [aid for aid in anchor_ids if aid in per_anchor]

    if not anchor_ids and not include_empty:
        print("Keine UAV-Anchor-Sequenzen gefunden.")
        return

    # Höhe pro Anchor basierend auf Anzahl Intervalle
    height_ratios = [max(1, len(per_anchor.get(aid, []))) for aid in anchor_ids]

    # X-Range bestimmen
    all_times: List[float] = []
    for aid in anchor_ids:
        for start, end, _, _ in per_anchor.get(aid, []):
            all_times.append(start)
            all_times.append(end)

    n = max(1, len(anchor_ids))
    fig, axes = plt.subplots(
        nrows=n,
        ncols=1,
        figsize=(12, 0.6 * max(1, sum(height_ratios))),
        sharex=True,
        gridspec_kw={"height_ratios": height_ratios if anchor_ids else [1]},
    )
    if n == 1:
        axes = [axes]

    # Falls keine Anker mit Belegung gefiltert wurden, ggf. leeres Diagramm erzeugen
    if not anchor_ids:
        ax = axes[0]
        ax.set_ylabel("Anchor")
        ax.set_xlabel("Zeit [s]")
        ax.set_title(title)
        ax.text(0.5, 0.5, "Keine Belegungen", transform=ax.transAxes, ha="center", va="center")
        plt.tight_layout(rect=[0, 0, 1, 0.97])
        plt.show()
        return

    for ax, aid in zip(axes, anchor_ids):
        intervals = per_anchor.get(aid, [])
        # Sortierung nach Startzeit
        intervals.sort(key=lambda t: t[0])
        # y-Positionen je Intervallzeile
        y_positions = {idx: idx for idx in range(len(intervals))}
        for idx, (start, end, uav_id, level) in enumerate(intervals):
            y = y_positions[idx]
            duration = end - start
            ax.broken_barh([(start, duration)], (y - 0.4, 0.8), facecolors=bar_color, edgecolors="black")
            # Beschriftung: Ebene (und optional UAV-ID)
            label_parts = []
            if level is not None and level != "":
                label_parts.append(f"Lvl {level}")
            else:
                label_parts.append("Lvl ?")
            if label_with_uav and uav_id:
                label_parts.append(str(uav_id))
            lbl = " | ".join(label_parts)
            # Label links vor den Balken in Schwarz platzieren, ohne die x-Achse zu erweitern
            ax.annotate(
                lbl,
                xy=(start, y),
                xytext=(-6, 0),
                textcoords="offset points",
                va="center",
                ha="right",
                fontsize=8,
                color="black",
            )

        ax.set_yticks(list(y_positions.values()))
        ax.set_yticklabels([f"#{i+1}" for i in range(len(intervals))])
        ax.set_ylabel(f"Anchor {aid}")
        ax.grid(True, axis="x", linestyle=":", alpha=0.5)

    axes[-1].set_xlabel("Zeit [s]")
    if all_times:
        xmin = min(all_times)
        xmax = max(all_times)
        pad = 0.05 * (xmax - xmin if xmax > xmin else 1.0)
        axes[-1].set_xlim(xmin - pad, xmax + 50.0)

    fig.suptitle(title)
    plt.tight_layout(rect=[0, 0, 1, 0.97])
    plt.show(block=False)


def plot_anchor_uav_levels_and_agv_slots_detailed(
    solution: Solution,
    *,
    anchor_ids: Optional[List[str]] = None,
    title: str = "Anchor: UAV-Level oben + AGV unten",
    agv_color: str = "tab:blue",
    uav_color: str = "tab:orange",
    label_with_uav: bool = False,
) -> None:
    """Wie das UAV-Anchor-Gantt (Level-Reihen je Anchor) – zusätzlich werden
    AGV-Belegungen als eigene, blaue Balken-Reihen unter den UAV-Reihen dargestellt.

    - UAV (orange): einzelne Sequenzen als Zeilen, mit UAV-ID im Balken (weiß) und
      Level-Beschriftung links außen (schwarz)
    - AGV (blau): je Belegungsintervall ein Balken mit AGV-ID im Balken (weiß)
    """
    routes = solution.agv_routes or {}
    sequences: Dict[str, UAV_Sequence] = solution.uav_sequences or {}

    if not routes and not sequences:
        print("Keine Routen oder UAV-Sequenzen vorhanden – Combined Anchor-Gantt entfällt.")
        return

    # AGV: je Anchor sammeln
    agv_per_anchor: Dict[str, List[Tuple[float, float, str]]] = {}
    for agv_id, route in routes.items():
        for rp in route or []:
            if not rp.is_anchor:
                continue
            point = str(rp.Point)
            arr = rp.ArrivalTime
            dep = rp.DepartureTime
            if arr is None or dep is None:
                continue
            try:
                import pandas as _pd
                if _pd.isna(arr) or _pd.isna(dep):
                    continue
            except Exception:
                pass
            if dep <= arr:
                continue
            agv_per_anchor.setdefault(point, []).append((float(arr), float(dep), str(agv_id)))

    # UAV: je Anchor sammeln (inkl. Level & UAV-ID)
    uav_per_anchor: Dict[str, List[Tuple[float, float, Optional[str], Optional[str]]]] = {}
    for _, seq in sequences.items():
        anchor = seq.anchor
        if not anchor:
            continue
        s = seq.StartTime
        e = seq.EndTime
        if s is None or e is None:
            continue
        try:
            import pandas as _pd
            if _pd.isna(s) or _pd.isna(e):
                continue
        except Exception:
            pass
        try:
            s = float(s)
            e = float(e)
        except Exception:
            continue
        if e <= s:
            continue
        level = seq.assigned_fly_level
        uav_id = seq.UAV_id
        uav_per_anchor.setdefault(str(anchor), []).append((s, e, level, str(uav_id) if uav_id is not None else None))

    all_anchor_ids = sorted(set(list(agv_per_anchor.keys()) + list(uav_per_anchor.keys())))
    if anchor_ids is None:
        anchor_ids = all_anchor_ids
    else:
        anchor_ids = [aid for aid in anchor_ids if aid in all_anchor_ids]

    if not anchor_ids:
        print("Keine Anchor-Belegungen gefunden (AGV/UAV).")
        return

    # X-Range
    all_times: List[float] = []
    for aid in anchor_ids:
        for start, end, _ in agv_per_anchor.get(aid, []):
            all_times.extend([start, end])
        for start, end, _, _ in uav_per_anchor.get(aid, []):
            all_times.extend([start, end])

    # Höhe je Anchor entsprechend der Anzahl UAV- und AGV-Reihen (mind. 1 Zeile)
    height_ratios = [max(1, len(uav_per_anchor.get(aid, [])) + len(agv_per_anchor.get(aid, []))) for aid in anchor_ids]
    n = len(anchor_ids)
    fig, axes = plt.subplots(
        nrows=n,
        ncols=1,
        figsize=(12, 0.6 * max(1, sum(height_ratios))),
        sharex=True,
        gridspec_kw={"height_ratios": height_ratios},
    )
    if n == 1:
        axes = [axes]

    for ax, aid in zip(axes, anchor_ids):
        agv_ints = sorted(agv_per_anchor.get(aid, []), key=lambda t: t[0])
        uav_ints = sorted(uav_per_anchor.get(aid, []), key=lambda t: t[0])

        # Zeilen: erst UAV-Zeilen, dann AGV-Zeilen
        uav_rows = max(1, len(uav_ints))
        agv_rows = len(agv_ints)
        total_rows = max(1, uav_rows + agv_rows)

        # UAV-Balken (oberer Block)
        y_positions_uav = {idx: idx for idx in range(uav_rows)}
        for idx, (start, end, level, uav_id) in enumerate(uav_ints):
            y = y_positions_uav[idx]
            duration = end - start
            ax.broken_barh([(start, duration)], (y - 0.4, 0.8), facecolors=uav_color, edgecolors="black", zorder=1)
            # Level-Label links außen
            level_lbl = f"Lvl {level}" if (level is not None and level != "") else "Lvl ?"
            ax.annotate(level_lbl, xy=(start, y), xytext=(-6, 0), textcoords="offset points",
                        va="center", ha="right", fontsize=8, color="black", zorder=2)
            # UAV-ID im Balken
            if uav_id:
                ax.text(start + duration / 2.0, y, str(uav_id), va="center", ha="center",
                        fontsize=8, color="white", zorder=2)

        # AGV-Balken (unterer Block)
        y_offset = uav_rows
        y_positions_agv = {idx: y_offset + idx for idx in range(agv_rows)}
        for idx, (start, end, agv_id) in enumerate(agv_ints):
            y = y_positions_agv[idx]
            duration = end - start
            ax.broken_barh([(start, duration)], (y - 0.4, 0.8), facecolors=agv_color, edgecolors="black", zorder=1)
            # optional ID mittig
            if agv_id:
                ax.text(start + duration / 2.0, y, str(agv_id), va="center", ha="center", fontsize=8, color="white", zorder=2)

        # Y-Achse ohne Zeilenlabels (IDs stehen im Balken; Level steht links außen)
        ax.set_yticks([])
        ax.set_ylabel(f"Anchor {aid}")
        ax.grid(True, axis="x", linestyle=":", alpha=0.5)

    axes[-1].set_xlabel("Zeit [s]")
    if all_times:
        xmin = min(all_times)
        xmax = max(all_times)
        pad = 0.05 * (xmax - xmin if xmax > xmin else 1.0)
        axes[-1].set_xlim(xmin - pad, xmax + 50.0)

    # Legende: UAV (orange), AGV (blau)
    from matplotlib.patches import Patch
    handles = [
        Patch(facecolor=agv_color, edgecolor="black", label="AGV"),
        Patch(facecolor=uav_color, edgecolor="black", label="UAV"),
    ]
    axes[0].legend(handles=handles, loc="upper right")

    fig.suptitle(title)
    plt.tight_layout(rect=[0, 0, 1, 0.97])
    plt.show(block=False)


def plot_anchor_uav_levels_and_agv_slots(
    solution: Solution,
    *,
    anchor_ids: Optional[List[str]] = None,
    title: str = "Anchor: UAV-Level + AGV-Slots",
    agv_color: str = "tab:blue",
    uav_color: str = "tab:orange",
) -> None:
    """Zeigt je Anchor feste Y-Reihen: zuerst UAV-Levels, darunter AGV-Slots.
    Trägt die Zeitbelegung als Balken ein: UAV (orange) auf Level-Reihen, AGV (blau) auf Slot-Reihen.

    Quelle der Anzahlen:
    - Wenn im `Solution.anchor_points[anchor_id]` definiert, werden `max_fly_levels` und `agv_slots` verwendet.
    - Andernfalls: Levels und Slots werden aus den Daten abgeleitet (genutzte Levels bzw. max. Parallelität der AGV-Aufenthalte).
    """
    routes = solution.agv_routes or {}
    sequences: Dict[str, UAV_Sequence] = solution.uav_sequences or {}
    anchor_defs = solution.anchor_points or {}

    if not routes and not sequences:
        print("Keine Daten für AGV/UAV Belegung – Diagramm entfällt.")
        return

    # AGV-Intervalle je Anchor sammeln (inkl. assigned_agv_slot)
    agv_per_anchor: Dict[str, List[Tuple[float, float, str, Optional[int]]]] = {}
    for agv_id, route in routes.items():
        for rp in route or []:
            if not rp.is_anchor:
                continue
            point = str(rp.Point)
            arr = rp.ArrivalTime
            dep = rp.DepartureTime
            assigned_slot = rp.assigned_agv_slot
            if arr is None or dep is None:
                continue
            try:
                import pandas as _pd
                if _pd.isna(arr) or _pd.isna(dep):
                    continue
            except Exception:
                pass
            if dep <= arr:
                continue
            agv_per_anchor.setdefault(point, []).append((float(arr), float(dep), str(agv_id), assigned_slot))

    # UAV-Intervalle je Anchor sammeln (inkl. Level & UAV-ID)
    uav_per_anchor: Dict[str, List[Tuple[float, float, Optional[str], Optional[str]]]] = {}
    for _, seq in sequences.items():
        anchor = seq.anchor
        if not anchor:
            continue
        s = seq.StartTime
        e = seq.EndTime
        if s is None or e is None:
            continue
        try:
            import pandas as _pd
            if _pd.isna(s) or _pd.isna(e):
                continue
        except Exception:
            pass
        try:
            s = float(s)
            e = float(e)
        except Exception:
            continue
        if e <= s:
            continue
        level = seq.assigned_fly_level
        uav_id = seq.UAV_id
        uav_per_anchor.setdefault(str(anchor), []).append((s, e, None if level is None else str(level), str(uav_id) if uav_id is not None else None))

    all_anchor_ids = sorted(set(list(agv_per_anchor.keys()) + list(uav_per_anchor.keys())))
    if anchor_ids is None:
        anchor_ids = all_anchor_ids
    else:
        anchor_ids = [aid for aid in anchor_ids if aid in all_anchor_ids]

    if not anchor_ids:
        print("Keine Anchor-Belegungen gefunden (AGV/UAV).")
        return

    # X-Range sammeln
    all_times: List[float] = []
    for aid in anchor_ids:
        for s, e, _, _ in agv_per_anchor.get(aid, []):
            all_times.extend([s, e])
        for s, e, _, _ in uav_per_anchor.get(aid, []):
            all_times.extend([s, e])

    # Höhe pro Anchor: Anzahl UAV-Level + Anzahl AGV-Slots (mind. 1)
    height_ratios = []
    layout_info = []  # store (levels_labels, agv_assigned, slots_defined, slots_required, has_defined_levels) per anchor
    for aid in anchor_ids:
        # Anchor-Definitionen lesen
        ap = anchor_defs.get(aid)
        defined_levels = int(ap.max_fly_levels or 0) if ap else 0
        defined_slots = int(ap.agv_slots or 0) if ap else 0

        # Levels aus Daten ableiten (Bezeichner 1:1 übernehmen), sonst ggf. auf definierte Anzahl zurückfallen
        observed_levels = [lvl for _, _, lvl, _ in uav_per_anchor.get(aid, []) if lvl is not None]
        # Eindeutig und sortiert: numerisch, sonst lexikographisch
        uniq = sorted(set(observed_levels), key=lambda v: (0, int(float(v))) if str(v).replace('.', '', 1).isdigit() else (1, str(v)))
        if uniq:
            levels_labels = [str(v) for v in uniq]
            has_defined_levels = False  # wir verwenden explizite Bezeichner
        else:
            # Kein UAV-Level beobachtet: falls definiert, 1..N anzeigen, sonst 1
            if defined_levels > 0:
                levels_labels = [str(i) for i in range(1, defined_levels + 1)]
                has_defined_levels = True
            else:
                levels_labels = ["1"]
                has_defined_levels = False

        # AGV data already contains assigned slots from solution
        agv_data = agv_per_anchor.get(aid, [])
        # slots_required: max slot index + 1 from assigned_agv_slot
        assigned_slot_indices = [slot for _, _, _, slot in agv_data if slot is not None]
        slots_required = (max(assigned_slot_indices) + 1) if assigned_slot_indices else 0
        slots_defined = defined_slots if defined_slots > 0 else slots_required

        layout_info.append((levels_labels, agv_data, slots_defined, slots_required, has_defined_levels))
        total_slots = max(slots_defined, slots_required)
        rows = max(1, len(levels_labels) + total_slots)
        height_ratios.append(rows)

    n = len(anchor_ids)
    fig, axes = plt.subplots(
        nrows=n,
        ncols=1,
        figsize=(12, 0.6 * max(1, sum(height_ratios))),
        sharex=True,
        gridspec_kw={"height_ratios": height_ratios},
    )
    if n == 1:
        axes = [axes]

    for ax, aid, (levels, agv_assigned, slots_defined, slots_required, has_defined_levels) in zip(axes, anchor_ids, layout_info):
        # Y-Index: zuerst Levels (Level 1..N), dann AGV Slots (1..M)
        y_positions: Dict[str, int] = {}
        row = 0
        # UAV Levels (Zeilenlabels = reine Level-IDs, ohne Präfix)
        for lvl in levels or ["1"]:
            label = str(lvl)
            y_positions[label] = row
            row += 1
        # AGV Slots
        total_slots = max(slots_defined, slots_required)
        for si in range(total_slots):
            label = f"AGV Slot {si+1}"
            y_positions[label] = row
            row += 1

        # Plot AGV in Slots (using assigned_agv_slot from solution)
        for (s, e, agv_id, assigned_slot) in agv_assigned:
            if assigned_slot is None:
                continue  # Skip if no slot assigned
            si = assigned_slot  # Use the slot from solution directly
            y = y_positions.get(f"AGV Slot {si+1}", None)
            if y is None:
                # Falls mehr parallele Belegungen als definierte Slots: dynamisch zusätzliche Zeile (robustheitsmodus)
                label_dyn = f"AGV Slot {si+1}"
                y = row
                y_positions[label_dyn] = y
                row += 1
            dur = e - s
            ax.broken_barh([(s, dur)], (y - 0.4, 0.8), facecolors=agv_color, edgecolors="black")
            if agv_id:
                ax.text(s + dur / 2.0, y, str(agv_id), va="center", ha="center", fontsize=8, color="white")

        # Plot UAV in Level-Reihen
        for (s, e, lvl, uav_id) in sorted(uav_per_anchor.get(aid, []), key=lambda t: (t[2] or "", t[0])):
            # Direkte Zuordnung per Bezeichner (wie geliefert)
            target_label = None
            if levels:
                direct = None if lvl is None else str(lvl).strip()
                if direct and direct in y_positions:
                    target_label = direct
                else:
                    # Fallback: erste Level-Reihe
                    target_label = str(levels[0])
            y = y_positions.get(target_label, None) if target_label is not None else None
            if y is None:
                continue
            dur = e - s
            ax.broken_barh([(s, dur)], (y - 0.4, 0.8), facecolors=uav_color, edgecolors="black")
            # Nur UAV-ID im Balken; Level-Text entfällt
            if uav_id:
                ax.text(s + dur / 2.0, y, str(uav_id), va="center", ha="center", fontsize=8, color="white")

        # Y-Ticks beschriften
        ax.set_yticks(list(y_positions.values()))
        ax.set_yticklabels(list(y_positions.keys()))
        ax.set_ylabel(f"Anchor {aid}")
        ax.grid(True, axis="x", linestyle=":", alpha=0.5)

    axes[-1].set_xlabel("Zeit [s]")
    if all_times:
        xmin = min(all_times)
        xmax = max(all_times)
        pad = 0.05 * (xmax - xmin if xmax > xmin else 1.0)
        axes[-1].set_xlim(xmin - pad, xmax + 50.0)

    # Legende
    from matplotlib.patches import Patch
    handles = [
        Patch(facecolor=agv_color, edgecolor="black", label="AGV (Slots)"),
        Patch(facecolor=uav_color, edgecolor="black", label="UAV (Level)")
    ]
    axes[0].legend(handles=handles, loc="upper right")

    fig.suptitle(title)
    plt.tight_layout(rect=[0, 0, 1, 0.97])
    plt.show(block=False)



