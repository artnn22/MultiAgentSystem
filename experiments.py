"""Reproducible headless comparisons on the same model as the GUI."""

import argparse
import csv
from itertools import pairwise
from pathlib import Path
from statistics import mean

from model import MODES, QUEUE_MODES, SWAP_MESSAGES, Scenario, Simulation

BASE = Path(__file__).parent
LAB3_SCENARIOS = {
    "lab3-accept": "ЛР3 · Согласие",
    "lab3-refuse": "ЛР3 · Отказ",
    "lab3-unneeded": "ЛР3 · Без обмена",
}
SCENARIOS = {
    "regular": ("Обычный поток", BASE / "scenarios" / "regular.json"),
    "heavy": ("Тяжёлые заказы", BASE / "scenarios" / "heavy.json"),
    "peak": ("Пиковый спрос", BASE / "scenarios" / "peak.json"),
    "control": ("Контрольный", BASE / "scenario.json"),
    "intervals": ("Интервалы", BASE / "scenarios" / "intervals.json"),
    "burst": ("Всплеск", BASE / "scenarios" / "burst.json"),
    **{key: (name, BASE / "scenarios" / f"{key}.json")
       for key, name in LAB3_SCENARIOS.items()},
}


def run(sim):
    while not sim.finished:
        sim.step()
    return sim


def metrics(sim):
    arrived = [order for order in sim.scenario.orders if order.arrival <= sim.tick]
    done = sim.dispatcher.delivered
    latencies = [done[order.id] - order.arrival for order in arrived if order.id in done]
    restaurant_waits = {restaurant_id: [] for restaurant_id in sim.pickups}
    for booking in sim.bookings:
        restaurant_waits[booking.restaurant_id].append(booking.start - booking.request.tick)
    waits = [wait for times in restaurant_waits.values() for wait in times]
    on_time = sum(order.id in done and done[order.id] <= order.deadline for order in arrived)
    traveled = sum(c.traveled for c in sim.couriers.values())
    reposition = sum(c.reposition_distance for c in sim.couriers.values())
    return {
        "arrived": len(arrived),
        "delivered": len(done),
        "on_time": on_time,
        "on_time_fraction": round(on_time / len(arrived), 4) if arrived else None,
        "unfinished": len(arrived) - len(done),
        "distance": traveled,
        "order_distance": traveled - reposition,
        "reposition_distance": reposition,
        "mean_latency": round(mean(latencies), 2) if latencies else None,
        "mean_load_wait": round(mean(waits), 2) if waits else None,
        "messages": sum(message.kind != "ARRIVAL" for message in sim.messages),
        "end_tick": sim.tick,
        "payout": sum(courier.earnings for courier in sim.couriers.values()),
        "wait_by_restaurant": "/".join(
            f"{rid}:{mean(times):.2f}" if times else f"{rid}:—"
            for rid, times in restaurant_waits.items()
        ),
        "earnings_by_courier": "/".join(str(c.earnings) for c in sim.couriers.values()),
        "deliveries_by_courier": "/".join(str(c.delivered_count) for c in sim.couriers.values()),
    }


def compare(scenario_keys=("regular", "heavy", "peak")):
    for key in scenario_keys:
        _, path = SCENARIOS[key]
        scenario = Scenario.load(path)
        for mode in MODES:
            sim = run(Simulation(scenario, mode=mode))
            yield {"scenario": key, "mode": mode, **metrics(sim)}


def compare_queues():
    rows = []
    traces = []
    for key in LAB3_SCENARIOS:
        name, path = SCENARIOS[key]
        scenario = Scenario.load(path)
        for policy in QUEUE_MODES:
            sim = run(Simulation(scenario, queue_mode=policy))
            summary = metrics(sim)
            waits = {b.request.courier_id: b.start - b.request.tick for b in sim.bookings}
            delays = {o.id: max(0, sim.dispatcher.delivered[o.id] - o.deadline)
                      for o in scenario.orders if o.id in sim.dispatcher.delivered}
            swaps = [m for m in sim.messages if m.kind in SWAP_MESSAGES]
            overlaps = 0
            for rid in sim.pickups:
                bookings = [b for b in sim.bookings if b.restaurant_id == rid]
                overlaps += sum(first.end > second.start for first, second in pairwise(bookings))
            rows.append({
                "scenario": key, "queue_mode": policy,
                "arrived": summary["arrived"], "delivered": summary["delivered"],
                "on_time": summary["on_time"], "on_time_fraction": summary["on_time_fraction"],
                "total_tardiness": sum(delays.values()),
                "wait_by_courier": "/".join(str(waits.get(cid, "—")) for cid in sim.couriers),
                "max_wait": max(waits.values(), default=0),
                "delivery_ticks": "/".join(str(sim.dispatcher.delivered.get(o.id, "—"))
                                          for o in scenario.orders),
                "swap_messages": len(swaps),
                "swaps": sum(m.kind == "SWAP_CONFIRM" for m in swaps),
                "overlaps": overlaps,
            })
            traces.append(f"{name} · {QUEUE_MODES[policy]}")
            for m in sim.messages:
                if m.kind in SWAP_MESSAGES or m.kind in {
                    "ASSIGN", "LOAD_REQUEST", "LOAD_GRANTED", "LOAD_DONE", "DELIVERED"
                }:
                    traces.append(f"t={m.tick:2}  {m.kind:<13} №{m.order_id} | "
                                  f"{m.sender} → {m.receiver}. {m.reason}")
            traces.append("")
    return rows, "\n".join(traces)


def main():
    parser = argparse.ArgumentParser(description="Сравнение двух механизмов")
    parser.add_argument("--csv", type=Path)
    parser.add_argument("--lab3", action="store_true", help="сравнить FIFO и переговоры")
    parser.add_argument("--trace-log", type=Path, help="путь к журналу прогонов ЛР3")
    args = parser.parse_args()
    if args.trace_log and not args.lab3:
        parser.error("--trace-log требует --lab3")
    if args.lab3:
        rows, trace = compare_queues()
        trace_path = args.trace_log or BASE / "trace-lab3.txt"
        trace_path.write_text(trace, encoding="utf-8")
        csv_path = args.csv or BASE / "results-lab3.csv"
    else:
        rows = list(compare())
        csv_path = args.csv or BASE / "results.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=tuple(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(csv_path)
    if args.lab3:
        print(trace_path)


if __name__ == "__main__":
    main()
