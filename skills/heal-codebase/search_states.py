"""Try every order of events in a small model of a record, and print the shortest path to each broken rule.

A model is a start state, a function that yields (label, next state) for each event that can
happen now, and rules as (name, function that is true while the rule holds). States must be
hashable: use a NamedTuple of plain values and tuples. Run as is for an example.
"""
from collections import deque
from typing import NamedTuple


def search_states(start, list_steps, rules, limit=400_000):
    """Return how many states were reached, and the shortest path to each broken rule by its name."""
    came_from, broken, queue = {start: None}, {}, deque([start])
    while queue:
        state = queue.popleft()
        for name, holds in rules:
            if name not in broken and not holds(state):
                broken[name] = trace_path(came_from, state)
        for label, after in list_steps(state):
            if after not in came_from:
                if len(came_from) >= limit:
                    raise RuntimeError(f"More than {limit} states. Make the model smaller.")
                came_from[after] = (state, label)
                queue.append(after)
    return len(came_from), broken


def trace_path(came_from, state):
    path = []
    while came_from[state]:
        state, label = came_from[state]
        path.append(label)
    return path[::-1]


def check_model(title, start, list_steps, rules):
    count, broken = search_states(start, list_steps, rules)
    print(f"{title}: {count} states")
    for name, _ in rules:
        print(f"  {'BROKEN' if name in broken else 'holds '}  {name}")
        for number, label in enumerate(broken.get(name, []), 1):
            print(f"            {number}. {label}")
    return broken


class Order(NamedTuple):
    shipped: bool = False
    refunded: bool = False
    asked: tuple = ()  # requests that passed the check and have not written yet


def list_order_steps(order, check_under_lock):
    settled = order.shipped or order.refunded
    for request in ("ship", "refund"):
        if not settled and request not in order.asked:
            yield f"{request} checks that the order is open", order._replace(asked=order.asked + (request,))
    for request in order.asked:
        rest = tuple(other for other in order.asked if other != request)
        if check_under_lock and settled:
            yield f"{request} is refused", order._replace(asked=rest)
        else:
            yield f"{request} is written", order._replace(asked=rest, **{"shipped" if request == "ship" else "refunded": True})


if __name__ == "__main__":
    rules = [("an order is never shipped and refunded", lambda order: not (order.shipped and order.refunded))]
    check_model("Checked before the lock", Order(), lambda order: list_order_steps(order, False), rules)
    check_model("Checked again under the lock", Order(), lambda order: list_order_steps(order, True), rules)
