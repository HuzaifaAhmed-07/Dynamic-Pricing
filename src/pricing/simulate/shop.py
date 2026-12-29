"""Shop operations: stock limits, late deliveries, bills, online orders and returns."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from pricing.simulate.rng import stream
from pricing.simulate.world import World, outcome_rates

MAX_TRIES = 500


@dataclass(frozen=True)
class Shop:
    """What really happened in the shop."""

    ledger: pd.DataFrame  # one row per bill line, counter returns are negative
    stock: pd.DataFrame  # one row per day and product
    purchases: pd.DataFrame


def split_into_lines(units: int, same_line: float, rng: np.random.Generator) -> list[int]:
    """Split a day's units of one product over separate buyers."""
    lines: list[int] = []
    for _ in range(units):
        if lines and rng.random() < same_line:
            lines[-1] += 1
        else:
            lines.append(1)
    return lines


def pick_days(limits: list[int], rng: np.random.Generator) -> int:
    return int(rng.integers(limits[0], limits[1] + 1))


def next_open(day: int, closed: np.ndarray) -> int:
    while day < len(closed) and closed[day]:
        day += 1
    return day


def spells(flags: np.ndarray) -> int:
    """Number of separate runs of True."""
    return int(flags[0]) + int((flags[1:] & ~flags[:-1]).sum())


def simulate_product(
    counter: np.ndarray, online: np.ndarray, usual: np.ndarray, closed: np.ndarray,
    rates: dict[str, np.ndarray], config: dict, rng: np.random.Generator,
) -> tuple[list[tuple], np.ndarray, list[tuple[int, int, int]]]:  # fmt: skip
    """Run one product through two years.

    Returns its lines, a stock table (opening, in, out, closing, short) and its purchases.
    """
    rules, stock_rules = config["shop"], config["shop"]["stock"]
    outcomes = config["order_outcome_rates"]
    total_days = len(counter)
    arriving = np.zeros(total_days + 60, dtype=int)
    table = np.zeros((total_days, 5), dtype=int)
    wanted = pick_days(stock_rules["stockouts_per_sku"], rng)
    late_from = sorted(rng.choice(np.arange(20, total_days - 60), wanted, replace=False).tolist())
    lines, purchases = [], []

    def order_size(day: int) -> int:
        return max(stock_rules["minimum_order"], round(usual[day] * stock_rules["cover_days"]))

    on_hand = order_size(0) + stock_rules["minimum_order"]
    open_order: tuple[int, int] | None = None  # (day ordered, quantity) while undelivered
    due: int | None = None
    for day in range(total_days):
        opening = on_hand
        came_in = arriving[day]
        if open_order and due is not None and day >= due and not closed[day]:
            came_in += open_order[1]
            purchases.append((open_order[0], day, open_order[1]))
            open_order = due = None
        available = opening + came_in
        asked = counter[day] + online[day]
        sold = min(available, asked)
        # When stock is short, chance decides which buyers were first.
        at_counter = int(rng.hypergeometric(counter[day], online[day], sold)) if sold else 0
        for quantity in split_into_lines(at_counter, rules["same_line_chance"], rng):
            back = None
            if rng.random() < outcomes["counter"]["returned"]:
                back = next_open(day + pick_days(rules["return_after_days"], rng), closed)
                if back < total_days:
                    arriving[back] += quantity
                else:
                    back = None
            lines.append((day, "counter", quantity, "returned" if back else "completed", back))
        for quantity in split_into_lines(sold - at_counter, rules["same_line_chance"], rng):
            chance, limit = rng.random(), rates["cancelled"][day]
            if chance < limit:
                outcome, wait = "cancelled", rules["cancel_after_days"]
            elif chance < limit + rates["refused_or_returned"][day]:
                refused = rng.random() < outcomes["online"]["refused_share"]
                outcome = "refused" if refused else "returned"
                wait = rules["refuse_after_days" if refused else "online_return_after_days"]
            else:
                outcome, wait = "completed", rules["deliver_after_days"]
            finished = day + pick_days(wait, rng)
            if outcome != "completed":
                arriving[max(finished, day + 1)] += quantity
            lines.append((day, "online", quantity, outcome, finished))
        on_hand = available - sold
        short = asked > available or (available == 0 and not closed[day])
        table[day] = opening, came_in, sold, on_hand, short

        if open_order is None and not closed[day]:
            level = max(2, round(usual[day] * (stock_rules["safety_days"] + 6)))
            if on_hand <= level:
                open_order = (day, order_size(day))
                if late_from and day >= late_from[0]:
                    late_from.pop(0)  # the supplier is late: it arrives only after we run out
                else:
                    due = day + pick_days(stock_rules["lead_days"], rng)
        elif open_order and due is None and on_hand == 0:
            due = day + pick_days(stock_rules["late_days_after_empty"], rng)
    return lines, table, purchases


def group_into_bills(lines: pd.DataFrame, same_bill: float, rng: np.random.Generator) -> np.ndarray:
    """Bill number of each line. Lines must be sorted so that possible partners are neighbours."""
    bills = np.empty(len(lines), dtype=int)
    current, group, products = -1, None, set()
    keys = zip(lines["day"], lines["channel"], lines["outcome"], lines["sku"], strict=True)
    for i, (day, channel, outcome, sku) in enumerate(keys):
        joins = (
            group == (day, channel)
            and outcome == "completed"
            and sku not in products
            and rng.random() < same_bill
        )
        if not joins:
            current, products = current + 1, set()
            # Orders with another outcome stay alone, because each has its own end date.
            group = (day, channel) if outcome == "completed" else None
        products.add(sku)
        bills[i] = current
    return bills


def counter_minutes(friday: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Opening hours 11:00 to 22:00, busiest in the evening. Closed 13:00 to 15:00 on Fridays."""
    minutes = 660 + np.round(rng.beta(2.4, 1.6, len(friday)) * 659).astype(int)
    prayer = friday & (minutes >= 780) & (minutes < 900)
    return np.where(prayer, minutes + 120, minutes)


def discounts(gross: np.ndarray, depth: np.ndarray) -> np.ndarray:
    """Whole rupees that a shopkeeper would say: steps of 10, or 50 on dear items."""
    step = np.where(gross > 5000, 50, 10)
    return (np.round(gross * depth / step) * step).astype(int)


def build_ledger(lines: pd.DataFrame, world: World, config: dict, calibration: dict, seed: int):
    """Turn product lines into bills with times, prices, discounts and people."""
    rules = config["shop"]
    rng = stream(seed, "bills")
    lines = lines.iloc[rng.permutation(len(lines))]
    lines = lines.sort_values(["day", "channel"], kind="stable").reset_index(drop=True)
    lines["bill"] = group_into_bills(lines, rules["same_bill_chance"], rng)

    bills = lines.groupby("bill").agg(day=("day", "first"), channel=("channel", "first"))
    count = len(bills)
    at_counter = (bills["channel"] == "counter").to_numpy()
    day = bills["day"].to_numpy()
    friday = world.days.day_of_week.to_numpy()[day] == 4
    online_minutes = np.round(480 + rng.beta(2.2, 1.3, count) * 1020).astype(int) % 1440
    minutes = np.where(at_counter, counter_minutes(friday, rng), online_minutes)
    seconds = minutes * 60 + rng.integers(0, 60, count)
    bills["time"] = world.days[day] + pd.to_timedelta(seconds, unit="s")

    kind = np.where(world.sale_day[day], "sale_days", "normal_days")
    shares = calibration["discounted_share"]["value"]
    depths = calibration["discount_depth"]["value"]
    share = np.where(at_counter, rules["bargain_share"], [shares[k] for k in kind])
    depth = np.where(
        at_counter,
        rng.uniform(*rules["bargain_depth"], count),
        np.array([depths[k] for k in kind]) * rng.uniform(0.7, 1.3, count),
    )
    bills["depth"] = np.where(rng.random(count) < share, depth, 0)

    def pick(options: dict[str, float]) -> np.ndarray:
        return rng.choice(list(options), count, p=list(options.values()))

    bills["payment"] = np.where(at_counter, pick(rules["counter_payments"]), "COD")
    bills["salesman"] = np.where(at_counter, pick(rules["salesmen"]), "")
    tokens = rng.integers(1, rules["customer_tokens"] + 1, count)
    bills["customer"] = np.where(at_counter, "", [f"CUST-{t:04d}" for t in tokens])
    lines = lines.join(bills.drop(columns=["day", "channel"]), on="bill")

    lines["rate"] = world.price[lines["day"], lines["product"]].astype(int)
    gross = lines["rate"] * lines["quantity"]
    lines["discount"] = discounts(gross.to_numpy(), lines["depth"].to_numpy())
    lines["kind"] = "sale"
    lines["returned_bill"] = pd.NA

    # A counter return is its own later bill with the old rate and a negative quantity.
    back = lines[(lines["channel"] == "counter") & (lines["outcome"] == "returned")].copy()
    back["day"] = back["finished"]
    fridays = world.days.day_of_week.to_numpy()[back["day"].astype(int)] == 4
    times = pd.to_timedelta(counter_minutes(fridays, rng), unit="m")
    back["time"] = world.days[back["day"].astype(int)] + times
    back = back.assign(
        kind="return",
        returned_bill=back["bill"],
        bill=count + np.arange(len(back)),
        quantity=-back["quantity"],
        discount=-back["discount"],
    )
    ledger = pd.concat([lines, back]).sort_values(["time", "bill"], kind="stable")
    ledger["net"] = ledger["rate"] * ledger["quantity"] - ledger["discount"]
    ledger["date"] = world.days[ledger["day"].astype(int)]
    finished = pd.to_numeric(ledger["finished"], errors="coerce")
    ledger["outcome_date"] = world.days[0] + pd.to_timedelta(finished, unit="D")
    ledger.insert(0, "line_id", [f"L{i:06d}" for i in range(1, len(ledger) + 1)])
    columns = """line_id bill kind channel date time sku quantity rate discount net payment
        salesman customer outcome outcome_date returned_bill""".split()
    return ledger[columns].reset_index(drop=True)


def run_shop(world: World, config: dict, calibration: dict, seed: int) -> Shop:
    """Simulate stock and sales of every product, then write the bills."""
    rates = outcome_rates(config, calibration, world.sale_day)
    low, high = config["shop"]["stock"]["stockouts_per_sku"]
    all_lines, tables, bought = [], [], []
    for i, sku in enumerate(world.products["sku"]):
        both = pd.Series(sum(world.expected[c][:, i] for c in world.expected))
        usual = both.rolling(60, min_periods=1).mean().bfill().to_numpy()
        nearest = None  # (distance from the wanted number of stock-outs, run)
        for attempt in range(MAX_TRIES):
            lines, table, purchases = simulate_product(
                world.demand["counter"][:, i], world.demand["online"][:, i], usual,
                world.closed, rates, config, stream(seed, "stock", i, attempt),
            )  # fmt: skip
            # Closed days do not end a stock-out.
            count = spells(table[~world.closed, 4].astype(bool))
            if low <= count <= high:
                break
            distance = max(low - count, count - high)
            if nearest is None or distance < nearest[0]:
                nearest = distance, (lines, table, purchases)
        else:
            if not world.scenario:
                raise RuntimeError(f"{sku}: no run with {low} to {high} stock-outs")
            # Wrong-assumption check only: demand can be too low for so many stock-outs.
            print(f"seed {seed}, {sku}: {nearest[0]} away from {low} to {high} stock-outs")
            lines, table, purchases = nearest[1]
        frame = pd.DataFrame(lines, columns=["day", "channel", "quantity", "outcome", "finished"])
        all_lines.append(frame.assign(sku=sku, product=i))
        stock = pd.DataFrame(table, columns=["opening", "in", "out", "closing", "short"])
        tables.append(stock.assign(date=world.days, sku=sku, short=stock["short"].astype(bool)))
        for ordered, received, quantity in purchases:
            cost = int(world.cost[ordered, i])
            bought.append((world.days[ordered], world.days[received], sku, quantity, cost))

    ledger = build_ledger(pd.concat(all_lines, ignore_index=True), world, config, calibration, seed)
    stock = pd.concat(tables).sort_values(["date", "sku"], ignore_index=True)
    purchases = pd.DataFrame(bought, columns=["ordered", "received", "sku", "quantity", "cost"])
    purchases = purchases.sort_values(["received", "sku"], ignore_index=True)
    return Shop(
        ledger, stock[["date", "sku", "opening", "in", "out", "closing", "short"]], purchases
    )
